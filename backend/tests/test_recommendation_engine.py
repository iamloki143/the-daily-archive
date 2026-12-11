"""Recommendation engine, tested end-to-end through the HTTP API and the real database."""
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from conftest import ingest, make_entry

from app.database import SessionLocal
from app.models import Article, TopicMatch


def when(hours_ago):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


_n = [0]


def story(title, summary="", hours_ago=3, domain=None):
    """Ingest one story from its own publisher domain (so nothing is de-duplicated away)."""
    _n[0] += 1
    d = domain or f"pub{_n[0]}.example"
    ingest([make_entry(title, f"https://{d}/s/{_n[0]}", summary=summary, published=when(hours_ago))],
           feed={"key": f"rss:{d}", "publisher": d, "category": "Technology", "country": "GB", "language": "en"})


def follow(c, name, type="Other", aliases=None):
    r = c.post("/api/topics", json={"name": name, "type": type, "aliases": aliases or []})
    assert r.status_code == 200, r.text
    return r.json()


def recs(c, **params):
    r = c.get("/api/recommendations", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def headlines(items):
    return [i["headline"] for i in items]


# --------------------------------------------------------------------------- the ten required behaviours
def test_1_following_a_topic_returns_matching_articles(blank):
    story("OpenAI unveils GPT-5 for enterprise customers")
    story("Council approves new cycle lanes")
    follow(blank, "OpenAI", "Company")
    assert headlines(recs(blank)) == ["OpenAI unveils GPT-5 for enterprise customers"]


def test_2_previously_indexed_articles_become_eligible_when_a_topic_is_followed(blank):
    for t in ["Anthropic raises new funding round", "Anthropic and Google sign cloud deal", "Football: late winner stuns league leaders"]:
        story(t, hours_ago=200)                                     # old articles, long since archived
    first = recs(blank)                                             # no follows yet: generic recent feed
    assert all(not i["personalized"] for i in first)
    created = follow(blank, "Anthropic", "Company")
    assert created["matching_articles"] == 2                        # back-filled immediately, no reindex, no restart
    assert sorted(headlines(recs(blank))) == ["Anthropic and Google sign cloud deal", "Anthropic raises new funding round"]


def test_3_aliases_are_recognised(blank):
    story("Man Utd stun rivals with late winner")
    story("Man United's owners face fresh fan protests")
    story("Red Devils prepare for cup tie at Old Trafford", "United's squad trained on Friday ahead of the football match.")
    story("Real Madrid beat Girona 3-0 in La Liga")
    created = follow(blank, "Manchester United", "Team")
    assert created["resolved_entity"] == "manchester united"
    got = recs(blank)
    assert len(got) == 3 and not any("Real Madrid" in h for h in headlines(got))
    terms = {d["matched_term"].lower() for i in got for d in i["recommendation_reason_details"]}
    assert {"man utd", "man united"} <= terms


def test_3b_user_supplied_aliases_work_for_topics_the_registry_has_never_heard_of(blank):
    story("NovaPhone 9 review: the battery finally lasts")
    story("Hands-on with the NP9 camera system")
    story("Weather: sunny spells across the south")
    follow(blank, "NovaPhone 9", "Technology", aliases=["NP9"])
    assert sorted(headlines(recs(blank))) == ["Hands-on with the NP9 camera system", "NovaPhone 9 review: the battery finally lasts"]


def test_3c_typing_an_alias_resolves_to_the_entity(blank):
    story("Manchester United sign a new goalkeeper")
    created = follow(blank, "Man Utd")
    assert created["resolved_entity"] == "manchester united" and created["matching_articles"] == 1


def test_4_unrelated_articles_are_not_recommended(blank):
    for t in ["Claude Monet exhibition opens in Paris", "Apple pie recipes for the autumn", "Open source community meets in Berlin",
              "San Antonio Spurs sign a new point guard", "Quantum of Solace turns 18", "Say ai in Portuguese: vamos ai"]:
        story(t)
    for name in ["Anthropic", "Apple", "OpenAI", "Tottenham", "Artificial Intelligence"]:
        follow(blank, name)
    assert recs(blank) == []


def test_5_unfollowing_removes_the_topics_influence_but_keeps_others(blank):
    story("OpenAI unveils GPT-5 for enterprise customers")
    story("Man Utd stun rivals with late winner")
    openai = follow(blank, "OpenAI")
    follow(blank, "Manchester United")
    assert len(recs(blank)) == 2
    r = blank.delete(f"/api/topics/{openai['id']}")
    assert r.status_code == 200 and r.json()["removed_matches"] == 1
    assert headlines(recs(blank)) == ["Man Utd stun rivals with late winner"]
    db = SessionLocal()
    assert db.query(TopicMatch).filter(TopicMatch.topic_id == openai["id"]).count() == 0
    db.close()


def test_6_multiple_topics_work_together_and_overlap_ranks_first(blank):
    story("OpenAI signs a deal with a major cloud provider", hours_ago=5)
    story("Anthropic launches a new Claude model", hours_ago=4)
    story("OpenAI opens a new office in Tokyo", hours_ago=4)
    story("Anthropic and OpenAI both testify before Congress on AI safety", hours_ago=6)
    follow(blank, "OpenAI")
    follow(blank, "Anthropic")
    got = recs(blank)
    assert len(got) == 4
    assert got[0]["headline"].startswith("Anthropic and OpenAI both testify")     # matches BOTH topics
    assert sorted(got[0]["matched_topics"]) == ["Anthropic", "OpenAI"]


def test_7_new_articles_appear_without_any_manual_step(blank):
    follow(blank, "Cybersecurity", "Technology")
    assert recs(blank) == []
    story("Ransomware gang hits hospital network in major cyberattack")       # arrives via normal ingestion
    assert headlines(recs(blank)) == ["Ransomware gang hits hospital network in major cyberattack"]


def test_8_stronger_matches_rank_above_weaker_ones(blank):
    # identical age so freshness cannot decide
    story("Football round-up", "The match was played at Old Trafford. " * 1 + ("Filler sentence about nothing. " * 20) + "Manchester United won.", hours_ago=2)       # body mention
    story("Weekend preview", "Preview: Manchester United host Leeds this weekend.", hours_ago=2)                                                              # lead mention
    story("Manchester United name new captain", hours_ago=2)                                                                                                    # headline
    story("Big night at Old Trafford: crowd record broken", "", hours_ago=2)                                                                                    # related term only
    follow(blank, "Manchester United", "Team")
    got = recs(blank)
    order = headlines(got)
    assert order[0] == "Manchester United name new captain"
    assert order.index("Weekend preview") < order.index("Football round-up")
    scores = [i["recommendation_breakdown"]["relevance"] for i in got]
    assert scores == sorted(scores, reverse=True)


def test_9_empty_feeds_are_handled(blank):
    assert recs(blank) == []
    feed = blank.get("/api/recommendations/feed").json()
    assert feed["items"] == [] and feed["mode"] == "recent" and feed["message"]
    follow(blank, "Quantum Computing")
    feed = blank.get("/api/recommendations/feed").json()
    assert feed["mode"] == "no_matches" and feed["items"] == [] and "followed topics" in feed["message"]
    assert feed["followed_topics"][0]["matching_articles"] == 0
    assert blank.get("/api/recommendations/diagnostics").status_code == 200


def test_10_recommendations_are_identical_after_an_application_restart(blank):
    story("OpenAI unveils GPT-5 for enterprise customers")
    story("Man Utd stun rivals with late winner")
    story("India's economy grows 7.4% in the second quarter")
    follow(blank, "OpenAI"); follow(blank, "Manchester United"); follow(blank, "Indian Economy")
    before = [(i["id"], i["recommendation_score"], tuple(i["recommendation_reasons"])) for i in recs(blank)]
    assert len(before) == 3
    from app.main import app
    from app.topic_matching import _build, _compile
    _build.cache_clear(); _compile.cache_clear()                    # process memory is gone after a restart
    with TestClient(app) as restarted:                              # real lifespan: migrations, init, scheduler start/stop
        after = [(i["id"], i["recommendation_score"], tuple(i["recommendation_reasons"])) for i in recs(restarted)]
    assert before == after


# --------------------------------------------------------------------------- correctness of explanations & ranking
def test_every_reason_is_backed_by_a_real_match(blank):
    story("OpenAI unveils GPT-5", hours_ago=2)
    story("Gaming: Rockstar confirms GTA VI date", "Take-Two said the title ships next year.", hours_ago=2)
    follow(blank, "OpenAI"); follow(blank, "Rockstar Games"); follow(blank, "Cybersecurity")
    from app.recommendation_service import profile_for
    from app.topic_matching import match_article
    db = SessionLocal()
    topics = {t.name: t for t in db.query(__import__("app.models", fromlist=["FollowedTopic"]).FollowedTopic).all()}
    for item in recs(blank):
        assert item["matched_topics"], "a personalised item must have a matched topic"
        for name in item["matched_topics"]:
            a = db.get(Article, item["id"])
            assert match_article(profile_for(topics[name]), a.headline, a.subheading, a.content), f"false reason for {name}"
        text = " ".join(item["recommendation_reasons"])
        assert "Cybersecurity" not in text                                           # never names a topic that did not match
    db.close()
    reason = next(i for i in recs(blank) if "Rockstar" in i["headline"])["recommendation_reason_details"][0]
    assert reason["code"] == "topic_exact" and reason["topic"] == "Rockstar Games"


def test_related_matches_are_labelled_related_not_followed(blank):
    story("GTA VI trailer breaks viewing records", hours_ago=2)
    follow(blank, "Rockstar Games")
    (item,) = recs(blank)
    assert item["recommendation_reasons"][0].startswith("Related to Rockstar Games")
    assert "Because you follow" not in item["recommendation_reasons"][0]


def test_broad_category_preference_never_outranks_a_topic_match(blank):
    story("Cabinet reshuffle announced in the capital", hours_ago=0.2)                       # fresh, in a followed section
    story("Anthropic quietly updates its safety policy", hours_ago=60)                       # old but a real topic match
    db = SessionLocal()
    from app.models import Preference
    for p in db.query(Preference).all():
        p.followed = p.category == "Technology"                                              # strict subset of sections
    db.commit(); db.close()
    follow(blank, "Anthropic", "Company")
    got = recs(blank)
    assert got[0]["headline"].startswith("Anthropic")
    assert any(r["code"] == "section" for i in got for r in i["recommendation_reason_details"])


def test_near_duplicate_headlines_are_penalised_and_flagged(blank):
    story("OpenAI unveils GPT-5 for enterprise customers", hours_ago=2)
    story("OpenAI unveils GPT-5 for enterprise customers today", hours_ago=2)
    story("OpenAI hires a new chief scientist", hours_ago=2)
    follow(blank, "OpenAI")
    got = recs(blank)
    pen = [i["recommendation_breakdown"]["duplicate_penalty"] for i in got]
    assert sum(1 for p in pen if p < 0) >= 1
    assert got[-1]["recommendation_breakdown"]["duplicate_reason"] in {"near-duplicate headline", "same developing story"}


def test_reading_history_influences_ranking_and_read_items_are_demoted(blank):
    story("Nvidia unveils a faster AI chip", hours_ago=5)
    story("Nvidia's chip demand lifts supplier profits", hours_ago=4)
    story("Garden show draws record crowds", hours_ago=1)
    ids = {a.headline: a.id for a in SessionLoader()}
    assert blank.get(f"/api/news/{ids['Nvidia unveils a faster AI chip']}").status_code == 200       # the reader opens one
    got = recs(blank)
    top = [i["headline"] for i in got]
    assert "Garden show draws record crowds" not in top                                                # nothing connects it to the reader
    assert top[0] == "Nvidia's chip demand lifts supplier profits"
    assert any(r["code"] == "history" for r in got[0]["recommendation_reason_details"])


def SessionLoader():
    db = SessionLocal()
    try:
        return db.query(Article).all()
    finally:
        db.close()


def test_self_healing_for_articles_inserted_outside_the_pipeline(blank):
    follow(blank, "OpenAI")
    db = SessionLocal()
    db.add(Article(category="Technology", headline="OpenAI announces new research lab", subheading="", content="x",
                   source_name="Sneaky", source_url="https://sneaky.example/1", published_at=when(1)))
    db.commit(); db.close()
    assert headlines(recs(blank)) == ["OpenAI announces new research lab"]


def test_changed_topic_profile_triggers_a_full_rematch(blank):
    story("Tottenham win the north London derby")
    t = follow(blank, "Tottenham", "Team")
    db = SessionLocal()
    from app.models import FollowedTopic
    row = db.get(FollowedTopic, t["id"]); row.profile_hash = "stale"; db.commit(); db.close()
    assert len(recs(blank)) == 1                                       # rebuilt from scratch, still correct


def test_diagnostics_explain_the_feed_and_hide_nothing_sensitive(blank):
    story("OpenAI unveils GPT-5")
    follow(blank, "OpenAI"); follow(blank, "Quantum Computing")
    d = blank.get("/api/recommendations/diagnostics").json()
    by = {t["name"]: t for t in d["followed_topics"]}
    assert by["OpenAI"]["matching_articles"] == 1 and by["OpenAI"]["resolved_entity"] == "openai"
    assert by["Quantum Computing"]["matching_articles"] == 0 and by["Quantum Computing"]["note"]
    assert d["mode"] == "personalized" and d["top"][0]["breakdown"]["relevance"] >= 1.0 and "scoring" in d


def test_unknown_multiword_topics_use_all_significant_words(blank):
    story("Quantum computers reach a new error-correction milestone")
    story("Quantum of Solace turns 18 with a special screening")
    follow(blank, "Quantum Computing")
    assert headlines(recs(blank)) == ["Quantum computers reach a new error-correction milestone"]


def test_the_example_topics_from_the_brief_all_work(blank):
    cases = {"Manchester United": "Man Utd stun rivals", "Real Madrid": "Real Madrid beat Girona 3-0", "Champions League": "Champions League draw made in Nyon",
             "OpenAI": "OpenAI unveils GPT-5", "Anthropic": "Anthropic releases Claude Opus update", "Google": "Google fixes Chrome zero-day",
             "Artificial Intelligence": "AI will reshape banking, report says", "Cybersecurity": "Ransomware hits city council",
             "Gaming": "Esports final draws record audience", "Rockstar Games": "Rockstar Games delays GTA VI again",
             "Global Politics": "Geopolitics: G20 leaders gather in Johannesburg", "Space Exploration": "Space exploration: new Mars mission approved",
             "Indian Economy": "India's economy expands 7.4% in July-September", "Marvel": "Marvel Studios sets Avengers release date",
             "DC Studios": "DC Studios casts new Batman for James Gunn film"}
    for h in cases.values():
        story(h)
    for name in cases:
        follow(blank, name)
    got = {i["headline"]: i["matched_topics"] for i in recs(blank, limit=100)}
    for name, h in cases.items():
        assert name in got.get(h, []), f"{name!r} did not match {h!r} (matched: {got.get(h)})"


def test_following_is_fast_on_a_large_archive(blank):
    db = SessionLocal()
    db.add_all([Article(category="World Politics", headline=f"Municipal budget debate number {i} continues", subheading="",
                        content="Councillors met on Tuesday. " * 20, source_name="x", source_url=f"https://x.example/{i}",
                        published_at=when(i % 300), canonical_url=f"x.example/{i}") for i in range(3000)])
    db.add(Article(category="Technology", headline="OpenAI ships a new model", subheading="", content="x", source_name="y",
                   source_url="https://y.example/1", published_at=when(1), canonical_url="y.example/1"))
    db.commit(); db.close()
    t0 = time.time()
    created = follow(blank, "OpenAI")
    assert created["matching_articles"] == 1 and time.time() - t0 < 5
    assert time.time() - t0 < 5


def test_reads_stay_healthy_while_a_sync_is_writing(blank):
    """A writer thread ingests continuously while the API serves For You / news / health: no 5xx, no lock errors."""
    import threading
    follow(blank, "OpenAI")
    stop, errors, written = threading.Event(), [], []

    def writer():
        i = 0
        while not stop.is_set() and i < 60:
            try:
                story(f"OpenAI announces product number {i} for developers", domain=f"w{i}.example")
                written.append(i)
            except Exception as exc:               # pragma: no cover - would fail the test below
                errors.append(repr(exc))
            i += 1
    t = threading.Thread(target=writer)
    t.start()
    bad = []
    while t.is_alive():
        for path in ("/api/recommendations", "/api/news", "/api/health/deep", "/api/recommendations/diagnostics", "/api/topics"):
            r = blank.get(path)
            if r.status_code >= 500:
                bad.append((path, r.status_code, r.text[:120]))
    t.join()
    stop.set()
    assert not errors and not bad, (errors, bad)
    assert len(headlines(recs(blank, limit=100))) == len(written) > 20
