from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from alaka.api import accounts, cron, dev, insights, links, review, security, sync
from alaka.core.config import Config, load_config

STATIC = Path(__file__).parent / "static"


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or load_config()
    prod = cfg.is_production
    app = FastAPI(title="Alaka", docs_url=None if prod else "/docs", redoc_url=None, openapi_url=None if prod else "/openapi.json")
    # Added innermost-first: origin check, then rate limit, then headers (so even 403/429 responses carry the headers).
    app.add_middleware(security.OriginCheckMiddleware, cfg=cfg)
    app.add_middleware(security.RateLimitMiddleware, cfg=cfg)
    app.add_middleware(security.SecurityHeadersMiddleware, cfg=cfg)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    for r in (links.router, accounts.router, sync.router, review.router, insights.router, cron.router):
        app.include_router(r)
    if not prod:  # the sandbox shortcut must not exist in production
        app.include_router(dev.router)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    return app


app = create_app()
