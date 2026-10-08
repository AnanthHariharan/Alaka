"""Verify the pass (a JWT) that Supabase Auth gives a browser after "Sign in with Google".

Security properties, each pinned by a test:
* the signature must verify against the project's PUBLIC keys (ES256/RS256 from its JWKS). The algorithm list is fixed
  here, never read from the token, and never includes the shared-secret HS* family or "none", so a forged pass signed
  with a public key as an HMAC secret, or with no signature, is rejected;
* issuer, audience ("authenticated") and expiry must all be right;
* the pass must carry an email that Google has verified, and the provider must be Google, so enabling another sign-in
  method later cannot let someone claim an address they do not own.
Who is *allowed in* is not decided here: the caller matches the email against the users table (the invite list).
"""
from collections.abc import Callable
from dataclasses import dataclass

import jwt
from jwt import PyJWKClient

ALGORITHMS = ["ES256", "RS256"]
AUDIENCE = "authenticated"


class AuthError(Exception):
    """`code` is what the API returns and the UI keys on: 'unauthorized' or 'session_expired'."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Identity:
    email: str
    subject: str


KeyProvider = Callable[[str], object]   # token -> public key


def jwks_key_provider(supabase_url: str) -> KeyProvider:
    """Fetches the project's public keys (cached; refreshed when a pass names a key we haven't seen)."""
    client = PyJWKClient(f"{supabase_url}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=3600, timeout=5)
    return lambda token: client.get_signing_key_from_jwt(token).key


def verify(token: str, supabase_url: str, keys: KeyProvider) -> Identity:
    try:
        claims = jwt.decode(
            token, keys(token), algorithms=ALGORITHMS, audience=AUDIENCE, issuer=f"{supabase_url}/auth/v1", leeway=10,
            options={"require": ["exp", "sub", "aud", "iss"]})
    except jwt.ExpiredSignatureError:
        raise AuthError("session_expired")
    except Exception:   # bad signature, wrong issuer/audience, malformed, unknown key, key fetch failed...
        raise AuthError("unauthorized")
    email = claims.get("email")
    meta, app_meta = claims.get("user_metadata") or {}, claims.get("app_metadata") or {}
    if not isinstance(email, str) or not email or meta.get("email_verified") is not True or app_meta.get("provider") != "google":
        raise AuthError("unauthorized")
    return Identity(email=email.strip().lower(), subject=str(claims["sub"]))
