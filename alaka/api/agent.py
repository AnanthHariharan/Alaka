"""The assistant's endpoints. POST /api/agent/chat streams one answer as server-sent events (one JSON object per
`data:` line; see agent/chat.py for the event types). Sign-in and the per-person scope are the same as every other
data route; the chat opens its own scoped session because it outlives the request handler while it streams."""
import json

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from alaka.agent import chat
from alaka.api.deps import get_current_user_id, get_db, get_engine
from alaka.core import scope, secrets
from alaka.core.config import load_config
from alaka.core.models import AgentConversation

router = APIRouter()


def get_anthropic() -> anthropic.Anthropic | None:
    """The model API client, or None when no key is set. A dependency so tests can supply their own."""
    key = secrets.get(secrets.ANTHROPIC_API_KEY)
    return anthropic.Anthropic(api_key=key, timeout=120.0) if key else None


class Report(BaseModel):
    """The browser's word on one screen tool it carried out (agent/actions.py)."""
    id: str = Field(max_length=100)
    ok: bool
    note: str = Field(max_length=200)


class ChatReq(BaseModel):
    """A new question (`message`), or the browser reporting back on screen tools (`reports`) so the answer can go on."""
    message: str | None = Field(default=None, min_length=1, max_length=4000)
    conversation_id: int | None = None
    reports: list[Report] | None = Field(default=None, min_length=1, max_length=5)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


@router.get("/api/agent")
def status(client=Depends(get_anthropic)):
    return {"available": client is not None}


@router.get("/api/agent/conversations")
def list_conversations(db: Session = Depends(get_db)):
    return chat.conversations(db)


@router.get("/api/agent/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = db.get(AgentConversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "not_found")
    return {"id": conv.id, "title": conv.title, "messages": chat.transcript(db, conv)}


@router.post("/api/agent/chat")
def post_chat(req: ChatReq, owner_id: int | None = Depends(get_current_user_id), engine=Depends(get_engine),
              client=Depends(get_anthropic)):
    if owner_id is None:
        raise HTTPException(401, "unauthorized")
    if client is None:
        raise HTTPException(503, "assistant_not_configured")
    if (req.message is None) == (req.reports is None):
        raise HTTPException(422, "send a message or reports, not both")
    if req.message is not None and not req.message.strip():
        raise HTTPException(422, "empty_message")
    if req.reports is not None and req.conversation_id is None:
        raise HTTPException(422, "reports need a conversation_id")
    db = scope.bind(sessionmaker(engine, expire_on_commit=False)(), owner_id)
    try:
        conv = chat.open_conversation(db, req.conversation_id, req.message or "")
        if req.reports is None:
            turn = chat.run_turn(client, db, load_config(), conv, req.message.strip())
        else:
            reports = {r.id: (r.ok, r.note.strip() or ("done" if r.ok else "not done")) for r in req.reports}
            if not conv.pending or set(reports) != set(conv.pending["waiting"]):
                raise HTTPException(409, "nothing_to_continue")
            turn = chat.resume(client, db, load_config(), conv, reports)
    except LookupError:
        db.close()
        raise HTTPException(404, "not_found")
    except Exception:
        db.close()
        raise

    def events():
        try:
            yield _sse({"type": "conversation", "id": conv.id, "title": conv.title})
            for e in turn:
                yield _sse(e)
        finally:
            db.close()

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
