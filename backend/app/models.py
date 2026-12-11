from typing import Optional

from sqlalchemy import Boolean, Float, Index, Integer, String, Text, UniqueConstraint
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

    # --- added in 0.7.0 (additive; legacy rows keep '' / 0 until backfilled or re-observed) -----
    canonical_url: Mapped[str] = mapped_column(String(1000), default="", server_default="")   # normalised identity key
    headline_key: Mapped[str] = mapped_column(String(300), default="", server_default="")
    publisher_domain: Mapped[str] = mapped_column(String(200), default="", server_default="")
    provider: Mapped[str] = mapped_column(String(30), default="", server_default="")        # rss|gdelt|google_news|newsdata
    via: Mapped[str] = mapped_column(String(200), default="", server_default="")            # feed / aggregator label
    feed_key: Mapped[str] = mapped_column(String(60), default="", server_default="")
    country_code: Mapped[str] = mapped_column(String(4), default="", server_default="")    # ISO-3166 alpha-2 of the SOURCE
    region: Mapped[str] = mapped_column(String(30), default="", server_default="")
    language_code: Mapped[str] = mapped_column(String(8), default="", server_default="")    # ISO 639-1
    country_source: Mapped[str] = mapped_column(String(20), default="", server_default="")  # provider|feed|publisher|domain
    language_source: Mapped[str] = mapped_column(String(20), default="", server_default="") # provider|feed|publisher|detected
    date_basis: Mapped[str] = mapped_column(String(20), default="", server_default="")      # published|provider_seen|ingested
    article_type: Mapped[str] = mapped_column(String(20), default="", server_default="")    # report|analysis|opinion|speculative
    first_ingested_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    last_ingested_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    latest_update_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    source_quality: Mapped[float | None] = mapped_column(Float, nullable=True, default=0.9, server_default="0.9")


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
    # added in 0.7.0
    aliases_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")        # user-supplied aliases
    profile_hash: Mapped[str] = mapped_column(String(40), default="", server_default="")      # matcher profile used for last backfill
    last_backfill_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    last_discovery_at: Mapped[str] = mapped_column(String(80), default="", server_default="")
    last_discovery_status: Mapped[str] = mapped_column(String(200), default="", server_default="")
    matched_through_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # all article ids <= this were evaluated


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


# ======================================================================= 0.7.0 tables


