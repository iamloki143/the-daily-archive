"""Google News RSS (edition feeds and keyword searches).

Google News exposes public RSS endpoints but no official API or published terms; treat it as a
best-effort discovery source. Entry links are news.google.com redirect URLs; the original
publisher comes from <source url="...">, which the RSS parser captures.
"""
from __future__ import annotations

from ..config import settings
from ..http_client import PoliteHttp
from ..news_sources import google_search_url
from .rss import fetch_feed

PROVIDER = "google_news"


def fetch(feed: dict, *, client: PoliteHttp | None = None, stop=None):
    entries, meta, info = fetch_feed(feed, client=client, provider_key="google_news",
                                     min_interval=settings.GOOGLE_NEWS_MIN_INTERVAL_SECONDS, stop=stop)
    for e in entries:
        # Edition language is feed-level metadata; the edition country is NOT the publisher country.
        e["language"] = e.get("language") or feed.get("language", "")
    return entries, meta, info


def topic_feed(topic_name: str, aliases: list[str] | None = None, category: str = "World Politics") -> dict:
    terms = [topic_name] + [a for a in (aliases or []) if a.lower() != topic_name.lower()][:3]
    query = " OR ".join(f'"{t}"' for t in terms)
    return {"url": google_search_url(query), "publisher": f"Google News · {topic_name}", "category": category,
            "language": "en", "key": None}
