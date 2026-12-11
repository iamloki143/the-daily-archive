"""Provider parsers (mocked payloads) and source-registry integrity."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from app import news_sources as NS
from app.http_client import FetchError
from app.providers import gdelt, google_news, newsdata
from app.providers.rss import FeedParseError, parse_feed, parse_feed_ex

RSS = b"""<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Example</title><language>en-gb</language>
<item><title>Storm hits coast</title><link>https://ex.com/a?utm_source=x</link><description>&lt;p&gt;Heavy &lt;b&gt;rain&lt;/b&gt; fell.&lt;/p&gt;</description>
<pubDate>Tue, 08 Dec 2026 10:15:00 GMT</pubDate><media:thumbnail url="https://ex.com/i.jpg" width="800"/></item>
<item><title>Second</title><link>https://ex.com/b</link><dc:date>2026-12-08T09:00:00Z</dc:date></item></channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom" xml:lang="de"><title>t</title>
<entry><title>Atom story</title><link rel="alternate" href="https://ex.de/x"/><published>2026-12-07T08:00:00Z</published>
<updated>2026-12-08T09:30:00Z</updated><summary>Zusammenfassung</summary></entry></feed>"""

GOOGLE = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Google News</title><item>
<title>Markets rally on rate hopes - Reuters</title><link>https://news.google.com/rss/articles/CBMi123?oc=5</link>
<pubDate>Tue, 08 Dec 2026 11:00:00 GMT</pubDate><source url="https://www.reuters.com">Reuters</source></item></channel></rss>"""


def test_rss_parses_entries_dates_images_and_channel_language():
    entries, meta = parse_feed_ex(RSS, "https://ex.com/feed")
    assert meta["language"] == "en-gb" and len(entries) == 2
    first = entries[0]
    assert first["title"] == "Storm hits coast" and first["image"] == "https://ex.com/i.jpg"
    assert "Heavy" in first["summary"] and first["date_basis"] == "published"
    assert entries[1]["published"] == "2026-12-08T09:00:00Z"        # dc:date understood


def test_atom_keeps_published_and_updated_separately():
    (e,), meta = parse_feed_ex(ATOM)
    assert e["link"] == "https://ex.de/x" and e["published"] == "2026-12-07T08:00:00Z" and e["updated"] == "2026-12-08T09:30:00Z"
    assert e["date_basis"] == "published"


def test_google_news_source_publisher_is_captured():
    (e,) = parse_feed(GOOGLE)
    assert e["source"] == "Reuters" and e["source_url"] == "https://www.reuters.com"


def test_malformed_xml_with_bare_ampersand_is_recovered():
    bad = b"<rss><channel><item><title>Fish & Chips boom</title><link>https://ex.com/f</link></item></channel></rss>"
    assert parse_feed(bad)[0]["title"] == "Fish & Chips boom"


