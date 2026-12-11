"""Safe, additive, idempotent schema initialisation.

`create_all` creates missing tables; this module adds missing columns/indexes
to tables that already exist. Nothing is dropped, renamed or deleted, so the
user's articles, bookmarks, preferences and followed topics are untouched.
"""
import logging

from sqlalchemy import inspect, text

from . import models  # noqa: F401  (register every table on Base.metadata)
from .database import Base, engine

logger = logging.getLogger("daily_archive.migrations")

# table -> [(column, DDL type + default)]
ADDITIVE_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "articles": [
        ("is_demo", "BOOLEAN NOT NULL DEFAULT 0"),
        ("source_country", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("language", "VARCHAR(40) NOT NULL DEFAULT ''"),
        ("detailed_summary", "TEXT NOT NULL DEFAULT ''"),
        ("detailed_summary_basis", "VARCHAR(40) NOT NULL DEFAULT ''"),
        ("image_credit", "VARCHAR(300) NOT NULL DEFAULT ''"),
        ("updated_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("image_source", "VARCHAR(40) NOT NULL DEFAULT ''"),
        ("image_status", "VARCHAR(20) NOT NULL DEFAULT 'unchecked'"),
        ("image_checked_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("image_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("detailed_summary_sources", "TEXT NOT NULL DEFAULT ''"),
        ("explanation_version", "INTEGER NOT NULL DEFAULT 0"),
        ("explanation_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        # 0.7.0
        ("canonical_url", "VARCHAR(1000) NOT NULL DEFAULT ''"),
        ("headline_key", "VARCHAR(300) NOT NULL DEFAULT ''"),
        ("publisher_domain", "VARCHAR(200) NOT NULL DEFAULT ''"),
        ("provider", "VARCHAR(30) NOT NULL DEFAULT ''"),
        ("via", "VARCHAR(200) NOT NULL DEFAULT ''"),
        ("feed_key", "VARCHAR(60) NOT NULL DEFAULT ''"),
        ("country_code", "VARCHAR(4) NOT NULL DEFAULT ''"),
        ("region", "VARCHAR(30) NOT NULL DEFAULT ''"),
        ("language_code", "VARCHAR(8) NOT NULL DEFAULT ''"),
        ("country_source", "VARCHAR(20) NOT NULL DEFAULT ''"),
        ("language_source", "VARCHAR(20) NOT NULL DEFAULT ''"),
        ("date_basis", "VARCHAR(20) NOT NULL DEFAULT ''"),
        ("article_type", "VARCHAR(20) NOT NULL DEFAULT ''"),
        ("first_ingested_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("last_ingested_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("latest_update_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("source_quality", "FLOAT DEFAULT 0.9")      # nullable on purpose: SQLite 3.45 flags REAL NOT NULL ADD COLUMN in integrity_check,
    ],
    "followed_topics": [
        ("aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("profile_hash", "VARCHAR(40) NOT NULL DEFAULT ''"),
        ("last_backfill_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("last_discovery_at", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("last_discovery_status", "VARCHAR(200) NOT NULL DEFAULT ''"),
        ("matched_through_id", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "chat_conversations": [
        ("summary", "TEXT NOT NULL DEFAULT ''"),
        ("client_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("message_count", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "chat_messages": [("meta_json", "TEXT NOT NULL DEFAULT '{}'")],
    "article_views": [
        ("section", "VARCHAR(80) NOT NULL DEFAULT ''"),
        ("topics_json", "TEXT NOT NULL DEFAULT '[]'"),
    ],
}

INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_articles_published_at ON articles (published_at)",
    "CREATE INDEX IF NOT EXISTS ix_articles_source_url ON articles (source_url)",
    "CREATE INDEX IF NOT EXISTS ix_articles_image_status ON articles (image_status)",
    "CREATE INDEX IF NOT EXISTS ix_articles_canonical_url ON articles (canonical_url)",
    "CREATE INDEX IF NOT EXISTS ix_articles_headline_key ON articles (headline_key)",
    "CREATE INDEX IF NOT EXISTS ix_articles_publisher_domain ON articles (publisher_domain)",
    "CREATE INDEX IF NOT EXISTS ix_articles_country_code ON articles (country_code)",
    "CREATE INDEX IF NOT EXISTS ix_articles_region ON articles (region)",
    "CREATE INDEX IF NOT EXISTS ix_articles_language_code ON articles (language_code)",
    "CREATE INDEX IF NOT EXISTS ix_articles_provider ON articles (provider)",
]


def run_migrations() -> None:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    legacy_without_basis = False
    if "articles" in existing_tables:
        legacy_without_basis = "detailed_summary_basis" not in {c["name"] for c in inspector.get_columns("articles")}
    legacy_without_demo = "articles" in existing_tables and "is_demo" not in {c["name"] for c in inspector.get_columns("articles")}

    Base.metadata.create_all(bind=engine)  # new tables only

    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, columns in ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue  # freshly created by create_all with every column
            present = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns:
                if name not in present:
                    logger.info("Adding column %s.%s", table, name)
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        if legacy_without_demo:
            connection.execute(text("UPDATE articles SET is_demo = 1 WHERE source_url IS NULL OR source_url = ''"))
        if legacy_without_basis:
            # Summaries written by the very old prompt are regenerated on demand.
            connection.execute(text("UPDATE articles SET detailed_summary = ''"))
        for statement in INDEXES:
            connection.execute(text(statement))
        if engine.dialect.name == "sqlite":
            from .search_service import ensure_fts      # additive full-text index (see search_service.py)
            ensure_fts(connection)
