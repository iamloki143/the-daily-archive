"""AI News Companion endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from .. import conversation_memory as memory
from ..chat_service import ChatError, answer_question
from ..database import get_db
from ..models import ChatConversation
from ..schemas import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _restore(db: Session, conv: ChatConversation | None) -> dict:
    if not conv:
        return {"conversation": None, "messages": []}
    return {"conversation": memory.conversation_dict(conv),
            "messages": [memory.message_dict(m) for m in memory.messages(db, conv.id)]}


@router.post("")
def chat(payload: ChatRequest, x_client_id: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    try:
        return answer_question(db, message=payload.message, section=payload.section, article_id=payload.article_id,
                               conversation_id=payload.conversation_id, client_id=memory.clean_client_id(x_client_id),
                               retry=payload.retry)
    except ChatError as exc:
        detail = {"message": exc.detail, **exc.extra} if exc.extra else exc.detail
        raise HTTPException(exc.status, detail)


@router.get("/article/{article_id}/latest")
def latest_article_chat(article_id: int, x_client_id: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    return _restore(db, memory.latest_for_article(db, article_id, memory.clean_client_id(x_client_id)))


@router.get("/section/{section}/latest")
def latest_section_chat(section: str, x_client_id: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    return _restore(db, memory.latest_for_section(db, section, memory.clean_client_id(x_client_id)))


@router.get("/conversations")
def list_conversations(article_id: Optional[int] = None, section: Optional[str] = None,
                       limit: int = Query(default=20, ge=1, le=100), x_client_id: Optional[str] = Header(default=None),
                       db: Session = Depends(get_db)):
    cid = memory.clean_client_id(x_client_id)
    query = db.query(ChatConversation)
    if article_id:
        query = query.filter_by(article_id=article_id)
    if section:
        query = query.filter_by(section=section)
    rows = [c for c in query.order_by(ChatConversation.updated_at.desc()).limit(limit * 3).all() if memory.visible_to(c, cid)]
    return [memory.conversation_dict(c) for c in rows[:limit]]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, x_client_id: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    conv = memory.get_conversation(db, conversation_id, memory.clean_client_id(x_client_id))
    if not conv:
        raise HTTPException(404, "Conversation not found")
    return _restore(db, conv)


@router.delete("/conversations/{conversation_id}")
def clear_conversation(conversation_id: int, x_client_id: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    conv = memory.get_conversation(db, conversation_id, memory.clean_client_id(x_client_id))
    if not conv:
        raise HTTPException(404, "Conversation not found")
    memory.delete_conversation(db, conv)
    return {"cleared": conversation_id}
