"""Sign-in: the server accepts only a genuine Supabase pass for a verified Google email that is on the invite list.

The tests mint their own passes with a throwaway ES256 key and hand the server the matching public key, so every
attack below is a real forged token run through the real verification code."""
import re
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import text

from alaka.api import deps
from alaka.api.main import create_app
from alaka.core.config import Config
from tests.conftest import fresh_engine

URL = "https://proj.supabase.co"
ISS = f"{URL}/auth/v1"
PRIVATE = ec.generate_private_key(ec.SECP256R1())
OTHER = ec.generate_private_key(ec.SECP256R1())      # a stranger's key
PUBLIC = PRIVATE.public_key()


def mint(email="one@example.test", *, key=PRIVATE, alg="ES256", **over):
    now = int(time.time())
    claims = {"iss": ISS, "aud": "authenticated", "sub": "uuid-" + str(email), "iat": now, "exp": now + 3600, "email": email,
              "app_metadata": {"provider": "google", "providers": ["google"]}, "user_metadata": {"email_verified": True}}
    claims.update(over)
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=alg, headers={"kid": "k1"})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ALAKA_AUTH", "supabase")
    monkeypatch.setenv("SUPABASE_URL", URL)
    eng = fresh_engine()
    with eng.begin() as c:
        c.execute(text("insert into users (id, email, name) values (2, 'Two@Example.test', 'Test Two')"))
    app = create_app(Config(env="local", auth="supabase", supabase_url=URL))
    app.dependency_overrides[deps.get_engine] = lambda: eng
    app.dependency_overrides[deps.get_jwt_keys] = lambda: (lambda token: PUBLIC)
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    return TestClient(app, raise_server_exceptions=False), app


def get(client, token=None, path="/api/me"):
    return client.get(path, headers={"authorization": f"Bearer {token}"} if token else {})


# ---- the good path

def test_a_valid_pass_for_an_invited_email_is_welcome(client):
    c, _ = client
    r = get(c, mint())
    assert r.status_code == 200 and r.json() == {"id": 1, "email": "one@example.test", "name": "Test One", "is_admin": False}


def test_each_person_gets_their_own_data(client):
    c, _ = client
    assert get(c, mint("one@example.test"), "/api/me").json()["id"] == 1
    assert get(c, mint("two@example.test"), "/api/me").json()["id"] == 2


def test_email_matching_ignores_case(client):
    c, _ = client
    assert get(c, mint("TWO@EXAMPLE.TEST")).json()["id"] == 2


# ---- the invite list

def test_signed_in_with_google_but_not_invited_is_403_not_invited(client):
    c, _ = client
    r = get(c, mint("stranger@example.test"))
    assert r.status_code == 403 and r.json()["detail"] == "not_invited"
    assert get(c, mint("stranger@example.test"), "/api/items").status_code == 403


# ---- forged and broken passes

@pytest.mark.parametrize("label,token", [
    ("signed by someone else's key", lambda: mint(key=OTHER)),
    ("wrong issuer", lambda: mint(iss="https://evil.supabase.co/auth/v1")),
    ("wrong audience", lambda: mint(aud="anon")),
    ("no expiry", lambda: mint(exp=None)),
    ("no subject", lambda: mint(sub=None)),
    ("email not verified", lambda: mint(user_metadata={"email_verified": False})),
    ("email verification missing", lambda: mint(user_metadata={})),
    ("not a google sign-in", lambda: mint(app_metadata={"provider": "email"})),
    ("no email", lambda: mint(email=None)),
    ("empty email", lambda: mint(email="")),
    ("garbage", lambda: "not.a.jwt"),
    ("empty", lambda: "x"),
])
def test_bad_passes_are_401(client, label, token):
    c, _ = client
    r = get(c, token())
    assert r.status_code == 401 and r.json()["detail"] == "unauthorized", label


