"""Compatibility layer. Global providers now live in app.providers (gdelt, newsdata, google_news) and
run through app.sync_manager. These helpers keep the 0.5/0.6 import surface and tests working."""
from __future__ import annotations

from .config import settings
from .database import SessionLocal
from .providers import gdelt as _gdelt, newsdata as _newsdata
from .text_utils import clean_html, is_http_url, parse_datetime, utc_iso


def _gdelt_date(value: str) -> str:
    dt = parse_datetime(value)
    return utc_iso(dt) if dt else ""


def _gdelt_entries(payload: dict, fallback_category: str) -> list[dict]:
    import json
    rows = []
    for e in _gdelt.parse_response(json.dumps(payload)):
        title = clean_html(e["title"])
        if not title or not is_http_url(e["link"]):
            continue
        rows.append({**e, "title": title, "published": _gdelt_date(e["published"]), "category": fallback_category})
    return rows


def provider_status() -> dict:
    """Configuration + persisted health per global provider (never includes keys)."""
    from .sync_manager import provider_overview
    db = SessionLocal()
    try:
        live = {p["provider"]: p for p in provider_overview(db)}
    finally:
        db.close()
    return {
        "gdelt": {"enabled": settings.GDELT_ENABLED, "requires_key": False, **{k: live["gdelt"][k] for k in ("status", "last_success_at", "last_error", "next_due_at", "consecutive_failures")}},
        "google_news": {"enabled": settings.GOOGLE_NEWS_ENABLED, "requires_key": False, **{k: live["google_news"][k] for k in ("status", "last_success_at", "last_error", "next_due_at", "consecutive_failures")}},
        "newsdata": {"enabled": _newsdata.configured(), "requires_key": True, "configured": _newsdata.configured(),
                     **{k: live["newsdata"][k] for k in ("status", "last_success_at", "last_error", "next_due_at", "consecutive_failures")}},
    }