class TopicMatch(Base):
    """Persisted link: this article genuinely matches this followed topic (and why)."""
    __tablename__ = "topic_matches"
    __table_args__ = (UniqueConstraint("topic_id", "article_id", name="uq_topic_match"),
                      Index("ix_topic_matches_article", "article_id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic_id: Mapped[int] = mapped_column(Integer, index=True)
    article_id: Mapped[int] = mapped_column(Integer)
    strength: Mapped[float] = mapped_column(Float, default=0.0)
    match_type: Mapped[str] = mapped_column(String(20), default="")       # exact|related|keyword
    field: Mapped[str] = mapped_column(String(20), default="")            # headline|lead|body
    matched_term: Mapped[str] = mapped_column(String(160), default="")
    mentions: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String(80), default="")


class Event(Base):
    """A developing story: several publishers reporting the same real-world event."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300))                       # always one member headline, attributed
    title_article_id: Mapped[int] = mapped_column(Integer, default=0)
    category: Mapped[str] = mapped_column(String(80), default="", index=True)
    first_reported_at: Mapped[str] = mapped_column(String(80), default="", index=True)
    latest_update_at: Mapped[str] = mapped_column(String(80), default="", index=True)
    article_count: Mapped[int] = mapped_column(Integer, default=0)
    publisher_count: Mapped[int] = mapped_column(Integer, default=0)
    reporting_countries_json: Mapped[str] = mapped_column(Text, default="[]")   # countries of the reporting publishers
    mentioned_countries_json: Mapped[str] = mapped_column(Text, default="[]")   # countries named in headlines
    languages_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String(80), default="")


class EventArticle(Base):
    __tablename__ = "event_articles"
    __table_args__ = (UniqueConstraint("article_id", name="uq_event_article"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    article_id: Mapped[int] = mapped_column(Integer, index=True)
    similarity: Mapped[float] = mapped_column(Float, default=0.0)
    added_at: Mapped[str] = mapped_column(String(80), default="")


class ProviderState(Base):
    __tablename__ = "provider_state"
    provider: Mapped[str] = mapped_column(String(30), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="idle")       # idle|running|ok|partial|failed|disabled|unconfigured
    last_started_at: Mapped[str] = mapped_column(String(80), default="")
    last_finished_at: Mapped[str] = mapped_column(String(80), default="")
    last_success_at: Mapped[str] = mapped_column(String(80), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    next_due_at: Mapped[str] = mapped_column(String(80), default="")
    last_requests: Mapped[int] = mapped_column(Integer, default=0)
    last_inserted: Mapped[int] = mapped_column(Integer, default=0)
    total_inserted: Mapped[int] = mapped_column(Integer, default=0)
    usage_day: Mapped[str] = mapped_column(String(10), default="")        # YYYY-MM-DD (UTC) for daily quota accounting
    usage_requests: Mapped[int] = mapped_column(Integer, default=0)


class SourceState(Base):
    """Health of one feed / query / edition. Failures are persisted so they recover after restarts."""
    __tablename__ = "source_state"
    source_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), index=True)
    label: Mapped[str] = mapped_column(String(300), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    status: Mapped[str] = mapped_column(String(20), default="new")        # new|ok|error|rate_limited|disabled|cached
    http_status: Mapped[int] = mapped_column(Integer, default=0)
    last_attempt_at: Mapped[str] = mapped_column(String(80), default="")
    last_success_at: Mapped[str] = mapped_column(String(80), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    not_found_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[str] = mapped_column(String(80), default="")
    last_items: Mapped[int] = mapped_column(Integer, default=0)
    last_inserted: Mapped[int] = mapped_column(Integer, default=0)
    total_inserted: Mapped[int] = mapped_column(Integer, default=0)
    total_attempts: Mapped[int] = mapped_column(Integer, default=0)
    total_failures: Mapped[int] = mapped_column(Integer, default=0)


class SyncRun(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")  # schedule|manual|startup|topic
    providers: Mapped[str] = mapped_column(String(200), default="")
    started_at: Mapped[str] = mapped_column(String(80), default="", index=True)
    finished_at: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="running")    # running|ok|partial|failed
    sources_total: Mapped[int] = mapped_column(Integer, default=0)
    sources_ok: Mapped[int] = mapped_column(Integer, default=0)
    sources_failed: Mapped[int] = mapped_column(Integer, default=0)
    sources_skipped: Mapped[int] = mapped_column(Integer, default=0)
    received: Mapped[int] = mapped_column(Integer, default=0)             # valid entries received from providers
    inserted: Mapped[int] = mapped_column(Integer, default=0)             # NEW rows
    refreshed: Mapped[int] = mapped_column(Integer, default=0)            # already known, metadata refreshed
    duplicate_url: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_headline: Mapped[int] = mapped_column(Integer, default=0)
    invalid: Mapped[int] = mapped_column(Integer, default=0)
    articles_before: Mapped[int] = mapped_column(Integer, default=0)
    articles_after: Mapped[int] = mapped_column(Integer, default=0)
    errors_json: Mapped[str] = mapped_column(Text, default="[]")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")


class ProviderCache(Base):
    """Short-lived cache of provider responses so identical queries are not repeated."""
    __tablename__ = "provider_cache"
    cache_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    fetched_at: Mapped[str] = mapped_column(String(80), default="")
    expires_at: Mapped[str] = mapped_column(String(80), default="")
    item_count: Mapped[int] = mapped_column(Integer, default=0)


class SyncLease(Base):
    """Cross-process lock (several workers/containers must not run the same job at once)."""
    __tablename__ = "sync_lease"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    holder: Mapped[str] = mapped_column(String(80), default="")
    expires_at: Mapped[str] = mapped_column(String(80), default="")
