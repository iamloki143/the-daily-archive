"""Global desk API: filters, pagination, metadata endpoints, events, validation, backward compatibility."""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ingest, make_entry


def gd(title, country, lang, hours=2, domain=None):
    d = domain or f"{title.split()[0].lower()}-{abs(hash(title)) % 999}.example"
    return {"title": title, "link": f"https://{d}/a", "summary": "", "date_basis": "provider_seen", "source": d, "source_url": d,
            "language": lang, "source_country": country,
            "published": (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y%m%dT%H%M%SZ")}


@pytest.fixture()
def world_data(blank):
    ingest([gd("Tokyo stocks climb as yen weakens against the dollar", "Japan", "Japanese", hours=1),
            gd("Mumbai rains disrupt suburban rail services again", "India", "English", hours=2),
            gd("Nairobi traders protest new market fees", "Kenya", "English", hours=3),
            gd("Madrid aprueba nueva ley de vivienda tras el debate", "Spain", "Spanish", hours=4),
            gd("Berlin plant neue Radwege entlang der Hauptstrasse", "Germany", "German", hours=5),
            gd("Sydney heatwave breaks december temperature record", "Australia", "English", hours=6),
            gd("Lima inaugura nueva línea del metro de la ciudad", "Peru", "Spanish", hours=7)],
           provider="gdelt", feed={"key": "g", "publisher": "GDELT", "category": "World Politics"})
    return blank


def titles(r):
    body = r.json()
    items = body["items"] if isinstance(body, dict) else body
    return {i["headline"].split()[0] for i in items}


def test_global_news_envelope_and_metadata(world_data):
    r = world_data.get("/api/global/news").json()
    assert r["total"] == 7 and len(r["items"]) == 7 and r["has_more"] is False
    assert r["coverage"]["with_country"] == 7 and "note" in r["coverage"]
    item = next(i for i in r["items"] if i["headline"].startswith("Tokyo"))
    assert item["country_code"] == "JP" and item["region"] == "Asia" and item["language_code"] == "ja" and item["language"] == "Japanese"
    assert item["country_source"] == "provider" and item["date_basis"] == "provider_seen" and item["publisher_domain"]
    assert item["source_url"].startswith("https://") and item["source_name"]          # original link + publisher preserved


@pytest.mark.parametrize("region,expected", [("Asia", {"Tokyo", "Mumbai"}), ("Europe", {"Madrid", "Berlin"}), ("Africa", {"Nairobi"}),
                                              ("Oceania", {"Sydney"}), ("South America", {"Lima"}), ("India", {"Mumbai"}),
                                              ("asia", {"Tokyo", "Mumbai"})])
def test_region_filters(world_data, region, expected):
    assert titles(world_data.get("/api/global/news", params={"region": region})) == expected
    assert titles(world_data.get("/api/news", params={"region": region})) == expected      # same filter on the classic route


def test_worldwide_is_the_unfiltered_view(world_data):
    assert len(world_data.get("/api/global/news", params={"region": "Worldwide"}).json()["items"]) == 7


def test_language_and_country_filters(world_data):
    assert titles(world_data.get("/api/global/news", params={"language": "es"})) == {"Madrid", "Lima"}
    assert titles(world_data.get("/api/global/news", params={"language": "Spanish"})) == {"Madrid", "Lima"}      # names work too
    assert titles(world_data.get("/api/global/news", params={"country": "KE"})) == {"Nairobi"}
    assert titles(world_data.get("/api/global/news", params={"country": "Kenya", "language": "en"})) == {"Nairobi"}
    assert world_data.get("/api/global/news", params={"language": "ja", "region": "Europe"}).json()["items"] == []


@pytest.mark.parametrize("params", [{"region": "Atlantis"}, {"language": "klingon"}, {"country": "Narnia"}, {"category": "Gossip"},
                                    {"since": "yesterday-ish"}, {"provider": "carrier-pigeon"}, {"limit": 0}, {"limit": 5000}, {"offset": -1}])
def test_invalid_parameters_are_rejected_with_a_consistent_error(world_data, params):
    r = world_data.get("/api/global/news", params=params)
    assert r.status_code == 422 and r.json()["code"] == "invalid_request" and isinstance(r.json()["detail"], str)


def test_pagination_total_header_and_no_overlap(world_data):
    p1 = world_data.get("/api/global/news", params={"limit": 3, "offset": 0}).json()
    p2 = world_data.get("/api/global/news", params={"limit": 3, "offset": 3}).json()
    p3 = world_data.get("/api/global/news", params={"limit": 3, "offset": 6}).json()
    ids = [i["id"] for p in (p1, p2, p3) for i in p["items"]]
    assert len(ids) == len(set(ids)) == 7 and p1["has_more"] and p2["has_more"] and not p3["has_more"]
    r = world_data.get("/api/news", params={"limit": 2})
    assert isinstance(r.json(), list) and len(r.json()) == 2          # backward compatible: still a JSON array
    assert r.headers["X-Total-Count"] == "7" and r.headers["X-Has-More"] == "true"
    cors = world_data.get("/api/news", headers={"Origin": "http://localhost:5173"})
    assert "x-total-count" in cors.headers.get("access-control-expose-headers", "").lower()      # the browser UI can read it


def test_sorting_and_date_range(world_data):
    newest = world_data.get("/api/global/news", params={"sort": "latest"}).json()["items"]
    oldest = world_data.get("/api/global/news", params={"sort": "oldest"}).json()["items"]
    assert newest[0]["headline"].startswith("Tokyo") and oldest[0]["headline"].startswith("Lima")
    assert [i["id"] for i in newest] == [i["id"] for i in reversed(oldest)]
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert world_data.get("/api/global/news", params={"since": future}).json()["total"] == 0


def test_regions_languages_countries_endpoints(world_data):
    regions = {r["name"]: r["article_count"] for r in world_data.get("/api/regions").json()["regions"]}
    assert regions["Worldwide"] == 7 and regions["Asia"] == 2 and regions["India"] == 1 and regions["Europe"] == 2 and regions["Middle East"] == 0
    langs = {l["code"]: l["article_count"] for l in world_data.get("/api/languages").json()["languages"]}
    assert langs == {"en": 3, "es": 2, "ja": 1, "de": 1}
    countries = {c["code"]: c for c in world_data.get("/api/countries").json()["countries"]}
    assert countries["KE"]["region"] == "Africa" and len(countries) == 7


def test_unlabelled_articles_are_reported_not_hidden_or_guessed(blank):
    ingest([make_entry("Markets move", "https://random-blog.example.com/p/1")], feed={"key": "z", "publisher": "Random"})
    regions = blank.get("/api/regions").json()
    assert regions["unlabelled_articles"] == 1
    assert blank.get("/api/global/news", params={"region": "Europe"}).json()["total"] == 0          # not shoehorned into a region
    assert blank.get("/api/global/news").json()["total"] == 1


def test_search_filters_and_treats_wildcards_literally(world_data):
    assert len(world_data.get("/api/search", params={"q": "metro"}).json()) == 1
    assert world_data.get("/api/search", params={"q": "%"}).json() == []                  # '%' is not a wildcard
    assert world_data.get("/api/search", params={"q": "_"}).json() == []
    assert titles(world_data.get("/api/search", params={"q": "nueva", "region": "Europe"})) == {"Madrid"}
    assert world_data.get("/api/search", params={"q": ""}).status_code == 422


def test_events_endpoints_list_detail_and_timeline(blank):
    from datetime import datetime
    feeds = [("BBC News", "GB"), ("Al Jazeera", "QA"), ("The Hindu", "IN")]
    heads = ["Fire in Delhi market kills five", "Five dead in Delhi market fire", "Delhi market fire: death toll rises to seven"]
    for i, ((name, c), h) in enumerate(zip(feeds, heads)):
        ingest([make_entry(h, f"https://{name.split()[0].lower()}.example/a", published=f"2026-12-08T{8 + i:02d}:00:00+00:00")],
               feed={"key": name, "publisher": name, "category": "World Politics", "country": c, "language": "en"})
    listing = blank.get("/api/events").json()
    assert listing["total"] == 1
    ev = listing["items"][0]
    assert ev["article_count"] == 3 and ev["publisher_count"] == 3 and set(ev["reporting_countries"]) == {"GB", "QA", "IN"}
    assert blank.get("/api/events", params={"min_publishers": 4}).json()["total"] == 0
    assert blank.get("/api/events", params={"region": "Asia"}).json()["total"] == 1
    assert blank.get("/api/events", params={"region": "Africa"}).json()["total"] == 0
    detail = blank.get(f"/api/events/{ev['id']}").json()
    times = [t["published_at"] for t in detail["timeline"]]
    assert times == sorted(times) and len(detail["timeline"]) == 3
    assert {p["name"] for p in detail["publishers"]} >= {"The Hindu"} and "not fact-checking" in detail["label_note"]
    assert all(t["source_url"] and t["publisher"] and t["type_label"] for t in detail["timeline"])
    assert blank.get("/api/events/99999").status_code == 404 and blank.get("/api/events/99999").json()["code"] == "not_found"
    # the article knows its developing story
    art = blank.get("/api/news").json()[0]
    assert art["event_id"] == ev["id"]


def test_rebuild_events_requires_nothing_when_token_unset_and_is_idempotent(blank):
    assert blank.post("/api/events/rebuild").json()["considered"] == 0


def test_existing_routes_still_exist_and_keep_their_shape(client):
    for path in ["/api/health", "/api/health/deep", "/api/news", "/api/topics", "/api/recommendations", "/api/sync/status",
                 "/api/sources", "/api/sources/status", "/api/categories"]:
        assert client.get(path).status_code == 200, path
    st = client.get("/api/sync/status").json()
    assert {"running", "last_started_at", "last_finished_at", "added", "checked", "successful_feeds", "total_feeds", "errors", "message"} <= set(st)
    a = client.get("/api/news").json()[0]
    assert {"id", "category", "headline", "subheading", "content", "image_url", "source_name", "source_url", "published_at", "bookmarked"} <= set(a)
    assert client.get("/api/news", params={"category": "Football"}).status_code == 200
    assert client.get("/api/news", params={"topic": "Real Madrid"}).status_code == 200
    assert client.get("/api/search", params={"q": "senate"}).status_code == 200


def test_news_topic_route_uses_the_same_matching_engine(blank):
    ingest([make_entry("Man Utd stun rivals with late winner", "https://a.example/1"), make_entry("Council approves cycle lanes", "https://b.example/1"),
            make_entry("Claude Monet exhibition opens", "https://c.example/1")])
    assert [a["headline"] for a in blank.get("/api/news", params={"topic": "Manchester United"}).json()] == ["Man Utd stun rivals with late winner"]
    assert blank.get("/api/news", params={"topic": "Anthropic"}).json() == []                  # unfollowed topic, same engine, no false hit
    blank.post("/api/topics", json={"name": "Manchester United", "type": "Team"})
    assert len(blank.get("/api/news", params={"topic": "manchester united"}).json()) == 1
    assert len(blank.get("/api/news", params={"followed_only": "true"}).json()) >= 1


def test_topic_validation_and_duplicates(blank):
    assert blank.post("/api/topics", json={"name": "   "}).status_code == 422
    assert blank.post("/api/topics", json={"name": "x" * 200}).status_code == 422
    assert blank.post("/api/topics", json={"name": "OpenAI"}).status_code == 200
    r = blank.post("/api/topics", json={"name": "openai"})
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    assert blank.delete("/api/topics/99999").status_code == 404
    t = blank.get("/api/topics").json()[0]
    assert t["name"] == "OpenAI" and t["resolved_entity"] == "openai" and "matching_articles" in t and "aliases" in t


def test_unhandled_errors_use_the_same_error_shape(blank, monkeypatch):
    from app.routers import news as news_router
    monkeypatch.setattr(news_router, "_serialize", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/news")
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error. Check the server log.", "code": "internal_error"}
