"""Claude agent loop, tested with a scripted fake client (no network, no API key)."""
import copy
from dataclasses import replace
from types import SimpleNamespace

import anthropic
import httpx2
from anthropic.types.beta import BetaTextBlock, BetaThinkingBlock, BetaToolUseBlock
from sqlalchemy import select

from app.ai.agent import ClaudeAgent
from app.ai.service import ask
from app.models import Conversation, User


class FakeMessages:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        content, stop = step
        return SimpleNamespace(content=content, stop_reason=stop)


def fake_client(script):
    msgs = FakeMessages(script)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def tool(id_, name, inp):
    return BetaToolUseBlock(id=id_, name=name, input=inp, type="tool_use")


def text(t):
    return BetaTextBlock(text=t, type="text")


def _user(db, email):
    return db.scalar(select(User).where(User.email == email))


def _conv(db, user):
    c = Conversation(user_id=user.id, title="New chat")
    db.add(c)
    db.flush()
    return c


def test_agent_runs_tools_and_builds_visuals(db):
    admin = _user(db, "admin@company.com")
    client, msgs = fake_client([
        ([BetaThinkingBlock(type="thinking", thinking="", signature="sig"),
          tool("tu1", "get_sales_breakdown", {"group_by": "salesperson", "period": "last_month", "limit": 5})],
         "tool_use"),
        ([tool("tu2", "show_visual", {"result_id": "t1r1", "type": "bar", "title": "Top salespeople"})], "tool_use"),
        ([text("**Top salesperson: X**")], "end_turn"),
    ])
    conv = _conv(db, admin)
    msg = ask(db, admin, conv, "Who was the top salesperson last month?", agent=ClaudeAgent(client))
    assert msg.content == "**Top salesperson: X**"
    vis = msg.payload["visuals"]
    assert len(vis) == 1 and vis[0]["type"] == "bar" and len(vis[0]["data"]) == 5
    assert msg.payload["engine"] == "claude"
    assert [c["tool"] for c in msg.payload["tool_calls"]] == ["get_sales_breakdown", "show_visual"]
    # Tool results are sent back with matching ids; thinking block is replayed unchanged.
    second = msgs.calls[1]["messages"]
    assert second[-1]["content"][0]["tool_use_id"] == "tu1"
    assert second[-2]["content"][0] == {"signature": "sig", "thinking": "", "type": "thinking"}
    assert msgs.calls[0]["model"] and msgs.calls[0]["fallbacks"] == "default"
    # History is stored so follow-ups have context.
    assert conv.api_messages[0] == {"role": "user", "content": "Who was the top salesperson last month?"}
    assert conv.api_messages[-1]["role"] == "assistant"
    client2, msgs2 = fake_client([([text("Follow-up answer")], "end_turn")])
    ask(db, admin, conv, "And the month before?", agent=ClaudeAgent(client2))
    sent = msgs2.calls[0]["messages"]
    assert len(sent) == len(conv.api_messages) - 1 and sent[0]["content"].startswith("Who was")


def test_agent_tools_respect_scope(db):
    sp = _user(db, "rahim.ahmed@company.com")
    client, msgs = fake_client([
        ([tool("a", "get_sales_summary", {"team": ["Chattogram"], "period": "this_month"})], "tool_use"),
        ([text("You don't have access to that team.")], "end_turn"),
    ])
    ask(db, sp, _conv(db, sp), "Chattogram sales?", agent=ClaudeAgent(client))
    result = msgs.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "permission" in result["content"]
    system_text = " ".join(b["text"] for b in msgs.calls[0]["system"])
    assert "Own sales only: Rahim Ahmed" in system_text


def test_agent_default_visual_and_bad_result_id(db):
    admin = _user(db, "admin@company.com")
    client, msgs = fake_client([
        ([tool("a", "get_sales_summary", {"period": "this_month"}),
          tool("b", "show_visual", {"result_id": "nope", "type": "kpi", "title": "x"})], "tool_use"),
        ([text("Done")], "end_turn"),
    ])
    msg = ask(db, admin, _conv(db, admin), "total sales", agent=ClaudeAgent(client))
    results = msgs.calls[1]["messages"][-1]["content"]
    assert len(results) == 2 and results[1]["is_error"]
    assert msg.payload["visuals"][0]["type"] == "kpi"  # auto-added from the summary result


def test_agent_refusal_and_api_error_fallback(db):
    admin = _user(db, "admin@company.com")
    client, _ = fake_client([([], "refusal")])
    msg = ask(db, admin, _conv(db, admin), "something", agent=ClaudeAgent(client))
    assert "can't help" in msg.content
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.InternalServerError("boom", response=httpx2.Response(500, request=req), body=None)
    client, _ = fake_client([err])
    msg = ask(db, admin, _conv(db, admin), "What is our total sales this month?", agent=ClaudeAgent(client))
    assert msg.payload["engine"] == "rules" and "Total sales" in msg.content


def test_agent_round_limit_closes_history(db, monkeypatch):
    from app.config import settings
    monkeypatch.setattr("app.ai.agent.settings", replace(settings, claude_max_tool_rounds=1))
    admin = _user(db, "admin@company.com")
    loop = ([tool("x", "get_data_overview", {})], "tool_use")
    client, _ = fake_client([loop, loop, loop])
    conv = _conv(db, admin)
    msg = ask(db, admin, conv, "loop", agent=ClaudeAgent(client))
    assert "more steps" in msg.content
    assert conv.api_messages[-1]["role"] == "assistant"
