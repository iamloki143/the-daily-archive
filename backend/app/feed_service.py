"""Backward-compatible facade over the 0.7.0 ingestion pipeline.

The original single-file implementation (blocking sync inside a daemon thread, stale counters, one
attempt per feed) was replaced by:

    app.providers.*        fetching + parsing per provider
    app.ingestion          validation, de-duplication, metadata, storage
    app.sync_manager       scheduling, retries, health, run history

Names other modules used to import from here are re-exported so nothing breaks.
"""
from __future__ import annotations

from .ingestion import IngestStats, ingest_and_index
from .providers.rss import child_text, local_name, parse_feed          # noqa: F401  (re-exports)
from .sync_manager import get_sync_status, scheduler                    # noqa: F401
from .text_utils import canonical_url, clean_html, parse_datetime, utc_iso, now_iso  # noqa: F401


def published_iso(raw: str) -> str:
    """Legacy helper: ISO-8601 UTC for a raw feed date. Unlike the old version it does NOT invent
    'now' for missing dates - it returns '' so callers can decide (the pipeline records date_basis)."""
    dt = parse_datetime(raw)
    return utc_iso(dt) if dt else ""


def store_entries(feed_config: dict, entries: list[dict]) -> dict:
    """Legacy entry point: persist already-parsed entries through the unified pipeline."""
    provider = feed_config.get("provider") or "rss"
    stats: IngestStats = ingest_and_index(entries, provider=provider, feed=feed_config)
    return {"publisher": feed_config.get("publisher", "Global news source"), "category": feed_config.get("category", "World Politics"),
            "checked": stats.received - stats.invalid, "added": stats.inserted, **stats.as_dict()}


def sync_all_feeds() -> dict:
    """Legacy blocking entry point (CLI/tests). The API uses scheduler.trigger() and never blocks."""
    result = scheduler.trigger(wait=True, timeout=1800)
    return {**get_sync_status(), "status": result.get("status", "ok")}
