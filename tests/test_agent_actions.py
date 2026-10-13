"""Screen tools ("show me"): the server checks every call before the browser sees it, and the answer pauses for the
browser's report and then carries on. The model is the scripted stand-in from test_agent.py; no network, no real DB."""
import pytest
from anthropic.lib.tools import ToolError
from sqlalchemy import select

from alaka.agent import actions
from alaka.core.models import AgentConversation
from tests.test_agent import FakeModel, api, ask, events, reply, text_of  # noqa: F401  (fixtures and helpers)
from tests.test_isolation import A, B, session, two  # noqa: F401


# ---- the allowlist

@pytest.mark.parametrize("path, expected", [
    ("/overview", "/overview"), ("/cash-flow", "/cash-flow"), ("/cash-flow/budgets?month=2026-09", "/cash-flow/budgets?month=2026-09"),
    ("/review/", "/review"), ("/wealth", "/wealth"), ("/settings", "/settings"), ("/cash-flow/recurring", "/cash-flow/recurring"),
])
def test_pages_of_the_app_are_allowed(path, expected):
    assert actions.check_path(path)[0] == expected


@pytest.mark.parametrize("path", [
    "/settings/people", "/api/insights/overview", "/link", "/oauth-return", "/static/link.html", "/sign-in", "/",
    "https://evil.example/overview", "//evil.example/overview", "javascript:alert(1)", "/cash-flow/../settings/people",
    "/overview?month=2026-09", "/cash-flow?month=2026-13", "/cash-flow?month=2026-09&next=/x", "/cash-flow?next=//evil.example",
    "/overview#people", "overview", "", "/x" * 101, None, 5,
])
def test_anything_else_is_refused(path):
    with pytest.raises(ToolError):
        actions.check_path(path)


# ---- transactions must be the asker's own

def test_a_transaction_is_found_only_by_its_owner(two):
    eng, ids = two
    with session(eng, A) as db:
        mine = actions.prepare(db, "highlight_transaction", {"tx_id": ids["A"]["t1"]})
        assert mine == {"path": f"/cash-flow?month=2026-03&category=food_and_drink&tx={ids['A']['t1']}", "target": ids["A"]["t1"],
                        "label": "Showing Cafe A in Cash flow"}
        assert actions.prepare(db, "open_review_item", {"tx_id": ids["A"]["t1"]})["path"] == f"/review?tx={ids['A']['t1']}"
        for name in ("highlight_transaction", "open_review_item"):
            with pytest.raises(ToolError, match="there is no transaction"):          # B's: the same answer as a missing id
                actions.prepare(db, name, {"tx_id": ids["B"]["t1"]})
            with pytest.raises(ToolError, match="there is no transaction"):
                actions.prepare(db, name, {"tx_id": 999_999})
            for bad in ("1", True, None, 1.5):
                with pytest.raises(ToolError):
                    actions.prepare(db, name, {"tx_id": bad})
        with pytest.raises(ToolError, match="only categorised spending"):          # a refund with no category of its own
            actions.prepare(db, "highlight_transaction", {"tx_id": ids["A"]["t2"]})


# ---- the round trip through the chat endpoint

def conversation(eng, conv_id) -> AgentConversation:
    with session(eng, A) as db:
        return db.get(AgentConversation, conv_id)


def test_a_screen_tool_goes_to_the_browser_and_its_report_comes_back(api, two):
    client, who, eng = api
    _, ids = two
    t1 = ids["A"]["t1"]
    who["model"] = model = FakeModel(
        reply(("text", "Here it is."), ("tool", "toolu_1", "highlight_transaction", {"tx_id": t1}), stop="tool_use"),
        reply(("text", "That was the cafe.")))
    evs = events(ask(client, "Show me the cafe charge"))
    conv = evs[0]["id"]
    action = next(e for e in evs if e["type"] == "action")
    assert action == {"type": "action", "id": "toolu_1", "name": "highlight_transaction", "path": f"/cash-flow?month=2026-03&category=food_and_drink&tx={t1}",
                      "target": t1, "label": "Showing Cafe A in Cash flow"}
    assert evs[-1] == {"type": "done"} and len(model.requests) == 1               # paused: waiting for the browser
    assert {t["name"] for t in model.requests[0]["tools"]} >= {"navigate", "highlight_transaction", "open_review_item"}
    assert conversation(eng, conv).pending["waiting"] == ["toolu_1"]

    r = client.post("/api/agent/chat", json={"conversation_id": conv, "reports": [{"id": "toolu_1", "ok": True, "note": "highlighted on the page"}]})
    assert text_of(events(r)).strip() == "That was the cafe."
    sent = model.requests[1]["messages"]
    assert sent[-1] == {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "highlighted on the page"}]}
    assert sent[-2]["content"][1]["name"] == "highlight_transaction"
    assert conversation(eng, conv).pending is None


