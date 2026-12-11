"""Search: relevance ranking, stemming, alias wording, filters, pagination, diagnostics."""
from test_recommendation_engine import story, when
from conftest import ingest, make_entry


def s(c, q, **p):
    r = c.get("/api/search", params={"q": q, **p})
    assert r.status_code == 200, r.text
    return r


def heads(r):
    return [i["headline"] for i in r.json()]


def test_headline_match_outranks_a_passing_mention(blank):
    story("Council debates the annual budget", summary="A councillor also mentioned a tiger sighting once.", hours_ago=1)
    story("Tiger escapes enclosure at city zoo", hours_ago=30)
    got = heads(s(blank, "tiger"))
    assert got[0] == "Tiger escapes enclosure at city zoo"


def test_plural_and_singular_find_each_other(blank):
    story("Fossils of an ancient whale found in desert")
    assert heads(s(blank, "fossil")) == ["Fossils of an ancient whale found in desert"]


def test_different_wording_same_subject_via_aliases(blank):
    story("Tiger T37 recaptured near Arignar Anna Zoological Park after escape")
    story("Local bakery wins national award")
    for q in ["Vandalur Zoo tiger", "Chennai tiger escape", "Tiger T37", "Arignar Anna Zoological Park"]:
        got = heads(s(blank, q))
        assert got and got[0].startswith("Tiger T37 recaptured"), (q, got)
        assert "Local bakery wins national award" not in got


def test_strict_then_relaxed_and_mode_is_reported(blank):
    story("Hydrothermal vents shelter unknown deep-sea microbes")
    r = s(blank, "hydrothermal microbes")
    assert r.headers["x-search-mode"] in {"all_terms", "all_terms+any_term"}
    r = s(blank, "hydrothermal volcano")        # 'volcano' appears nowhere: relaxed mode still finds the vent story
    assert heads(r) == ["Hydrothermal vents shelter unknown deep-sea microbes"]
    assert r.headers["x-search-mode"] == "any_term"


def test_no_match_returns_empty_list_not_error(blank):
    story("Local bakery wins national award")
    r = s(blank, "zzzqqq")
    assert r.status_code == 200 and r.json() == [] and r.headers["x-total-count"] == "0"


def test_special_characters_cannot_break_the_query(blank):
    story("Rock band announces tour")
    for q in ['"', "AND OR NOT", "rock* (", "a'b", "100% fake_name", "NEAR(", "col:umn"]:
        assert s(blank, q).status_code == 200


def test_filters_pagination_and_sort(blank):
    story("Solar farm opens in Rajasthan", hours_ago=2, domain="a.example")
    story("Solar subsidy debated in Parliament", hours_ago=60, domain="b.example")
    story("Solar eclipse draws crowds", hours_ago=5, domain="c.example")
    assert len(s(blank, "solar").json()) == 3
    page = s(blank, "solar", limit=2, offset=0)
    assert len(page.json()) == 2 and page.headers["x-total-count"] == "3" and page.headers["x-has-more"] == "true"
    assert len(s(blank, "solar", limit=2, offset=2).json()) == 1
    assert heads(s(blank, "solar", source="b.example")) == ["Solar subsidy debated in Parliament"]
    assert heads(s(blank, "solar", since=when(10))) == ["Solar farm opens in Rajasthan", "Solar eclipse draws crowds"] or \
        set(heads(s(blank, "solar", since=when(10)))) == {"Solar farm opens in Rajasthan", "Solar eclipse draws crowds"}
    dated = heads(s(blank, "solar", sort="date"))
    assert dated == ["Solar farm opens in Rajasthan", "Solar eclipse draws crowds", "Solar subsidy debated in Parliament"]


def test_bad_filters_are_422(blank):
    assert blank.get("/api/search", params={"q": "x", "since": "not-a-date"}).status_code == 422
    assert blank.get("/api/search", params={"q": "x", "country": "Narnia"}).status_code == 422


def test_index_follows_updates_and_deletes(blank):
    from app.database import SessionLocal
    from app.models import Article
    story("Glacier retreat accelerates in Alps")
    db = SessionLocal()
    a = db.query(Article).first()
    a.headline = "Volcano erupts in Iceland"
    db.commit()
    assert heads(s(blank, "volcano")) == ["Volcano erupts in Iceland"] and s(blank, "glacier").json() == []
    db.delete(a); db.commit(); db.close()
    assert s(blank, "volcano").json() == []


def test_diagnostics_distinguish_not_collected_filtered_and_ok(blank):
    story("Quantum chip breaks error record")
    d = blank.get("/api/search/diagnostics", params={"q": "quantum"}).json()
    assert d["verdict"] == "ok"
    d = blank.get("/api/search/diagnostics", params={"q": "quantum", "country": "JP"}).json()
    assert d["verdict"] == "filtered_out"
    d = blank.get("/api/search/diagnostics", params={"q": "mongoose"}).json()
    assert d["verdict"] == "not_collected" and d["articles_in_archive"] == 1


def test_diagnostics_detect_a_stale_index(blank):
    from app.database import engine
    from sqlalchemy import text
    story("Quantum chip breaks error record")
    with engine.begin() as c:                      # simulate an article the index never saw
        c.execute(text("INSERT INTO article_fts(article_fts, rowid, headline, subheading, content, source_name) "
                       "SELECT 'delete', id, headline, subheading, content, source_name FROM articles"))
    d = blank.get("/api/search/diagnostics", params={"q": "quantum"}).json()
    assert d["verdict"] == "not_indexed"
    # reindex endpoint heals it (admin token is unset in tests, so the route is open)
    assert blank.post("/api/search/reindex").status_code == 200
    assert blank.get("/api/search/diagnostics", params={"q": "quantum"}).json()["verdict"] == "ok"
