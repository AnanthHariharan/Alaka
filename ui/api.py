"""Thin client for the Alaka API. The UI never touches the database directly (so it can be thrown away)."""
import os

import httpx

BASE = os.environ.get("ALAKA_API", "http://127.0.0.1:8000")


def get(path: str, **params):
    r = httpx.get(BASE + path, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def post(path: str, json=None):
    r = httpx.post(BASE + path, json=json or {}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(r.json().get("detail", r.text))
    return r.json()


def put(path: str, json=None):
    r = httpx.put(BASE + path, json=json or {}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(r.json().get("detail", r.text))
    return r.json()