def test_expired_pass_is_401_session_expired(client):
    c, _ = client
    r = get(c, mint(exp=int(time.time()) - 3600))
    assert r.status_code == 401 and r.json()["detail"] == "session_expired"


def test_algorithm_confusion_attack_is_refused(client):
    """Sign with HS256 using the PUBLIC key bytes as the secret: the classic trick against servers that let the token pick."""
    c, _ = client
    secret = PUBLIC.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)   # raw public-key bytes used as an HMAC secret
    now = int(time.time())
    claims = {"iss": ISS, "aud": "authenticated", "sub": "x", "exp": now + 3600, "email": "one@example.test",
              "app_metadata": {"provider": "google"}, "user_metadata": {"email_verified": True}}
    forged = jwt.encode(claims, secret, algorithm="HS256", headers={"kid": "k1"})
    assert get(c, forged).status_code == 401


def test_unsigned_pass_is_refused(client):
    c, _ = client
    now = int(time.time())
    unsigned = jwt.encode({"iss": ISS, "aud": "authenticated", "sub": "x", "exp": now + 3600, "email": "one@example.test",
                           "app_metadata": {"provider": "google"}, "user_metadata": {"email_verified": True}}, None, algorithm="none")
    assert get(c, unsigned).status_code == 401


def test_key_fetch_failure_is_401_not_a_crash(client):
    c, app = client

    def boom(token):
        raise OSError("jwks unreachable")
    app.dependency_overrides[deps.get_jwt_keys] = lambda: boom
    assert get(c, mint()).status_code == 401


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", "Basic abc", "abc", "bearer"])
def test_missing_or_malformed_authorization_is_401(client, header):
    c, _ = client
    r = c.get("/api/me", headers={"authorization": header} if header is not None else {})
    assert r.status_code == 401


# ---- nothing under /api is forgotten

PUBLIC_OK = {("GET", "/api/health")}


def test_every_api_route_refuses_a_visitor_with_no_pass(client):
    """Walk the real route table (via the OpenAPI schema, which lists every route). Anything under /api that answers
    without a pass must be on the short allow-list. A new endpoint someone forgets to protect fails here."""
    c, app = client
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if method.upper() not in {"GET", "POST", "PUT", "PATCH", "DELETE"} or not path.startswith("/api/"):
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            r = c.request(method.upper(), url, json={} if method != "get" else None)
            checked += 1
            if (method.upper(), path) in PUBLIC_OK:
                assert r.status_code == 200
            elif path.startswith("/api/cron/"):
                assert r.status_code in (401, 503), (method, path, r.status_code)   # its own secret: 401 wrong/missing, 503 not configured
            else:
                assert r.status_code == 401, (method, path, r.status_code)
    assert checked >= 25, checked
    # Unknown paths leak nothing either: 401 where the app shell's catch-all exists (production), a plain 404 where it
    # does not (CI builds no web/dist). Never a 200 and never data.
    assert c.get("/api/not-a-route").status_code in (401, 404)


def test_cron_keeps_its_own_secret_not_a_user_pass(client, monkeypatch):
    c, _ = client
    monkeypatch.setenv("CRON_SECRET", "s")
    assert c.get("/api/cron/refresh").status_code == 401
    assert get(c, mint(), "/api/cron/refresh").status_code == 401             # a user's pass is not the cron secret


def test_pages_outside_api_load_without_a_pass(client):
    c, _ = client
    assert c.get("/link").status_code == 200 and c.get("/oauth-return").status_code == 200


# ---- configuration

def test_supabase_auth_requires_its_url():
    with pytest.raises(ValueError):
        Config(auth="supabase")
    with pytest.raises(ValueError):
        Config(auth="supabase", supabase_url="http://insecure.example")
    with pytest.raises(ValueError):
        Config(auth="whatever")


def test_dev_mode_is_unchanged(monkeypatch):
    eng = fresh_engine()
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_engine] = lambda: eng
    assert TestClient(app).get("/api/me").json()["email"] == "one@example.test"
