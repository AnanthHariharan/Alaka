"""Jev client: async fan-out with bounded concurrency, retry/backoff, and a deterministic answer cache.

Cache key = sha256(state + question spec + model name). Jev is deterministic, so an identical
question never needs asking twice; the model version Jev reports is stored with every answer.
"""
import asyncio
import hashlib
import json
from dataclasses import dataclass, field

from sqlalchemy.orm import Session
from typesafe_sdk import (AsyncTypeSafeClient, ChoiceAnswer, NoulAnswer, RetryPolicy, ScoreAnswer, TypeSafeAPIError,
                          TypeSafeRateLimitError)

from alaka.core import secrets
from alaka.core.models import JevCache


@dataclass
class Request:
    state: dict
    questions: dict  # name -> typesafe Choice/Noul/Score


@dataclass
class Result:
    model: str | None
    answers: dict[str, dict]  # name -> {"kind": choice|noul|score, ...}
    cached: bool = False


@dataclass
class Stats:
    cache_hits: int = 0
    api_calls: int = 0
    failures: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def cache_key(req: Request, model: str) -> str:
    spec = {k: (q.model_dump(mode="json") if hasattr(q, "model_dump") else q) for k, q in req.questions.items()}
    blob = json.dumps({"state": req.state, "questions": spec, "model": model}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _serialize(resp) -> Result:
    out = {}
    for name, a in resp.answers.items():
        if isinstance(a, ChoiceAnswer):
            out[name] = {"kind": "choice", "choice": a.choice, "confidence": a.confidence, "probabilities": a.probabilities}
        elif isinstance(a, NoulAnswer):
            out[name] = {"kind": "noul", "noul": a.noul}
        elif isinstance(a, ScoreAnswer):
            out[name] = {"kind": "score", "score": a.score, "confidence": a.confidence}
    return Result(resp.model, out)


class JevClient:
    def __init__(self, model: str = "jev-latest", concurrency: int = 8, chunk: int = 100):
        self.model, self.concurrency, self.chunk = model, concurrency, chunk
        self.stats = Stats()

    def ask_many(self, db: Session, requests: list[Request], use_cache: bool = True) -> list[Result | None]:
        """One Result per request (None = failed after retries; caller leaves it for the next run)."""
        results: list[Result | None] = [None] * len(requests)
        todo: list[int] = []
        keys = [cache_key(r, self.model) for r in requests]
        for i, k in enumerate(keys):
            hit = db.get(JevCache, k) if use_cache else None
            if hit:
                results[i] = Result(hit.model, hit.answer, cached=True)
                self.stats.cache_hits += 1
            else:
                todo.append(i)
        for s in range(0, len(todo), self.chunk):  # commit cache progressively so an interrupted run resumes
            part = todo[s:s + self.chunk]
            for i, res in zip(part, asyncio.run(self._fetch([requests[i] for i in part]))):
                results[i] = res
                if res is not None:
                    row = db.get(JevCache, keys[i])
                    if row:
                        row.answer, row.model = res.answers, res.model
                    else:
                        db.add(JevCache(key_hash=keys[i], answer=res.answers, model=res.model))
            db.commit()
        return results

    async def _fetch(self, reqs: list[Request]) -> list[Result | None]:
        sem = asyncio.Semaphore(self.concurrency)
        async with AsyncTypeSafeClient(api_key=secrets.require(secrets.TYPESAFE_API_KEY),
                                       retry=RetryPolicy(max_retries=3)) as client:
            async def one(r: Request) -> Result | None:
                async with sem:
                    for attempt in range(5):
                        try:
                            resp = await client.system_one(r.state, r.questions, model=self.model)
                            self.stats.api_calls += 1
                            if getattr(resp, "usage", None):
                                self.stats.input_tokens += resp.usage.input_tokens or 0
                                self.stats.output_tokens += resp.usage.output_tokens or 0
                            return _serialize(resp)
                        except TypeSafeRateLimitError:
                            await asyncio.sleep(2 ** attempt)
                        except TypeSafeAPIError:
                            break  # non-retryable (SDK already retried transient errors)
                        except Exception:  # connection/timeouts after SDK retries: never log request contents
                            await asyncio.sleep(1)
                    self.stats.failures += 1
                    return None
            return await asyncio.gather(*(one(r) for r in reqs))
