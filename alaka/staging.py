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
