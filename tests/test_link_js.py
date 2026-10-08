"""The page logic that resumes Plaid Link after an OAuth bank redirects back. Run under Node (skipped if absent)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIC = Path(__file__).resolve().parents[1] / "alaka/api/static/link-logic.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

SCRIPT = r"""
const L = require(process.argv[1]);
const store = () => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: k => { delete m[k]; } }; };
const out = {};
out.isReturn = [L.isOAuthReturn("/oauth-return"), L.isOAuthReturn("/link"), L.isOAuthReturn("/oauth-return/x")];

let s = store();
out.emptyLoad = L.loadPending(s);
L.savePending(s, { token: "link-prod-abc", mode: "reconnect", itemId: 3 });
out.roundTrip = L.loadPending(s);
L.clearPending(s);
out.afterClear = L.loadPending(s);

s.setItem(L.KEY, "{not json"); out.corrupt = L.loadPending(s);
s.setItem(L.KEY, JSON.stringify({ token: "" })); out.emptyToken = L.loadPending(s);
s.setItem(L.KEY, JSON.stringify({ mode: "new" })); out.noToken = L.loadPending(s);

const h = { onSuccess: () => 1 };
const href = "https://alaka.hariharan.uk/oauth-return?oauth_state_id=abc-123";
out.fresh = L.plaidConfig({ token: "t1" }, href, false, h);
out.returning = L.plaidConfig({ token: "t1" }, href, true, h);
out.freshHasHandler = out.fresh.onSuccess === h.onSuccess;
out.planNew = L.successPlan({ token: "t", mode: "new" });
out.planReconnect = L.successPlan({ token: "t", mode: "reconnect", itemId: 9 });

const KEY = L.SESSION_KEY;
const put = (v) => { const st = store(); st.setItem(KEY, typeof v === "string" ? v : JSON.stringify(v)); return st; };
const NOW = 1_800_000_000;
out.key = KEY;
out.valid = L.readSession(put({ access_token: "jwt.abc", refresh_token: "r", expires_at: NOW + 3000 }), NOW);
out.noExpiryField = L.readSession(put({ access_token: "jwt.abc" }), NOW);
out.expired = L.readSession(put({ access_token: "jwt.abc", expires_at: NOW - 5 }), NOW);
out.aboutToLapse = L.readSession(put({ access_token: "jwt.abc", expires_at: NOW + 10 }), NOW);
out.absent = L.readSession(store(), NOW);
out.garbage = L.readSession(put("{nope"), NOW);
out.passNoToken = L.readSession(put({ expires_at: NOW + 3000 }), NOW);
out.passEmptyToken = L.readSession(put({ access_token: "", expires_at: NOW + 3000 }), NOW);
out.hdrWith = L.authHeaders("jwt.abc");
out.hdrWithout = L.authHeaders(null);
out.n401 = L.signInNotice(401, "session_expired");
out.n403 = L.signInNotice(403, "not_invited");
out.n403other = L.signInNotice(403, "blocked");
out.n500 = L.signInNotice(500, "x");
console.log(JSON.stringify(out));
"""


def run():
    r = subprocess.run(["node", "-e", SCRIPT, str(LOGIC)], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_detects_the_return_path_exactly():
    assert run()["isReturn"] == [True, False, False]


def test_pending_session_survives_and_clears():
    o = run()
    assert o["emptyLoad"] is None
    assert o["roundTrip"] == {"token": "link-prod-abc", "mode": "reconnect", "itemId": 3}
    assert o["afterClear"] is None


def test_garbage_in_storage_is_ignored_not_fatal():
    o = run()
    assert o["corrupt"] is None and o["emptyToken"] is None and o["noToken"] is None


def test_returning_passes_the_full_redirect_url_to_plaid_and_fresh_does_not():
    o = run()
    assert o["returning"]["receivedRedirectUri"] == "https://alaka.hariharan.uk/oauth-return?oauth_state_id=abc-123"
    assert "receivedRedirectUri" not in o["fresh"] and o["fresh"]["token"] == "t1" and o["freshHasHandler"] is True


def test_success_plan_distinguishes_new_link_from_reconnect():
    o = run()
    assert o["planNew"] == {"action": "exchange"} and o["planReconnect"] == {"action": "refresh", "itemId": 9}


def test_reads_the_pass_supabase_js_keeps_in_local_storage():
    o = run()
    assert o["key"] == "sb-fnzgdlutmoqerojzyvqg-auth-token"
    assert o["valid"] == {"token": "jwt.abc"}
    assert o["noExpiryField"] == {"token": "jwt.abc"}


def test_a_lapsed_or_nearly_lapsed_pass_is_not_used_and_says_expired():
    o = run()
    assert o["expired"] == {"token": None, "reason": "expired"}
    assert o["aboutToLapse"] == {"token": None, "reason": "expired"}


def test_no_usable_pass_is_missing_never_fatal():
    o = run()
    for k in ("absent", "garbage", "passNoToken", "passEmptyToken"):
        assert o[k] == {"token": None, "reason": "missing"}, k


def test_bearer_header_only_when_there_is_a_pass():
    o = run()
    assert o["hdrWith"] == {"authorization": "Bearer jwt.abc"}
    assert o["hdrWithout"] == {}


def test_sign_in_problems_become_calm_lines():
    o = run()
    assert o["n401"] == {"text": "Your sign-in has ended.", "needsApp": True}
    assert o["n403"]["needsApp"] is False and "invitation list" in o["n403"]["text"]
    assert o["n403other"] is None and o["n500"] is None
