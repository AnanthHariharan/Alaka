from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from alaka.api import accounts, admin, agent, cron, dev, insights, links, me, review, security, spa, sync
from alaka.api.deps import get_current_user_id
from alaka.core.config import ROOT, Config, load_config

STATIC = Path(__file__).parent / "static"
WEB_DIST = ROOT / "web" / "dist"  # `npm run build` in web/


def create_app(cfg: Config | None = None, web_dist: Path | None = None) -> FastAPI:
    cfg = cfg or load_config()
    prod = cfg.is_production
    app = FastAPI(title="alakā", dependencies=[Depends(get_current_user_id)], docs_url=None if prod else "/docs", redoc_url=None, openapi_url=None if prod else "/openapi.json")
    # Added innermost-first: origin check, then rate limit, then headers (so even 403/429 responses carry the headers).
    app.add_middleware(security.OriginCheckMiddleware, cfg=cfg)
    app.add_middleware(security.RateLimitMiddleware, cfg=cfg)
    app.add_middleware(security.SecurityHeadersMiddleware, cfg=cfg)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    for r in (links.router, me.router, admin.router, accounts.router, sync.router, review.router, insights.router, agent.router, cron.router):
        app.include_router(r)
    if not prod:  # the sandbox shortcut must not exist in production
        app.include_router(dev.router)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    spa.mount_spa(app, web_dist if web_dist is not None else WEB_DIST)  # last: the catch-all must not shadow real routes
    return app


app = create_app()
