"""Free-first global news discovery providers.

GDELT DOC is the keyless global discovery layer. NewsData.io is optional and
only activates when the user supplies a free API key. Publisher RSS remains
an independent source layer in feed_service.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any

import requests

from .config import settings
from .feed_service import clean_html, published_iso, store_entries

logger = logging.getLogger("daily_archive.global_news")
_PROVIDER_LOCK = threading.Lock()
_LAST_GDELT_CALL = 0.0
PROVIDER_STATUS: dict[str, dict[str, Any]] = {
    "gdelt": {"enabled": True, "status": "not_checked", "checked_at": None, "added": 0, "error": ""},
    "newsdata": {"enabled": bool(settings.NEWSDATA_API_KEY), "status": "disabled_no_api_key", "checked_at": None, "added": 0, "error": ""},
}

# A balanced set of broad global queries. Queries intentionally cover event
# reporting rather than a hard-coded list of followed personalities/brands.
GDELT_QUERIES = [
    ("World Politics", '(election OR parliament OR government OR diplomacy OR conflict OR ceasefire OR protest OR sanctions)'),
    ("Business", '(economy OR inflation OR trade OR company OR industry OR markets OR central bank OR employment)'),
    ("Technology", '(technology OR artificial intelligence OR cybersecurity OR semiconductor OR software OR internet)'),
    ("Science", '(science OR research OR space OR climate OR health OR medicine OR discovery)'),
    ("Sports", '(football OR soccer OR cricket OR tennis OR basketball OR Olympics OR championship)'),
    ("Entertainment", '(film OR cinema OR music OR television OR streaming OR gaming OR culture)'),
]


def _gdelt_date(value: str) -> str:
    value = (value or "").strip()
    try:
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except ValueError:
        return published_iso(value)


def _gdelt_entries(payload: dict, fallback_category: str) -> list[dict]:
    entries = []
    for row in payload.get("articles", []) or []:
        title = clean_html(row.get("title", ""))
        url = (row.get("url") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        domain = (row.get("domain") or "").strip()
        entries.append({
            "title": title,
            "link": url,
            "summary": "",
            "published": _gdelt_date(row.get("seendate", "")),
            "image": row.get("socialimage") or "",
            "is_video": False,
            "source": domain,
            "category": fallback_category,
            "language": row.get("language", ""),
            "source_country": row.get("sourcecountry", ""),
        })
    return entries


def fetch_gdelt() -> dict:
    """Fetch global articles from GDELT, respecting its conservative cadence."""
    global _LAST_GDELT_CALL
    added = checked = successful = 0
    errors: list[str] = []
    with _PROVIDER_LOCK:
        for index, (category, query) in enumerate(GDELT_QUERIES):
            # GDELT asks API consumers to avoid rapid-fire requests. Keep at
            # least five seconds between requests, including across syncs.
            wait_for = 5.2 - (time.monotonic() - _LAST_GDELT_CALL)
            if wait_for > 0:
                time.sleep(wait_for)
            try:
                response = requests.get(
                    "https://api.gdeltproject.org/api/v2/doc/doc",
                    params={"query": query, "mode": "artlist", "format": "json",
                            "maxrecords": 50, "timespan": "24h", "sort": "HybridRel"},
                    headers={"User-Agent": "TheDailyArchive/1.0 (global news reader)"},
                    timeout=30,
                )
                _LAST_GDELT_CALL = time.monotonic()
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("GDELT returned an unexpected response")
                entries = _gdelt_entries(payload, category)
                result = store_entries({"publisher": "GDELT Global Monitor", "category": category}, entries)
                added += result["added"]
                checked += result["checked"]
                successful += 1
            except Exception as exc:
                _LAST_GDELT_CALL = time.monotonic()
                message = f"{category}: {str(exc)[:180]}"
                errors.append(message)
                logger.warning("GDELT query failed: %s", message)
    status = "ok" if successful else "failed"
    PROVIDER_STATUS["gdelt"].update({
        "enabled": True, "status": status, "checked_at": datetime.now(timezone.utc).isoformat(),
        "added": added, "checked": checked, "successful_queries": successful,
        "total_queries": len(GDELT_QUERIES), "error": "; ".join(errors),
    })
    return {"provider": "GDELT", "added": added, "checked": checked,
            "successful_queries": successful, "errors": errors}


def _metadata_text(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item) for item in value if item is not None)
    return str(value or "")


def fetch_newsdata() -> dict | None:
    """Optional free-tier NewsData.io integration; no key is shipped in source."""
    api_key = settings.NEWSDATA_API_KEY
    if not api_key:
        PROVIDER_STATUS["newsdata"].update({"enabled": False, "status": "disabled_no_api_key"})
        return None
    try:
        response = requests.get(
            "https://newsdata.io/api/1/latest",
            params={"apikey": api_key, "size": 10},
            headers={"User-Agent": "TheDailyArchive/1.0"}, timeout=25,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") == "error":
            raise RuntimeError(str(payload.get("results", {}).get("message", "NewsData API error")))
        entries = []
        for row in payload.get("results", []) or []:
            title = clean_html(row.get("title") or "")
            link = (row.get("link") or "").strip()
            if not title or not link:
                continue
            entries.append({
                "title": title, "link": link,
                "summary": row.get("description") or row.get("content") or "",
                "published": row.get("pubDate") or "", "image": row.get("image_url") or "",
                "is_video": False, "source": row.get("source_name") or row.get("source_id") or "NewsData",
                "language": _metadata_text(row.get("language")),
                "source_country": _metadata_text(row.get("country")),
            })
        result = store_entries({"publisher": "NewsData.io Global", "category": "World Politics"}, entries)
        PROVIDER_STATUS["newsdata"].update({"enabled": True, "status": "ok", "checked_at": datetime.now(timezone.utc).isoformat(), "added": result["added"], "error": ""})
        return {"provider": "NewsData.io", **result}
    except Exception as exc:
        message = str(exc)[:240]
        PROVIDER_STATUS["newsdata"].update({"enabled": True, "status": "error", "checked_at": datetime.now(timezone.utc).isoformat(), "error": message})
        logger.warning("NewsData.io fetch failed: %s", message)
        return {"provider": "NewsData.io", "added": 0, "checked": 0, "error": message}


def fetch_global_news() -> list[dict]:
    results = [fetch_gdelt()]
    optional = fetch_newsdata()
    if optional is not None:
        results.append(optional)
    return results


def provider_status() -> dict:
    return {name: dict(value) for name, value in PROVIDER_STATUS.items()}
