from typing import Optional

from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    category: Mapped[str] = mapped_column(String(80), index=True)
    headline: Mapped[str] = mapped_column(String(300))
    subheading: Mapped[str] = mapped_column(String(500), default="")
    content: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str] = mapped_column(String(1000), default="")
    image_credit: Mapped[str] = mapped_column(String(300), default="")
    source_name: Mapped[str] = mapped_column(String(200), default="Sample newsroom")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    source_country: Mapped[str] = mapped_column(String(80), default="", server_default="")
    language: Mapped[str] = mapped_column(String(40), default="", server_default="")
    published_at: Mapped[str] = mapped_column(String(80))
    event_date: Mapped[str] = mapped_column(String(80), default="")
    ai_explanation: Mapped[str] = mapped_column(Text, default="")
    detailed_summary: Mapped[str] = mapped_column(Text, default="")
    detailed_summary_basis: Mapped[str] = mapped_column(String(40), default="")
    is_video: Mapped[bool] = mapped_column(Boolean, default=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    # --- added in 0.5.0 (all additive, see migrations.py) -----------------
    updated_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    image_source: Mapped[str] = mapped_column(String(40), default="", server_default="")
    image_status: Mapped[str] = mapped_column(String(20), default="unchecked", server_default="unchecked")
    image_checked_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    image_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    detailed_summary_sources: Mapped[str] = mapped_column(Text, default="", server_default="")
    explanation_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    explanation_at: Mapped[str] = mapped_column(String(80), default="", server_default="")


class Preference(Base):
    __tablename__ = "preferences"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(80), unique=True)
    followed: Mapped[bool] = mapped_column(Boolean, default=False)


class Bookmark(Base):
    __tablename__ = "bookmarks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(Integer, unique=True)


class FollowedTopic(Base):
    __tablename__ = "followed_topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    topic_type: Mapped[str] = mapped_column(String(40), default="Other")
    created_at: Mapped[str] = mapped_column(String(80), default="")


class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    section: Mapped[str] = mapped_column(String(80), index=True)
    article_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[str] = mapped_column(String(80))
    updated_at: Mapped[str] = mapped_column(String(80), index=True)
    # added in 0.5.0
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    client_id: Mapped[str] = mapped_column(String(64), default="", server_default="")
    message_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    conversation_id: Mapped[int] = mapped_column(Integer, index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String(80))
    meta_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")


class ArticleView(Base):
    __tablename__ = "article_views"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    article_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    viewed_at: Mapped[str] = mapped_column(String(80))
    view_count: Mapped[int] = mapped_column(Integer, default=1)
    # added in 0.5.0
    section: Mapped[str] = mapped_column(String(80), default="", server_default="")
    topics_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")


class ConversationArticle(Base):
    """Which archive articles a conversation retrieved / cited (reading memory)."""
    __tablename__ = "conversation_articles"
    __table_args__ = (UniqueConstraint("conversation_id", "article_id", name="uq_conversation_article"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(Integer, index=True)
    article_id: Mapped[int] = mapped_column(Integer, index=True)
    times_retrieved: Mapped[int] = mapped_column(Integer, default=1)
    times_cited: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[str] = mapped_column(String(80), default="")


class ImageBlock(Base):
    """Normalised image keys known to be generic (site logos, shared defaults)."""
    __tablename__ = "image_blocklist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    image_key: Mapped[str] = mapped_column(String(1000), unique=True, index=True)
    reason: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[str] = mapped_column(String(80), default="")


class ArticleEntity(Base):
    """Canonical named entities extracted from an article."""
    __tablename__ = "article_entities"
    __table_args__ = (UniqueConstraint("article_id", "entity_key", name="uq_article_entity"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(Integer, index=True)
    entity_key: Mapped[str] = mapped_column(String(160), index=True)
    name: Mapped[str] = mapped_column(String(160))
    entity_type: Mapped[str] = mapped_column(String(40), default="Other")
    category: Mapped[str] = mapped_column(String(80), default="")


class ArticleTopic(Base):
    """Headline keywords and broad section topics linked to an article."""
    __tablename__ = "article_topics"
    __table_args__ = (UniqueConstraint("article_id", "topic_key", name="uq_article_topic"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(Integer, index=True)
    topic_key: Mapped[str] = mapped_column(String(160), index=True)
    name: Mapped[str] = mapped_column(String(160))
    topic_type: Mapped[str] = mapped_column(String(40), default="Keyword")
    weight: Mapped[float] = mapped_column(default=0.5)
