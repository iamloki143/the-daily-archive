"""Durable conversation memory (SQLite is the source of truth; Redis is never required)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .models import Article, ChatConversation, ChatMessage, ConversationArticle
from .serializers import parse_json

CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_client_id(value: str | None) -> str:
    return value if value and CLIENT_ID_RE.match(value) else ""


def visible_to(conversation: ChatConversation, client_id: str) -> bool:
    """Conversations created before ownership existed (client_id == '') stay visible."""
    return not conversation.client_id or conversation.client_id == client_id


def get_conversation(db: Session, conversation_id: int, client_id: str) -> ChatConversation | None:
    conv = db.get(ChatConversation, conversation_id)
    return conv if conv and visible_to(conv, client_id) else None


def create_conversation(db: Session, section: str, article_id: int | None, first_message: str, client_id: str) -> ChatConversation:
    now = now_iso()
    conv = ChatConversation(section=section, article_id=article_id, title=first_message[:100], created_at=now,
                            updated_at=now, client_id=client_id, summary="", message_count=0)
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def latest_for_article(db: Session, article_id: int, client_id: str) -> ChatConversation | None:
    query = db.query(ChatConversation).filter(ChatConversation.article_id == article_id)
    for conv in query.order_by(ChatConversation.updated_at.desc()).all():
        if visible_to(conv, client_id):
            return conv
    return None


def latest_for_section(db: Session, section: str, client_id: str) -> ChatConversation | None:
    for conv in db.query(ChatConversation).filter_by(section=section).order_by(ChatConversation.updated_at.desc()).all():
        if visible_to(conv, client_id):
            return conv
    return None


def add_message(db: Session, conv: ChatConversation, role: str, content: str, sources: list | None = None,
                meta: dict | None = None) -> ChatMessage:
    msg = ChatMessage(conversation_id=conv.id, role=role, content=content,
                      sources_json=json.dumps(sources or [], ensure_ascii=False),
                      meta_json=json.dumps(meta or {}, ensure_ascii=False), created_at=now_iso())
    db.add(msg)
    conv.updated_at = msg.created_at
    conv.message_count = (conv.message_count or 0) + 1
    db.commit()
    db.refresh(msg)
    return msg


def messages(db: Session, conversation_id: int, limit: int | None = None) -> list[ChatMessage]:
    q = db.query(ChatMessage).filter_by(conversation_id=conversation_id).order_by(ChatMessage.id.asc())
    return q.all() if limit is None else q.limit(limit).all()


def last_pending_user_message(db: Session, conversation_id: int) -> ChatMessage | None:
    """The latest user message that has no assistant reply after it (for Retry)."""
    last = db.query(ChatMessage).filter_by(conversation_id=conversation_id).order_by(ChatMessage.id.desc()).first()
    return last if last and last.role == "user" else None


def message_dict(m: ChatMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "sources": parse_json(m.sources_json, []),
            "meta": parse_json(m.meta_json, {}), "created_at": m.created_at}


def conversation_dict(c: ChatConversation) -> dict:
    return {"id": c.id, "section": c.section, "article_id": c.article_id, "title": c.title,
            "summary": c.summary, "message_count": c.message_count, "created_at": c.created_at, "updated_at": c.updated_at}


def record_retrieved(db: Session, conv: ChatConversation, evidence: list[dict], cited: set[int]) -> None:
    now = now_iso()
    for item in evidence:
        if item.get("kind") != "archive" or not item.get("id"):
            continue
        row = db.query(ConversationArticle).filter_by(conversation_id=conv.id, article_id=item["id"]).first()
        was_cited = 1 if item.get("n") in cited else 0
        if row:
            row.times_retrieved += 1
            row.times_cited += was_cited
            row.last_at = now
        else:
            db.add(ConversationArticle(conversation_id=conv.id, article_id=item["id"], times_retrieved=1,
                                       times_cited=was_cited, last_at=now))
    db.commit()


def refresh_summary(db: Session, conv: ChatConversation) -> None:
    """Deterministic (no extra LLM call) running summary of what the reader asked about."""
    user_turns = [m.content for m in messages(db, conv.id) if m.role == "user"]
    asked = " | ".join(q[:90] for q in user_turns[-5:])
    refs = (db.query(Article.headline).join(ConversationArticle, ConversationArticle.article_id == Article.id)
            .filter(ConversationArticle.conversation_id == conv.id)
            .order_by(ConversationArticle.times_cited.desc(), ConversationArticle.last_at.desc()).limit(4).all())
    stories = "; ".join(h[0][:80] for h in refs)
    conv.summary = (f"Reader asked: {asked}." + (f" Stories discussed: {stories}." if stories else ""))[:800]
    db.commit()


def delete_conversation(db: Session, conv: ChatConversation) -> None:
    """User-initiated 'clear conversation'. Only chat rows are removed; articles/bookmarks never are."""
    db.query(ChatMessage).filter_by(conversation_id=conv.id).delete()
    db.query(ConversationArticle).filter_by(conversation_id=conv.id).delete()
    db.delete(conv)
    db.commit()
