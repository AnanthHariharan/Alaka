"""The assistant: its tools read only the asking person's data, and a chat streams, stores and continues correctly.

No test talks to Anthropic. `FakeModel` stands in for the API at the HTTP layer: the real SDK and its real tool runner
run against scripted streaming replies, so the tools are really called and the requests really built, and each test
can read exactly what would have been sent."""
import json
from datetime import date

import anthropic
import httpx2
import pytest
from anthropic.lib.tools import ToolError
from fastapi.testclient import TestClient
from sqlalchemy import select

from alaka.agent.tools import Tools
from alaka.api import agent as agent_api
from alaka.api import deps
from alaka.api.main import create_app
from alaka.core.config import Config, load_config
from alaka.core.models import AgentConversation, AgentMessage
from tests.test_isolation import A, B, session, two  # noqa: F401  (the two-person fixture)

TODAY = date(2026, 3, 15)


# ---- a stand-in for the model API

def _sse(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def reply(*blocks, stop="end_turn") -> str:
    """One streamed model reply. Blocks: ("text", str) | ("thinking", signature) | ("tool", id, name, input)."""
    out = [_sse("message_start", {"type": "message_start", "message": {
        "id": "msg_x", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}})]
    for i, b in enumerate(blocks):
        if b[0] == "text":
            out.append(_sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}}))
            for word in b[1].split(" "):
                out.append(_sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                                        "delta": {"type": "text_delta", "text": word + " "}}))
        elif b[0] == "thinking":
            out.append(_sse("content_block_start", {"type": "content_block_start", "index": i,
                                                    "content_block": {"type": "thinking", "thinking": "", "signature": ""}}))
            out.append(_sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                                    "delta": {"type": "signature_delta", "signature": b[1]}}))
        else:
            _, tid, name, args = b
            out.append(_sse("content_block_start", {"type": "content_block_start", "index": i,
                                                    "content_block": {"type": "tool_use", "id": tid, "name": name, "input": {}}}))
            out.append(_sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)}}))
        out.append(_sse("content_block_stop", {"type": "content_block_stop", "index": i}))
    out.append(_sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                                      "usage": {"output_tokens": 5}}))
    out.append(_sse("message_stop", {"type": "message_stop"}))
    return "".join(out)


class FakeModel:
    def __init__(self, *replies):
        self.replies = list(replies)   # str (a streamed reply) or int (an HTTP error status)
        self.requests: list[dict] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        r = self.replies.pop(0)
        if isinstance(r, int):
            return httpx2.Response(r, json={"type": "error", "error": {"type": "api_error", "message": "boom"}})
        return httpx2.Response(200, text=r, headers={"content-type": "text/event-stream"})

    def client(self) -> anthropic.Anthropic:
        return anthropic.Anthropic(api_key="test-key", max_retries=0,
                                   http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self.handler)))


def events(resp) -> list[dict]:
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def text_of(evs) -> str:
    return "".join(e["delta"] for e in evs if e["type"] == "text")


# ---- the tools

def tools_for(eng, owner) -> Tools:
    return Tools(session(eng, owner), load_config(), TODAY)


def test_tools_read_the_persons_own_data(two):
    eng, ids = two
    t = tools_for(eng, A)
    o = t.get_overview()
    assert o["net_worth"]["total"] == "$1,500.00"            # checking $500 + HSA $1,000
    assert o["inbox"]["total"] == 2
    found = t.search_transactions(text="cafe")
    assert found["matched"] == 1 and found["transactions"][0]["merchant"] == "Cafe A"
    assert found["transactions"][0]["amount"] == "-$10.00" and found["transactions"][0]["category"] == "food_and_drink"
    assert t.search_transactions(flow_type="refund")["matched"] == 1
    sp = t.get_spending("2026-03", "2026-03")
    assert sp["months"][0]["month"] == "2026-03" and "food_and_drink" in sp["by_category_total"]
    assert t.get_budget_status("2026-03")["categories"][0]["category"] in ("food_and_drink", "housing")
    assert {r["merchant"] for r in t.get_inbox()["transactions"]} == {"Cafe A", "Refund A"}
    assert t.get_net_worth()["by_class"]["hsa"] == "$1,000.00"


