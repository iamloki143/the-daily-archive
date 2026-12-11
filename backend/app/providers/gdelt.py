"""GDELT DOC 2.0 API provider (keyless).

Docs: https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/  (operators: sourcecountry:, sourcelang:,
domain:, theme:; params: query, mode=artlist, format=json, maxrecords<=250, timespan, sort).
GDELT publishes no numeric rate limit and answers excess traffic with HTTP 429, so:
  * requests are strictly sequential and spaced by GDELT_MIN_INTERVAL_SECONDS,
  * 429/5xx are retried with exponential backoff (Retry-After honoured),
  * the caller (sync_manager) rotates queries and persists failures for later recovery.

Caveat stored with every article: GDELT's `seendate` is when GDELT FIRST SAW the article, not the
publisher's publication time, so date_basis='provider_seen'.
"""
from __future__ import annotations

import json

from ..config import settings
from ..http_client import FetchError, PoliteHttp, http as default_http

PROVIDER = "gdelt"


class GdeltQueryError(Exception):
    """GDELT answered 200 with a plain-text error (query too short/common, bad syntax...)."""


def build_params(query: str, *, timespan: str | None = None, max_records: int | None = None) -> dict:
    return {"query": query, "mode": "artlist", "format": "json",
            "maxrecords": str(min(250, max(1, max_records or settings.GDELT_MAX_RECORDS))),
            "timespan": timespan or settings.GDELT_TIMESPAN, "sort": "datedesc"}


def parse_response(text: str) -> list[dict]:
    """JSON body -> entries. Plain-text bodies are classified as rate limit vs. query error."""
    body = (text or "").strip()
    if not body:
        return []
    try:
        data = json.loads(body, strict=False)
    except json.JSONDecodeError:
        low = body.lower()
        if "limit requests" in low or "rate limit" in low or "too many requests" in low:
            raise FetchError(f"GDELT rate limit: {body[:120]}", kind="rate_limited", status=200)
        raise GdeltQueryError(body[:160])
    articles = data.get("articles") if isinstance(data, dict) else None
    entries = []
    for a in articles or []:
        if not isinstance(a, dict):
            continue
        url = (a.get("url") or "").strip()
        domain = (a.get("domain") or "").strip()
        entries.append({
            "title": a.get("title") or "", "link": url, "summary": "",
            "published": a.get("seendate") or "", "updated": "", "date_basis": "provider_seen",
            "image": a.get("socialimage") or "", "is_video": False,
            "source": domain, "source_url": domain,
            "language": a.get("language") or "", "source_country": a.get("sourcecountry") or "",
        })
    return entries


def fetch(query: str, *, client: PoliteHttp | None = None, stop=None, timespan: str | None = None,
          max_records: int | None = None) -> tuple[list[dict], dict]:
    client = client or default_http
    result = client.get(settings.GDELT_URL, params=build_params(query, timespan=timespan, max_records=max_records),
                        key="gdelt", min_interval=settings.GDELT_MIN_INTERVAL_SECONDS, timeout=30,
                        max_retries=settings.GDELT_MAX_RETRIES, backoff_base=8.0, backoff_cap=90.0,
                        max_bytes=8 * 1024 * 1024, stop=stop, headers={"Accept": "application/json"})
    return parse_response(result.text), {"status": result.status, "attempts": result.attempts}
