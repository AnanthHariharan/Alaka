from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session, sessionmaker

from alaka.core import scope, supabase_auth, users
from alaka.core.config import load_config
from alaka.core.db import make_engine
from alaka.plaid_io.client import plaid_client

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


_jwks = {}   # supabase_url -> key provider (fetched lazily, once per process)


def get_jwt_keys() -> supabase_auth.KeyProvider:
    """The public keys that sign-in passes are checked against. A dependency so tests can supply their own."""
    def provider(token: str):
        url = load_config().supabase_url
        if url not in _jwks:
            _jwks[url] = supabase_auth.jwks_key_provider(url)
        return _jwks[url](token)
    return provider


def _unauthorized(code: str) -> HTTPException:
    return HTTPException(401, code, headers={"WWW-Authenticate": "Bearer"})


def get_current_user_id(request: Request, keys=Depends(get_jwt_keys)) -> int | None:
    """Who is asking. Runs for EVERY request (it is an app-level dependency), so a route can't forget to require sign-in.

    Not covered, deliberately: pages and files outside /api (the app shell, /link, static files; they hold no data),
    /api/health, and /api/cron/* (its own secret). Everything else under /api needs a person:
    auth=supabase: a valid Google sign-in pass whose email is on the invite list (the users table);
    auth=dev: the person named by ALAKA_USER_EMAIL, or the only user (local use, and production behind the Vercel gate)."""
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/health" or path.startswith("/api/cron/"):
        return None
    cfg = load_config()
    # The engine is fetched only now, and honouring test overrides by hand, so that unauthenticated callers (and the
    # public paths above) never cause a database connection to be built.
    engine = request.app.dependency_overrides.get(get_engine, get_engine)()
    with sessionmaker(engine)() as s:
        if cfg.auth == "supabase":
            scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise _unauthorized("unauthorized")
            try:
                who = supabase_auth.verify(token.strip(), cfg.supabase_url, keys)
            except supabase_auth.AuthError as e:
                raise _unauthorized(e.code)
            try:
                return users.get_by_email(s, who.email).id
            except users.NoSuchUser:
                raise HTTPException(403, "not_invited")
        try:
            return users.resolve_default(s).id
        except users.NoSuchUser:
            raise HTTPException(503, "no user is configured")


def get_db(owner_id: int | None = Depends(get_current_user_id), engine=Depends(get_engine)) -> Iterator[Session]:
    if owner_id is None:
        raise _unauthorized("unauthorized")   # a data route that is not covered by sign-in must never run unscoped
    s = scope.bind(sessionmaker(engine, expire_on_commit=False)(), owner_id)
    try:
        yield s
    finally:
        s.close()


def get_plaid():
    return plaid_client()