@pytest.mark.parametrize("payload,fragment", [
    (b"<html><body>Access denied</body></html>", "HTML page"),
    (b"", "empty"),
    (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel/></rss>', "entity"),
    (b"<rss><channel><item><title>x", "malformed"),
    (b"<?xml version='1.0'?><note><to>x</to></note>", "not an RSS"),
])
def test_unusable_feeds_raise_clear_errors(payload, fragment):
    with pytest.raises(FeedParseError) as e:
        parse_feed(payload)
    assert fragment.lower() in str(e.value).lower()


# ---------------------------------------------------------------- GDELT
def test_gdelt_response_is_normalised_and_marks_date_basis():
    rows = gdelt.parse_response(json.dumps({"articles": [
        {"url": "https://bbc.com/x", "title": "T", "seendate": "20261208T083000Z", "domain": "bbc.com",
         "language": "English", "sourcecountry": "United Kingdom", "socialimage": "https://i/x.jpg"}, "junk"]}))
    assert len(rows) == 1 and rows[0]["date_basis"] == "provider_seen" and rows[0]["source_country"] == "United Kingdom"


def test_gdelt_plaintext_rate_limit_is_classified_as_rate_limited():
    with pytest.raises(FetchError) as e:
        gdelt.parse_response("Please limit requests to one every 5 seconds or contact for larger queries.")
    assert e.value.kind == "rate_limited"


def test_gdelt_plaintext_query_error_is_not_a_rate_limit():
    with pytest.raises(gdelt.GdeltQueryError):
        gdelt.parse_response("The specified phrase is too short.")


def test_gdelt_empty_results_are_valid():
    assert gdelt.parse_response("{}") == [] and gdelt.parse_response("") == []


def test_gdelt_params_use_documented_names_and_limits():
    p = gdelt.build_params("(a OR b) sourcelang:spanish", max_records=9999)
    assert p["mode"] == "artlist" and p["format"] == "json" and p["sort"] == "datedesc"
    assert int(p["maxrecords"]) == 250          # clamped to GDELT's documented maximum
    assert "sourcelang:spanish" in p["query"]


# ---------------------------------------------------------------- NewsData
def test_newsdata_parse_and_country_list_kept_for_pipeline():
    rows = newsdata.parse_response(json.dumps({"status": "success", "results": [
        {"title": "A headline here", "link": "https://x.in/1", "description": "d", "pubDate": "2026-12-08 10:07:30",
         "source_name": "X", "source_url": "https://x.in", "language": "english", "country": ["india"]}]}), "Business")
    assert rows[0]["category"] == "Business" and rows[0]["source_country"] == ["india"] and rows[0]["published"] == "2026-12-08 10:07:30"


def test_newsdata_error_payload_raises():
    with pytest.raises(FetchError):
        newsdata.parse_response(json.dumps({"status": "error", "results": {"message": "API key invalid", "code": "Unauthorized"}}))


def test_newsdata_requires_key_and_always_sends_a_filter(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "NEWSDATA_API_KEY", "")
    with pytest.raises(FetchError):
        newsdata.fetch({"category": "business"})
    monkeypatch.setattr(settings, "NEWSDATA_API_KEY", "k")
    seen = {}

    class Client:
        def get(self, url, **kw):
            seen.update(kw["params"])

            class R:
                text, status = '{"status":"success","results":[]}', 200
            return R()
    newsdata.fetch(None, client=Client())      # no plan, no query: the old code sent only apikey+size (rejected by the API)
    assert "language" in seen or "q" in seen or "category" in seen
    assert seen["size"] == "10"                # free-tier maximum


# ---------------------------------------------------------------- registry integrity
def test_nhk_404_feed_was_removed_and_replaced():
    urls = {f["url"] for f in NS.FEEDS}
    assert not any("nhk.or.jp/nhkworld" in u for u in urls)
    assert any("nhk.or.jp/rss/news" in u for u in urls)


def test_feed_registry_is_sane():
    keys = [f["key"] for f in NS.FEEDS]
    assert len(keys) == len(set(keys))
    for f in NS.FEEDS:
        assert f["url"].startswith("https://") and f["category"] in NS.CATEGORIES and len(f["country"]) == 2 and len(f["language"]) == 2
    assert {f["language"] for f in NS.FEEDS} >= {"en", "es", "fr", "de", "ar", "hi", "ja", "pt"}      # multilingual coverage
    assert {f["country"] for f in NS.FEEDS} >= {"IN", "GB", "US", "JP", "ZA", "NG", "BR", "AU", "QA"}


def test_gdelt_plan_is_rotated_not_burst_and_unique():
    assert len({q["key"] for q in NS.GDELT_QUERIES}) == len(NS.GDELT_QUERIES) >= 6
    from app.config import settings
    assert settings.GDELT_MAX_QUERIES_PER_CYCLE <= 3 and settings.GDELT_MIN_INTERVAL_SECONDS >= 5


def test_google_news_edition_urls_use_documented_parameters():
    feeds = NS.google_edition_feeds()
    assert len(feeds) == len({f["key"] for f in feeds})
    q = parse_qs(urlsplit(feeds[0]["url"]).query)
    assert {"hl", "gl", "ceid"} <= set(q)
    topic = next(f for f in feeds if "/topic/BUSINESS" in f["url"])
    assert topic["category"] == "Business"
    s = google_news.topic_feed("Manchester United", ["Man Utd"])
    assert "news.google.com/rss/search" in s["url"] and "Man+Utd" in s["url"]


def test_publisher_registry_maps_domains_and_aliases():
    assert NS.publisher_info("https://www.bbc.com/news/x")["name"] == "BBC News"
    assert NS.publisher_info("news.sky.com")["name"] == "Sky News"
    assert NS.publisher_info("unknown-site.example") is None
