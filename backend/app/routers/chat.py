from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.service import ai_engine, ask
from ..database import get_db
from ..deps import get_current_user
from ..models import ChatMessage, Conversation, User

router = APIRouter(prefix="/api/chat", tags=["chat"])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None


def msg_out(m: ChatMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "payload": m.payload or {},
            "created_at": m.created_at.isoformat()}


def _own(db: Session, user: User, cid: int) -> Conversation:
    conv = db.get(Conversation, cid)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return conv


@router.get("/status")
def status(user: User = Depends(get_current_user)):
    eng = ai_engine()
    return {"engine": eng,
            "description": "Claude AI" if eng == "claude" else
            "Built-in query engine (set ANTHROPIC_API_KEY to enable Claude)"}


@router.get("/conversations")
def conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Conversation).where(Conversation.user_id == user.id)
                      .order_by(Conversation.updated_at.desc()).limit(100))
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat()} for c in rows]


@router.get("/conversations/{cid}")
def conversation(cid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = _own(db, user, cid)
    return {"id": conv.id, "title": conv.title, "messages": [msg_out(m) for m in conv.messages]}


@router.delete("/conversations/{cid}")
def delete_conversation(cid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_own(db, user, cid))
    db.commit()
    return {"ok": True}


@router.post("/ask")
def ask_question(body: AskIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.conversation_id:
        conv = _own(db, user, body.conversation_id)
    else:
        conv = Conversation(user_id=user.id, title="New chat")
        db.add(conv)
        db.flush()
    msg = ask(db, user, conv, body.question.strip())
    return {"conversation_id": conv.id, "title": conv.title, "message": msg_out(msg)}
