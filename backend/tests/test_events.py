"""Developing stories: grouping, timelines, attribution."""
from conftest import ingest, make_entry

from app.database import SessionLocal
from app.events import backfill_events, event_timeline
from app.models import Article, Event, EventArticle


def feed(name, country="GB"):
    return {"key": f"rss:{name}", "publisher": name, "category": "Football", "country": country, "language": "en"}


def events():
    db = SessionLocal()
    rows = db.query(Event).all()
    return rows, db


def test_reports_from_several_publishers_form_one_event(blank):
    ingest([make_entry("Man Utd v Coventry kicks off 95 minutes late after fan blockade", "https://bbc.co.uk/s/1", published="2026-12-08T10:00:00+00:00")], feed=feed("BBC Sport"))
    ingest([make_entry("Man United fans block team bus, delaying Coventry match", "https://aljazeera.com/s/2", published="2026-12-08T11:00:00+00:00")], feed=feed("Al Jazeera", "QA"))
    ingest([make_entry("Coventry match delayed after Man Utd supporters blocked bus", "https://theguardian.com/s/3", published="2026-12-08T12:00:00+00:00")], feed=feed("The Guardian"))
    evs, db = events()
    assert len(evs) == 1
    ev = evs[0]
    assert ev.article_count == 3 and ev.publisher_count == 3
    assert ev.first_reported_at.startswith("2026-12-08T10:00") and ev.latest_update_at.startswith("2026-12-08T12:00")
    assert db.query(Article).filter(Article.headline == ev.title).count() == 1          # title is a REAL member headline
    tl = event_timeline(db, ev.id)
    assert [t["publisher"] for t in tl] == ["BBC News", "Al Jazeera", "The Guardian"]      # chronological, attributed
    assert all(t["source_url"].startswith("https://") for t in tl)
    db.close()


def test_new_report_updates_the_existing_timeline_instead_of_creating_a_copy(blank):
    ingest([make_entry("Fire in Delhi market kills five", "https://thehindu.com/1", published="2026-12-08T08:00:00+00:00")], feed=feed("The Hindu", "IN"))
    ingest([make_entry("Five dead in Delhi market fire", "https://ndtv.com/1", published="2026-12-08T09:00:00+00:00")], feed=feed("NDTV", "IN"))
    ingest([make_entry("Delhi market fire death toll rises to seven", "https://hindustantimes.com/1", published="2026-12-08T13:00:00+00:00")], feed=feed("Hindustan Times", "IN"))
    evs, db = events()
    assert len(evs) == 1 and evs[0].article_count == 3
    assert evs[0].latest_update_at.startswith("2026-12-08T13:00")
    db.close()


def test_single_report_is_not_a_developing_story(blank):
    ingest([make_entry("Local library extends opening hours", "https://x.example/1")])
    assert events()[0] == []


def test_same_club_different_stories_are_not_merged(blank):
    ingest([make_entry("Man Utd sign striker for record fee", "https://bbc.co.uk/a", published="2026-12-08T10:00:00+00:00")], feed=feed("BBC Sport"))
    ingest([make_entry("Man Utd fans protest ticket price increase", "https://theguardian.com/b", published="2026-12-08T10:30:00+00:00")], feed=feed("The Guardian"))
    assert events()[0] == []


def test_unrelated_stories_stay_separate(blank):
    ingest([make_entry("Senate passes spending bill after long debate", "https://a.example/1")], feed=feed("A"))
    ingest([make_entry("Apple unveils new iPhone with faster chip", "https://b.example/1")], feed=feed("B"))
    assert events()[0] == []


def test_events_outside_the_time_window_do_not_merge(blank):
    ingest([make_entry("Fire in Delhi market kills five", "https://a.example/1", published="2026-11-01T08:00:00+00:00")], feed=feed("A"))
    ingest([make_entry("Five dead in Delhi market fire", "https://b.example/1", published="2026-12-08T08:00:00+00:00")], feed=feed("B"))
    assert events()[0] == []


def test_event_metadata_reporting_countries_languages_and_mentions(blank):
    ingest([make_entry("Ukraine and Russia agree prisoner exchange", "https://bbc.co.uk/1", published="2026-12-08T08:00:00+00:00")], feed=feed("BBC News", "GB"))
    ingest([make_entry("Russia and Ukraine complete prisoner exchange deal", "https://dw.com/1", published="2026-12-08T09:00:00+00:00")], feed=feed("Deutsche Welle", "DE"))
    evs, db = events()
    import json
    ev = evs[0]
    assert set(json.loads(ev.reporting_countries_json)) == {"GB", "DE"}
    assert {"RU", "UA"} <= set(json.loads(ev.mentioned_countries_json))         # mentioned, separate from reporting
    assert json.loads(ev.languages_json) == ["en"]
    db.close()


def test_labels_distinguish_report_analysis_opinion_speculation(blank):
    ingest([make_entry("Rates may rise next month, bank hints", "https://a.example/1")], feed=feed("A"))
    ingest([make_entry("Why the rate decision matters", "https://b.example/analysis/rates")], feed=feed("B"))
    ingest([make_entry("Our view on the rate decision", "https://c.example/opinion/rates")], feed=feed("C"))
    ingest([make_entry("Bank raises rates by a quarter point", "https://d.example/news/rates")], feed=feed("D"))
    db = SessionLocal()
    types = {a.source_name: a.article_type for a in db.query(Article).all()}
    db.close()
    assert types == {"A": "speculative", "B": "analysis", "C": "opinion", "D": "report"}


def test_backfill_groups_existing_archive_and_is_idempotent(blank):
    db = SessionLocal()
    for i, (h, pub, src) in enumerate([("Fire in Delhi market kills five", "2026-12-08T08:00:00+00:00", "a.example"),
                                       ("Five dead in Delhi market fire", "2026-12-08T09:00:00+00:00", "b.example")]):
        db.add(Article(category="World Politics", headline=h, subheading="", content="x", source_name=src, source_url=f"https://{src}/1",
                       published_at=pub, publisher_domain=src, canonical_url=f"{src}/1"))
    db.commit()
    from app.text_utils import now_iso
    r1 = backfill_events(db, days=365)
    r2 = backfill_events(db, days=365)
    assert r1["events_total"] == 1 and r2["events_total"] == 1 and r2["considered"] == 0
    db.close()


def test_provider_seen_times_are_flagged_in_the_timeline(blank):
    ingest([{"title": "Fire in Delhi market kills five", "link": "https://a.example/1", "summary": "", "published": "20261208T080000Z",
             "date_basis": "provider_seen", "source": "a.example", "source_url": "a.example"}], provider="gdelt", feed={"key": "g", "publisher": "GDELT"})
    ingest([make_entry("Five dead in Delhi market fire", "https://b.example/1", published="2026-12-08T09:00:00+00:00")], feed=feed("B"))
    evs, db = events()
    tl = event_timeline(db, evs[0].id)
    assert any(t["time_basis"] == "provider_seen" and t["time_note"] for t in tl)
    db.close()
