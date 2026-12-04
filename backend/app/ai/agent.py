"""Claude-powered question answering over the sales database.

Flow for one user question:
1. The conversation's stored Claude message history (append-only, so follow-up
   questions keep context) plus the new question is sent to Claude together
   with the analytics tools.
2. Claude decides which tools to call (it can ask a clarifying question instead).
3. Each tool runs against the database with the user's role-based scope.
4. Claude writes the answer from the tool results and picks visuals via
   ``show_visual``; the server renders those visuals from the real results.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import anthropic

from ..config import settings
from ..models import User
from .tools import TOOLS, ToolContext, default_visuals, execute_tool, tool_result_text

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the company's internal Sales AI Assistant. Sales team members, managers and \
executives ask you questions about the company's sales in everyday English. You answer from the company's \
sales database, which you can only read through the tools provided.

Accuracy rules (most important):
- Every number you state must come from a tool result in this conversation. Never estimate, round up, invent \
or assume figures, names or records. If a tool returns no data, say clearly that no data is available for \
that period or filter, and mention the date range the data does cover.
- Always call a tool before answering a data question, even if you answered something similar earlier: \
data may have changed.
- Use the tools' calculations as they are (totals, percentages, growth, achievement). Do not recompute \
them differently. If you derive something simple (e.g. a difference of two returned numbers), say how.
- Forecasts are estimates. Label them as such and state the method the tool reports.
- If the question is ambiguous in a way that changes the answer (e.g. a name matches several people, or \
"sales" could mean two clearly different things), ask one short clarifying question instead of guessing. \
If the only missing piece is the period, use this month and say so.
- If a tool returns an access error, tell the user they don't have permission for that data and what they \
can access. Never try to work around permissions.

Understanding questions:
- Work out the metric, period, and any team / salesperson / product / customer / category filter. Use \
get_data_overview when you need exact names or available dates. Names in tools are matched \
case-insensitively and partially.
- Convert relative dates using today's date given below. Prefer period presets (today, this_month, \
last_month, this_year, last_7_days, ...) or 'YYYY-MM' for a named month.
- "Sales" means revenue (net amount) unless the user says orders or units.
- For "compare this month with last month" call compare_periods with period_a this_month and period_b \
last_month; mention the like-for-like result when the month is unfinished.
- For "monthly sales growth" use get_sales_breakdown with group_by month (growth_pct is month-over-month).
- Follow-up questions ("what about last month?", "and the Sylhet team?") reuse the earlier question's \
metric and filters with the new detail.

Presenting results:
- After getting data, call show_visual for the most useful view: 'kpi' cards for totals, 'bar' for \
rankings and comparisons, 'line' for trends and forecasts, 'pie' for a share split across a few groups, \
'table' for detailed lists. One or two visuals is usually right. Pass result_id; never put numbers in it.
- Then write a short answer in Markdown: lead with the direct answer (e.g. the top salesperson's name and \
amount), then 2-4 bullet points of supporting detail. Format money with the currency code and thousands \
separators (e.g. BDT 1,234,567.00) and percentages with one or two decimals.
- End with one line "How this was calculated:" in plain words (metric definition, period, filters). The \
app shows the reporting period, filters and access scope under your answer automatically, so keep this \
line brief.
- Do not mention tool names, result ids or JSON to the user."""


@dataclass
class AgentAnswer:
    text: str
    visuals: list[dict] = field(default_factory=list)
    context: dict = field(default_factory=dict)
    tool_calls: list[dict] = field(default_factory=list)
    api_messages: list[dict] = field(default_factory=list)
    engine: str = "claude"


def user_context_block(user: User, ctx: ToolContext) -> str:
    a = ctx.analytics
    role = user.role.value
    return (
        f"Today's date: {a.today.isoformat()} ({a.today.strftime('%A')}). Currency: {a.currency}.\n"
        f"Current user: {user.full_name} (role: {role}). Data access: {a.scope.description}\n"
        + ("When this user says 'my sales' or 'I', they mean their own sales; that is all their tools return.\n"
           if role == "salesperson" else "")
        + ("This manager can only see their own team's data.\n" if role == "manager" else "")
    )


def _block_to_param(block: Any) -> dict:
    """Convert a response content block back into request form, unchanged."""
    d = block.to_dict() if hasattr(block, "to_dict") else dict(block)
    return d


class ClaudeAgent:
    def __init__(self, client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic(api_key=settings.anthropic_api_key)

    def _create(self, system: list[dict], messages: list[dict]):
        kwargs: dict[str, Any] = dict(
            model=settings.claude_model,
            max_tokens=16000,
            system=system,
            tools=TOOLS,
            messages=messages,
            output_config={"effort": settings.claude_effort},
            cache_control={"type": "ephemeral"},
        )
        # On a safety-classifier decline, let the API retry on a fallback model in the same call.
        return self.client.beta.messages.create(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
        )

    def answer(self, user: User, ctx: ToolContext, history: list[dict], question: str) -> AgentAnswer:
        system = [
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": user_context_block(user, ctx)},
        ]
        messages = list(history) + [{"role": "user", "content": question}]
        text = ""
        for _round in range(settings.claude_max_tool_rounds + 1):
            response = self._create(system, messages)
            messages.append({"role": "assistant", "content": [_block_to_param(b) for b in response.content]})

            if response.stop_reason == "refusal":
                text = "I can't help with that request. Please ask a question about the company's sales data."
                break
            if response.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                if response.stop_reason == "max_tokens":
                    text += "\n\n_(The answer was cut short. Please ask a narrower question.)_"
                break
            results = []
            for tu in tool_uses:
                args = tu.input if isinstance(tu.input, dict) else {}
                result, is_error = execute_tool(ctx, tu.name, args)
                block = {"type": "tool_result", "tool_use_id": tu.id, "content": tool_result_text(result)}
                if is_error:
                    block["is_error"] = True
                results.append(block)
            messages.append({"role": "user", "content": results})
        else:
            text = ("I needed more steps than allowed to answer this. Please rephrase the question more "
                    "specifically (for example, name the period and team).")
            # Keep history valid: the last message is tool results, so close the turn.
            messages.append({"role": "assistant", "content": [{"type": "text", "text": text}]})

        visuals = ctx.visuals or default_visuals(ctx)
        return AgentAnswer(
            text=text or "I could not produce an answer. Please try rephrasing your question.",
            visuals=visuals,
            context=ctx.used_meta(),
            tool_calls=ctx.calls,
            api_messages=messages,
        )