@pytest.mark.parametrize("name, args, why", [
    ("highlight_transaction", "B-tx", "there is no transaction"),
    ("open_review_item", "B-tx", "there is no transaction"),
    ("navigate", {"path": "/settings/people"}, "not a page the assistant can open"),
    ("navigate", {"path": "https://evil.example/"}, "must be a page of the app"),
])
def test_a_refused_screen_tool_never_reaches_the_browser(api, two, name, args, why):
    client, who, eng = api
    _, ids = two
    args = {"tx_id": ids["B"]["t1"]} if args == "B-tx" else args
    who["model"] = model = FakeModel(reply(("tool", "toolu_1", name, args), stop="tool_use"), reply(("text", "I can't show that.")))
    evs = events(ask(client, "Show me"))
    assert not [e for e in evs if e["type"] == "action"]
    assert text_of(evs).strip() == "I can't show that."                        # the model was told, and carried on
    result = model.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and why in result["content"]
    assert conversation(eng, evs[0]["id"]).pending is None


def test_lookups_and_a_screen_tool_in_one_reply_keep_their_order(api):
    client, who, _ = api
    who["model"] = model = FakeModel(
        reply(("tool", "toolu_1", "get_net_worth", {}), ("tool", "toolu_2", "navigate", {"path": "/wealth"}), stop="tool_use"),
        reply(("text", "Your accounts are on screen.")))
    evs = events(ask(client, "Show me my accounts"))
    assert [e["type"] for e in evs if e["type"] in ("tool", "action")] == ["tool", "tool", "action"]
    assert next(e for e in evs if e["type"] == "action")["label"] == "Moved you to Wealth"
    r = client.post("/api/agent/chat", json={"conversation_id": evs[0]["id"], "reports": [{"id": "toolu_2", "ok": True, "note": "navigated"}]})
    assert text_of(events(r)).strip() == "Your accounts are on screen."
    results = model.requests[1]["messages"][-1]["content"]
    assert [x["tool_use_id"] for x in results] == ["toolu_1", "toolu_2"]
    assert "Checking A" in results[0]["content"] and results[1]["content"] == "navigated"


def test_reports_must_match_what_is_waiting(api):
    client, who, _ = api
    who["model"] = FakeModel(reply(("tool", "toolu_1", "navigate", {"path": "/wealth"}), stop="tool_use"))
    conv = events(ask(client, "Wealth please"))[0]["id"]
    post = lambda reports, c=conv: client.post("/api/agent/chat", json={"conversation_id": c, "reports": reports})
    assert post([{"id": "toolu_9", "ok": True, "note": "navigated"}]).status_code == 409
    assert post([{"id": "toolu_1", "ok": True, "note": "x" * 201}]).status_code == 422
    assert client.post("/api/agent/chat", json={"reports": [{"id": "toolu_1", "ok": True, "note": "n"}]}).status_code == 422
    assert client.post("/api/agent/chat", json={"conversation_id": conv, "message": "hi", "reports": [{"id": "toolu_1", "ok": True, "note": "n"}]}).status_code == 422
    who["id"] = B                                                                # someone else cannot answer for my browser
    assert post([{"id": "toolu_1", "ok": True, "note": "navigated"}]).status_code == 404


def test_a_new_question_closes_a_paused_reply(api):
    client, who, eng = api
    who["model"] = model = FakeModel(reply(("tool", "toolu_1", "navigate", {"path": "/wealth"}), stop="tool_use"),
                                     reply(("text", "Never mind then.")))
    conv = events(ask(client, "Wealth please"))[0]["id"]
    assert text_of(events(ask(client, "Actually, what's my net worth?", conv))).strip() == "Never mind then."
    sent = model.requests[1]["messages"]
    assert sent[-2]["content"][0]["is_error"] is True and "asked something else" in sent[-2]["content"][0]["content"]
    assert sent[-1]["content"] == [{"type": "text", "text": "Actually, what's my net worth?"}]
    assert conversation(eng, conv).pending is None
    with session(eng, A) as db:   # nothing reports twice
        assert db.scalar(select(AgentConversation.pending).where(AgentConversation.id == conv)) is None
