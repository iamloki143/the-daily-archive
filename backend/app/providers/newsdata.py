"""NewsData.io provider (optional: active only when NEWSDATA_API_KEY is set).

Verified against NewsData.io documentation: endpoint /api/1/latest (v1 keeps working alongside the
newer v2), params apikey, q, country, category, language, size, page(nextPage token). Free plan:
200 credits/day, 30 credits / 15 min, max 10 articles per request, ~12 h delivery delay, last 48 h.
A request MUST carry at least one filter (q/country/category/language/...), so every query below does.
The base URL is configurable (NEWSDATA_BASE_URL). The key is sent as a query parameter (as the API
requires) and is never logged or returned by any endpoint.
"""
from __future__ import annotations

import json

from ..config import settings
from ..http_client import FetchError, PoliteHttp, http as default_http

PROVIDER = "newsdata"

# Rotated one request at a time; each carries a filter parameter.
QUERY_PLAN = [
    {"id": "world", "category": "world,politics", "label": "World & politics", "desk": "World Politics"},
    {"id": "business", "category": "business", "label": "Business", "desk": "Business"},
    {"id": "technology", "category": "technology,science", "label": "Technology & science", "desk": "Technology"},
    {"id": "sports", "category": "sports", "label": "Sports", "desk": "Sports"},
    {"id": "entertainment", "category": "entertainment", "label": "Entertainment", "desk": "Entertainment"},
    {"id": "india", "country": "in", "label": "India", "desk": "Indian Politics"},
    {"id": "anglosphere", "country": "us,gb,au,ca", "label": "US/UK/AU/CA", "desk": "World Politics"},
    {"id": "africa", "country": "ng,za,ke,eg", "label": "Africa", "desk": "World Politics"},
    {"id": "latam", "country": "br,mx,ar,co", "label": "Latin America", "desk": "World Politics"},
    {"id": "asia", "country": "jp,kr,id,sg", "label": "Asia-Pacific", "desk": "World Politics"},
]


def configured() -> bool:
    return bool(settings.NEWSDATA_API_KEY)


def parse_response(text: str, desk: str = "World Politics") -> list[dict]:
    try:
        data = json.loads(text or "{}", strict=False)
    except json.JSONDecodeError as exc:
        raise FetchError(f"NewsData returned invalid JSON: {exc}", kind="http_error")
    if not isinstance(data, dict):
        raise FetchError("NewsData returned an unexpected payload", kind="http_error")
    if data.get("status") == "error":
        res = data.get("results") if isinstance(data.get("results"), dict) else {}
        raise FetchError(f"NewsData error: {res.get('message') or res.get('code') or 'unknown'}", kind="http_error")
    entries = []
    for a in data.get("results") or []:
        if not isinstance(a, dict):
            continue
        countries = a.get("country")
        langs = a.get("language")
        entries.append({
            "title": a.get("title") or "", "link": a.get("link") or "", "summary": a.get("description") or "",
            "published": a.get("pubDate") or "", "updated": "", "date_basis": "published",
            "image": a.get("image_url") or "", "is_video": bool(a.get("video_url")),
            "source": a.get("source_name") or a.get("source_id") or "", "source_url": a.get("source_url") or "",
            "language": langs if isinstance(langs, str) else "",
            "source_country": countries,   # list of country names; the pipeline keeps it only if unambiguous
            "category": desk,
        })
    return entries


def fetch(plan: dict | None = None, *, query: str | None = None, client: PoliteHttp | None = None, stop=None):
    if not configured():
        raise FetchError("NEWSDATA_API_KEY is not configured", kind="http_error")
    client = client or default_http
    params = {"apikey": settings.NEWSDATA_API_KEY, "size": "10"}
    if query:
        params["q"] = query[:512]
    if plan:
        for k in ("category", "country", "language"):
            if plan.get(k):
                params[k] = plan[k]
    if not any(k in params for k in ("q", "category", "country", "language")):
        params["language"] = "en"     # never send an unfiltered request (the API rejects it)
    result = client.get(settings.NEWSDATA_BASE_URL, params=params, key="newsdata",
                        min_interval=settings.NEWSDATA_MIN_INTERVAL_SECONDS, timeout=25, max_retries=1,
                        backoff_base=15.0, stop=stop, headers={"Accept": "application/json"})
    return parse_response(result.text, (plan or {}).get("desk", "World Politics")), {"status": result.status}
