from app.global_news_service import _gdelt_entries, _gdelt_date


def test_gdelt_article_is_normalized_with_country_and_language():
    rows = _gdelt_entries({"articles": [{
        "title": "World leaders meet for climate summit",
        "url": "https://example.org/story",
        "seendate": "20261208T083000Z",
        "domain": "example.org",
        "language": "English",
        "sourcecountry": "India",
    }]}, "World Politics")
    assert len(rows) == 1
    assert rows[0]["title"] == "World leaders meet for climate summit"
    assert rows[0]["source_country"] == "India"
    assert rows[0]["language"] == "English"
    assert rows[0]["category"] == "World Politics"
    assert rows[0]["published"].startswith("2026-12-08T08:30:00")


def test_gdelt_ignores_entries_without_valid_article_urls():
    assert _gdelt_entries({"articles": [{"title": "No URL"}, {"title": "Bad", "url": "javascript:alert(1)"}]}, "World Politics") == []


def test_gdelt_date_is_utc_iso_format():
    assert _gdelt_date("20261208T101500Z") == "2026-12-08T10:15:00+00:00"


def test_global_sources_endpoints_are_exposed(client):
    sources = client.get("/api/sources")
    assert sources.status_code == 200
    payload = sources.json()
    assert "publisher_feeds" in payload
    assert "gdelt" in payload["global_providers"]
    assert payload["global_providers"]["gdelt"]["enabled"] is True

    status = client.get("/api/sources/status")
    assert status.status_code == 200
    assert "providers" in status.json()
