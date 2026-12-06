from sqlalchemy import Boolean, Integer, String, Text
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
    published_at: Mapped[str] = mapped_column(String(80))
    event_date: Mapped[str] = mapped_column(String(80), default="")
    ai_explanation: Mapped[str] = mapped_column(Text, default="")
    detailed_summary: Mapped[str] = mapped_column(Text, default="")
    detailed_summary_basis: Mapped[str] = mapped_column(String(40), default="")
    is_video: Mapped[bool] = mapped_column(Boolean, default=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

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


class HistoricalTimeline(Base):
    __tablename__ = "historical_timelines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    timeline_json: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[str] = mapped_column(String(80), default="")
