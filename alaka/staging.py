"""Probe a deployment AS A STRANGER (no login, no cookies) and report whether anything answers.

Behind Vercel Authentication every request should be stopped at the platform: 401, or a redirect to a login page.
Anything that reaches the app (a 200, or even a 500 from a crashing handler) is a hole. The report never includes
response bodies, so it cannot repeat leaked data.
"""
from dataclasses import dataclass, field

import httpx

STOPPED = {301, 302, 303, 307, 308, 401, 403}   # blocked at the gate (redirect to login / refused)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    base_url: str
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def __str__(self) -> str:
        return "\n".join(f"{'PASS' if c.ok else 'FAIL'}  {c.name}: {c.detail}" for c in self.checks)


def default_client() -> httpx.Client:
    return httpx.Client(follow_redirects=False, timeout=20, headers={"user-agent": "alaka-gate-probe"})


def probe(base_url: str, client: httpx.Client | None = None) -> Report:
    base = base_url.rstrip("/")
    rep = Report(base)
    c = client or default_client()

    def gated(name: str, path: str, **kw):
        try:
            r = c.get(base + path, **kw)
        except httpx.HTTPError:
            rep.checks.append(Check(name, False, "could not connect"))
            return
        ok = r.status_code in STOPPED
        detail = f"HTTP {r.status_code}" + ("" if ok else " (reached the app!)" if r.status_code < 500 else " (the request reached a crashing handler)")
        rep.checks.append(Check(name, ok, detail))

    gated("app shell", "/")
    gated("deep link", "/net-worth")
    gated("API health", "/api/health")
    gated("financial data", "/api/insights/overview")
    gated("review data", "/api/review/queue")
    gated("link page", "/link")
    gated("OAuth return page", "/oauth-return")
    gated("API docs", "/docs")
    gated("OpenAPI schema", "/openapi.json")
    gated("cron without credentials", "/api/cron/refresh")
    gated("cron with a wrong secret", "/api/cron/refresh", headers={"authorization": "Bearer not-the-secret"})

    plain = base.replace("https://", "http://", 1)
    try:
        r = c.get(plain + "/")
        ok = r.status_code in (301, 302, 307, 308) and str(r.headers.get("location", "")).startswith("https://")
        rep.checks.append(Check("HTTP is redirected to HTTPS", ok, f"HTTP {r.status_code}"))
    except httpx.HTTPError:
        rep.checks.append(Check("HTTP is redirected to HTTPS", False, "could not connect"))
    return rep


# ---- sign-in mode: the Vercel gate is off, so the pages are public on purpose and the API must refuse strangers

REFUSED = {401}                  # a missing/garbage pass is 401 exactly, not a redirect, not a 200, not a crash
REFUSED_WRITE = {401, 403}       # a state-changing request may be stopped by the same-origin check first
HIDDEN = {401, 403, 404}
DOC_MARKERS = ("swagger", '"openapi"', "redoc", "fastapi")   # what the generated API documentation contains


def probe_app_auth(base_url: str, client: httpx.Client | None = None) -> Report:
    """Request the deployment as a stranger when the app itself is the gate (auth=supabase). Public: the page shell,
    /link, /oauth-return (no data in them), /api/health. Everything else under /api must answer 401."""
    base = base_url.rstrip("/")
    rep = Report(base)
    c = client or default_client()

    def check(name: str, method: str, path: str, allowed: set[int], **kw):
        try:
            r = c.request(method, base + path, **kw)
        except httpx.HTTPError:
            rep.checks.append(Check(name, False, "could not connect"))
            return
        ok = r.status_code in allowed
        detail = f"HTTP {r.status_code}" + ("" if ok else " (answered a stranger!)" if r.status_code < 500 else " (the request reached a crashing handler)")
        rep.checks.append(Check(name, ok, detail))

    def docs_hidden(name: str, path: str):
        try:
            r = c.get(base + path)
        except httpx.HTTPError:
            rep.checks.append(Check(name, False, "could not connect"))
            return
        text = r.text.lower() if r.status_code == 200 else ""
        leaks = any(m in text for m in DOC_MARKERS)
        ok = r.status_code in HIDDEN or (r.status_code == 200 and not leaks)
        detail = f"HTTP {r.status_code}" + (" (the app's own page, not API docs)" if ok and r.status_code == 200 else "" if ok else " (API documentation is exposed!)" if leaks else "")
        rep.checks.append(Check(name, ok, detail))

    bad = {"authorization": "Bearer abc.def.ghi"}
    for name, path in (("financial data", "/api/insights/overview"), ("review data", "/api/review/queue"),
                       ("bank connections", "/api/items"), ("accounts", "/api/accounts/manual"), ("budgets", "/api/budgets"),
                       ("who am I", "/api/me")):
        check(name + ", no pass", "GET", path, REFUSED)
    check("an unknown API path", "GET", "/api/not-a-route", {401, 404})
    check("who am I, garbage pass", "GET", "/api/me", REFUSED, headers=bad)
    check("financial data, garbage pass", "GET", "/api/insights/overview", REFUSED, headers=bad)
    check("Plaid link token, no pass", "POST", "/api/link/token", REFUSED_WRITE, json={"kind": "transactions"})
    check("sync now, no pass", "POST", "/api/sync", REFUSED_WRITE)
    check("cron without credentials", "GET", "/api/cron/refresh", {401, 503})
    check("cron with a wrong secret", "GET", "/api/cron/refresh", {401, 503}, headers={"authorization": "Bearer not-the-secret"})
    # The page shell answers every unknown address with its own HTML (200), so "not a 404" is not a leak. What matters is
    # that the real API docs are absent: refused, missing, or just the app shell. The body is inspected, never reported.
    for name, path in (("API docs", "/docs"), ("OpenAPI schema", "/openapi.json"), ("ReDoc", "/redoc")):
        docs_hidden(name, path)
    check("API health is up", "GET", "/api/health", {200})
    check("the sign-in page loads", "GET", "/", {200})

    plain = base.replace("https://", "http://", 1)
    try:
        r = c.get(plain + "/")
        ok = r.status_code in (301, 302, 307, 308) and str(r.headers.get("location", "")).startswith("https://")
        rep.checks.append(Check("HTTP is redirected to HTTPS", ok, f"HTTP {r.status_code}"))
    except httpx.HTTPError:
        rep.checks.append(Check("HTTP is redirected to HTTPS", False, "could not connect"))
    return rep
