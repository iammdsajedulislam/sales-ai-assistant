"""Chooses the answering engine and persists the conversation."""
from __future__ import annotations

import logging
from datetime import date

import anthropic
from sqlalchemy.orm import Session

from ..config import settings
from ..models import ChatMessage, Conversation, User
from ..scope import scope_for
from ..services.analytics import Analytics
from ..services.settings_store import get_currency
from .agent import ClaudeAgent
from .rules import RulesEngine
from .tools import ToolContext

log = logging.getLogger(__name__)

_agent: ClaudeAgent | None = None


def ai_engine() -> str:
    if settings.ai_mode == "rules":
        return "rules"
    if settings.anthropic_api_key:
        return "claude"
    return "rules"


def get_agent() -> ClaudeAgent:
    global _agent
    if _agent is None:
        _agent = ClaudeAgent()
    return _agent


def ask(db: Session, user: User, conv: Conversation, question: str, today: date | None = None,
        agent: ClaudeAgent | None = None) -> ChatMessage:
    scope = scope_for(user)
    analytics = Analytics(db, scope, today=today, currency=get_currency(db))
    turn = sum(1 for m in conv.messages if m.role == "user") + 1
    ctx = ToolContext(analytics=analytics, prefix=f"t{turn}r")

    db.add(ChatMessage(conversation=conv, role="user", content=question))
    if conv.title == "New chat":
        conv.title = question[:80] + ("…" if len(question) > 80 else "")

    engine = "rules" if agent is None and ai_engine() == "rules" else "claude"
    payload: dict = {}
    prefix_note = ""
    if engine == "claude":
        try:
            result = (agent or get_agent()).answer(user, ctx, conv.api_messages or [], question)
            conv.api_messages = result.api_messages
            text = result.text
            payload = {"visuals": result.visuals, "context": result.context,
                       "tool_calls": result.tool_calls, "engine": "claude"}
        except anthropic.APIStatusError as exc:
            log.warning("Claude API error %s: %s", exc.status_code, exc.message)
            prefix_note = ("The AI service returned an error, so I answered with the built-in query engine."
                           if exc.status_code not in (401, 403) else
                           "The Claude API key is invalid or lacks permission, so I answered with the built-in "
                           "query engine. An admin can fix the key in the server configuration.")
            engine = "rules"
            ctx = ToolContext(analytics=analytics, prefix=f"t{turn}r")
        except anthropic.APIConnectionError:
            log.warning("Claude API unreachable")
            engine = "rules"
            ctx = ToolContext(analytics=analytics, prefix=f"t{turn}r")
            prefix_note = "The AI service could not be reached, so I answered with the built-in query engine."
    if engine == "rules":
        text, state = RulesEngine(ctx).answer(question, conv.rules_context)
        conv.rules_context = state
        if prefix_note:
            text = f"_{prefix_note}_\n\n{text}"
        payload = {"visuals": ctx.visuals,
                   "context": ctx.used_meta() if ctx.results else {"access_scope": scope.description},
                   "tool_calls": ctx.calls, "engine": "rules"}
    msg = ChatMessage(conversation=conv, role="assistant", content=text, payload=payload)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg
