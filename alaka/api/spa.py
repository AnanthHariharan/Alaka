"""Serves the built React app (web/dist) with a client-side-routing fallback.

Server-side routes (/api/*, /link, /oauth-return, /static) are registered before this and always win. Any other GET
returns index.html so deep links like /net-worth work. Unknown /api/* paths stay a JSON 404, never HTML.
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope


class ImmutableStaticFiles(StaticFiles):
    """Vite fingerprints asset file names, so they can be cached for a year."""

    async def get_response(self, path: str, scope: Scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


def mount_spa(app: FastAPI, dist: Path) -> bool:
    index = dist / "index.html"
    if not index.is_file():
        return False
    if (dist / "assets").is_dir():
        app.mount("/assets", ImmutableStaticFiles(directory=dist / "assets"), name="assets")

    reserved = {"api", "assets", "static", "docs", "redoc", "openapi.json"}  # server-owned: a miss is a real 404, never the app shell

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.split("/", 1)[0] in reserved:
            raise HTTPException(404, "not found")
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})  # new deploys picked up at once

    return True