def test_no_tool_shows_one_person_anothers_data(two):
    eng, _ = two
    for owner, me, other in ((A, "A", "B"), (B, "B", "A")):
        t = tools_for(eng, owner)
        seen = ""
        for name in Tools.NAMES:
            seen += json.dumps(getattr(t, name)(), default=str)
        seen += json.dumps(t.search_transactions(start_date="2026-01-01"), default=str)
        assert f" {me}" in seen
        assert f" {other}" not in seen and f'{other}"' not in seen, (owner, other)
        assert t.search_transactions(text=f"Cafe {other}")["matched"] == 0


def test_bad_arguments_come_back_as_tool_errors(two):
    eng, _ = two
    t = tools_for(eng, A)
    for call in (lambda: t.get_spending("September"), lambda: t.search_transactions(start_date="yesterday"),
                 lambda: t.search_transactions(category="snacks"), lambda: t.get_spending("2026-05", "2026-03")):
        with pytest.raises(ToolError):
            call()


def test_tools_are_described_for_the_model():
    specs = [x.to_dict() for x in Tools(None, load_config(), TODAY).runnable()]
    assert [s["name"] for s in specs] == list(Tools.NAMES)
    for s in specs:
        assert len(s["description"]) > 40 and s["input_schema"]["type"] == "object"
    search = next(s for s in specs if s["name"] == "search_transactions")
    assert "Words to look for" in search["input_schema"]["properties"]["text"]["description"]


# ---- the chat endpoint

@pytest.fixture
def api(two):
    eng, ids = two
    app = create_app(Config(env="local"))
    who = {"id": A, "model": None}
    app.dependency_overrides[deps.get_engine] = lambda: eng
    app.dependency_overrides[deps.get_current_user_id] = lambda: who["id"]
    app.dependency_overrides[agent_api.get_anthropic] = lambda: who["model"].client() if who["model"] else None
    return TestClient(app), who, eng


def ask(client, message, conversation_id=None):
    return client.post("/api/agent/chat", json={"message": message, "conversation_id": conversation_id})


