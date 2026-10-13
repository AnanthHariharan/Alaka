"""HTTP protections: security headers, same-origin check on state-changing requests, rate limiting.

Behind Vercel the only gate is Vercel Authentication, whose cookie the browser sends automatically, so a malicious
page could make your browser POST to this API. The Origin check is what stops that (CSRF).
"""
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from alaka.core.config import Config

STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
# Expensive or account-affecting operations get the tight limit. Reads (e.g. polling /api/sync/runs) do not.
SENSITIVE_WRITE_PREFIXES = ("/api/sync", "/api/link", "/api/dev", "/api/items", "/api/agent")  # /api/agent: each message costs model time
SENSITIVE_ANY_PREFIXES = ("/api/cron",)
SENSITIVE_LIMIT_PER_MINUTE = 10

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cdn.plaid.com",          # no inline script, no eval
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "connect-src 'self' https://*.plaid.com https://fnzgdlutmoqerojzyvqg.supabase.co",   # Supabase Auth (sign-in)
    "frame-src https://cdn.plaid.com https://*.plaid.com",  # Plaid Link runs in an iframe
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
])


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, cfg: Config):
        super().__init__(app)
        self.cfg = cfg

    async def dispatch(self, request, call_next):
        resp = await call_next(request)
        h = resp.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        h["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/api/"):
            h["Cache-Control"] = "no-store"  # financial data: never cached by the browser or an intermediary
        if self.cfg.is_production:
            h["Strict-Transport-Security"] = "max-age=31536000"  # deliberately no includeSubDomains/preload: other hariharan.uk sites
        return resp


class OriginCheckMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, cfg: Config):
        super().__init__(app)
        self.cfg = cfg

    async def dispatch(self, request, call_next):
        if request.method in STATE_CHANGING:
            origin = request.headers.get("origin")
            if origin is None:
                # Browsers always send Origin on cross-site POSTs. Locally, scripts (Streamlit, curl) send none.
                if self.cfg.is_production:
                    return JSONResponse({"detail": "Origin required"}, status_code=403)
            else:
                host = (request.headers.get("host") or "").lower()
                ok = urlparse(origin).netloc.lower() == host or origin in self.cfg.allowed_origins
                if not ok:
                    return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding one-minute window per client. In-memory, so on serverless it is per instance: a modest guard against
    runaway clients, not a substitute for the platform firewall."""

    def __init__(self, app, cfg: Config):
        super().__init__(app)
        self.cfg = cfg
        self.hits: dict[tuple[str, bool], deque] = defaultdict(deque)

    def _client(self, request) -> str:
        if self.cfg.is_production:  # behind the platform proxy the real address is the first forwarded hop
            fwd = request.headers.get("x-forwarded-for")
            if fwd:
                return fwd.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request, call_next):
        path = request.url.path
        sensitive = path.startswith(SENSITIVE_ANY_PREFIXES) or (request.method in STATE_CHANGING and path.startswith(SENSITIVE_WRITE_PREFIXES))
        limit = min(self.cfg.rate_limit_per_minute, SENSITIVE_LIMIT_PER_MINUTE) if sensitive else self.cfg.rate_limit_per_minute
        q, now = self.hits[(self._client(request), sensitive)], time.monotonic()
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            retry = max(1, int(60 - (now - q[0])))
            return JSONResponse({"detail": "Too many requests"}, status_code=429, headers={"Retry-After": str(retry)})
        q.append(now)
        if len(self.hits) > 5000:  # bound memory: drop idle clients
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > 60]:
                self.hits.pop(k, None)
        return await call_next(request)
