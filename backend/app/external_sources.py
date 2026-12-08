"""Layer-3 sources: Google News RSS (the app's existing news router) and Wikipedia.

Both are best-effort. Any network error returns an empty list, so the chatbot
falls back to the local archive and says what evidence is missing.
"""
from __future__ import annotations

import hashlib
import logging
import re
from urllib.parse import quote_plus

import requests

from . import cache_service
from .config import settings

logger = logging.getLogger("daily_archive.external")
UA = {"User-Agent": "TheDailyArchive/0.5 (personal news reader)"}


def _cache_key(kind: str, query: str) -> str:
    return f"dailyarchive:ext:{kind}:{hashlib.sha1(query.lower().encode()).hexdigest()[:20]}"


def search_google_news(query: str, limit: int = 6) -> list[dict]:
    """Search the same Google News RSS endpoint the feed router uses for followed topics."""
    key = _cache_key("news", query)
    cached = cache_service.get_json(key)
    if cached is not None:
        return cached[:limit]
    from .feed_service import parse_feed, clean_html  # local import: avoid cycles
    url = "https://news.google.com/rss/search?q=" + quote_plus(query) + "&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        response = requests.get(url, headers=UA, timeout=settings.EXTERNAL_TIMEOUT)
        response.raise_for_status()
        items = []
        for entry in parse_feed(response.content, url)[:12]:
            if not entry.get("title") or not entry.get("link"):
                continue
            items.append({
                "id": None, "kind": "external", "layer": "external", "title": clean_html(entry["title"]),
                "publisher": entry.get("source") or "Google News", "category": "External news",
                "published_at": entry.get("published", ""), "url": entry["link"],
                "excerpt": clean_html(entry.get("summary", ""))[:settings.RETRIEVAL_EXCERPT_CHARS],
                "score": 0.0, "reasons": ["new information"],
            })
        cache_service.set_json(key, items, settings.TTL_EXTERNAL_NEWS)
        return items[:limit]
    except Exception as exc:
        logger.warning("Google News lookup failed: %s", exc)
        return []


def search_wikipedia(query: str, limit: int = 2) -> list[dict]:
    """Encyclopaedic background (intro extract + canonical page URL) for history/definitions."""
    key = _cache_key("wiki", query)
    cached = cache_service.get_json(key)
    if cached is not None:
        return cached[:limit]
    try:
        response = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "format": "json", "generator": "search", "gsrsearch": query,
                    "gsrlimit": 3, "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exlimit": "max",
                    "exchars": 1200, "inprop": "url", "redirects": 1},
            headers=UA, timeout=settings.EXTERNAL_TIMEOUT)
        response.raise_for_status()
        pages = sorted((response.json().get("query", {}).get("pages", {})).values(), key=lambda p: p.get("index", 99))
        items = []
        for page in pages:
            extract = re.sub(r"\s+", " ", page.get("extract", "")).strip()
            if not extract or not page.get("fullurl", "").startswith("https://"):
                continue
            items.append({
                "id": None, "kind": "reference", "layer": "external", "title": page.get("title", ""),
                "publisher": "Wikipedia", "category": "Reference", "published_at": page.get("touched", "")[:10],
                "url": page["fullurl"], "excerpt": extract[:settings.RETRIEVAL_EXCERPT_CHARS + 400],
                "score": 0.0, "reasons": ["historical background"],
            })
        cache_service.set_json(key, items, settings.TTL_REFERENCE)
        return items[:limit]
    except Exception as exc:
        logger.warning("Wikipedia lookup failed: %s", exc)
        return []