def test_a_question_streams_looks_things_up_and_is_stored(api):
    client, who, eng = api
    who["model"] = model = FakeModel(
        reply(("thinking", "sig-1"), ("tool", "toolu_1", "search_transactions", {"text": "cafe"}), stop="tool_use"),
        reply(("text", "You spent $10.00 at Cafe A.")))
    r = ask(client, "How much at the cafe?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = events(r)
    assert evs[0]["type"] == "conversation"
    steps = [e for e in evs if e["type"] == "tool"]
    assert steps[0] == {"type": "tool", "id": "toolu_1", "name": "search_transactions", "label": "Searching transactions", "status": "running"}
    assert steps[1] == {"type": "tool", "id": "toolu_1", "status": "done"}
    assert text_of(evs).strip() == "You spent $10.00 at Cafe A."
    assert evs[-1] == {"type": "done"}

    first, second = model.requests
    assert first["model"] == "claude-opus-5-5" and first["output_config"] == {"effort": "medium"}
    assert first["fallbacks"] == "default"
    assert "Test One" in first["system"][1]["text"]
    assert [m["role"] for m in second["messages"]] == ["user", "assistant", "user"]
    assert second["messages"][1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig-1"}
    result = second["messages"][2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1"
    assert "Cafe A" in result["content"] and "Cafe B" not in result["content"]

    with session(eng, A) as db:
        stored = db.scalars(select(AgentMessage).order_by(AgentMessage.id)).all()
        assert [m.role for m in stored] == ["user", "assistant", "user", "assistant"]
    assert client.get("/api/agent/conversations").json()[0]["title"] == "How much at the cafe?"


def test_a_follow_up_replays_the_history_unchanged(api):
    client, who, _ = api
    who["model"] = model = FakeModel(
        reply(("thinking", "sig-1"), ("tool", "toolu_1", "get_overview", {}), stop="tool_use"),
        reply(("text", "Net worth is $1,500.00.")),
        reply(("text", "Mostly the HSA.")))
    conv = events(ask(client, "What am I worth?"))[0]["id"]
    sent_before = model.requests[1]["messages"] + [{"role": "assistant", "content": [{"type": "text", "text": "Net worth is $1,500.00. "}]}]
    r = ask(client, "Where is most of it?", conv)
    assert text_of(events(r)).strip() == "Mostly the HSA."
    third = model.requests[2]["messages"]
    assert third[:-1] == sent_before                     # append-only: earlier turns, thinking included, byte for byte
    assert third[-1] == {"role": "user", "content": [{"type": "text", "text": "Where is most of it?"}]}

    shown = client.get(f"/api/agent/conversations/{conv}").json()["messages"]
    assert [(m["role"], m["text"].strip()) for m in shown] == [
        ("user", "What am I worth?"), ("assistant", "Net worth is $1,500.00."),
        ("user", "Where is most of it?"), ("assistant", "Mostly the HSA.")]
    assert shown[1]["tools"] == ["Reading the overview"]


def test_nobody_can_read_or_continue_someone_elses_chat(api):
    client, who, eng = api
    who["model"] = FakeModel(reply(("text", "Hello A.")))
    conv = events(ask(client, "Hi"))[0]["id"]
    who["id"], who["model"] = B, FakeModel(reply(("text", "never sent")))
    assert client.get("/api/agent/conversations").json() == []
    assert client.get(f"/api/agent/conversations/{conv}").status_code == 404
    assert ask(client, "Continue theirs", conv).status_code == 404
    assert who["model"].requests == []                   # refused before anything reached the model
    with session(eng, A) as db:
        assert len(db.scalars(select(AgentMessage)).all()) == 2


def test_a_model_failure_is_reported_and_the_question_kept(api):
    client, who, eng = api
    who["model"] = FakeModel(500)
    evs = events(ask(client, "Anything?"))
    assert [e["type"] for e in evs] == ["conversation", "error", "done"]
    assert "try again" in evs[1]["message"]
    with session(eng, A) as db:
        assert [m.role for m in db.scalars(select(AgentMessage))] == ["user"]


def test_running_out_of_steps_still_closes_the_turn(api, monkeypatch):
    from alaka.agent import chat
    monkeypatch.setattr(chat, "MAX_STEPS", 1)
    client, who, eng = api
    who["model"] = FakeModel(reply(("tool", "toolu_1", "get_overview", {}), stop="tool_use"))
    evs = events(ask(client, "Everything please"))
    assert "narrower question" in text_of(evs)
    with session(eng, A) as db:
        assert [m.role for m in db.scalars(select(AgentMessage).order_by(AgentMessage.id))] == ["user", "assistant", "user", "assistant"]


def test_without_a_key_the_assistant_says_it_is_not_set_up(api):
    client, who, _ = api
    assert client.get("/api/agent").json() == {"available": False}
    assert ask(client, "Hi").status_code == 503
    who["model"] = FakeModel()
    assert client.get("/api/agent").json() == {"available": True}


def test_messages_are_bounded(api):
    client, who, _ = api
    who["model"] = FakeModel()
    assert ask(client, "").status_code == 422
    assert ask(client, "   ").status_code == 422
    assert ask(client, "x" * 4001).status_code == 422
    assert who["model"].requests == []


def test_conversations_are_owned_tables():
    from alaka.core.models import OwnedMixin
    assert issubclass(AgentConversation, OwnedMixin) and issubclass(AgentMessage, OwnedMixin)
