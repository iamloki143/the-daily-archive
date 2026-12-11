"""Ingestion pipeline: de-duplication, counters, dates, metadata provenance, legacy back-fill."""
from datetime import datetime, timedelta, timezone

from conftest import ingest, make_entry

from app.database import SessionLocal
from app.models import Article


def iso(hours_ago):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


def rows():
    db = SessionLocal()
    try:
        return db.query(Article).order_by(Article.id).all(), db
    finally:
        pass


def count():
    db = SessionLocal()
    n = db.query(Article).count()
    db.close()
    return n


def test_counters_have_exact_meaning_and_add_up(blank):
    e = [make_entry("Parliament passes the budget bill", "https://a.example/1"),
         make_entry("Parliament passes the budget bill", "https://a.example/1?utm_source=rss"),      # same URL, tracking param
         make_entry("Floods cut road links in the north", "https://a.example/2"),
         {"title": "x", "link": "nope"},                                                              # invalid
         make_entry("Parliament passes the budget bill!", "https://a.example/3")]                     # same publisher, same headline
    s = ingest(e)
    assert (s.received, s.invalid, s.duplicate_url, s.duplicate_headline, s.inserted) == (5, 1, 1, 1, 2)
    assert s.received == s.invalid + s.duplicate_url + s.duplicate_headline + s.inserted
    assert count() == s.inserted


def test_rerunning_a_sync_inserts_nothing(blank):
    entries = [make_entry(f"Story number {i} about the regional economy", f"https://a.example/{i}") for i in range(20)]
    assert ingest(entries).inserted == 20
    again = ingest(entries)
    assert again.inserted == 0 and again.duplicate_url == 20 and count() == 20


def test_same_story_from_different_publishers_is_kept_as_separate_reports(blank):
    ingest([make_entry("Central bank raises interest rates again", "https://bbc.co.uk/n/1")],
           feed={"key": "a", "publisher": "BBC News", "category": "Business", "country": "GB", "language": "en"})
    s = ingest([make_entry("Central bank raises interest rates again", "https://www.theguardian.com/b/1")],
               feed={"key": "b", "publisher": "The Guardian", "category": "Business", "country": "GB", "language": "en"})
    assert s.inserted == 1 and count() == 2        # different outlets: both reports are valuable (and grouped into an event)


def test_same_publisher_via_another_provider_is_a_duplicate(blank):
    ingest([make_entry("Wildfire forces thousands to evacuate", "https://www.bbc.co.uk/news/world-1")])
    # GDELT reports the same BBC story under bbc.com with another URL form
    s = ingest([{"title": "Wildfire forces thousands to evacuate", "link": "https://www.bbc.com/news/world-1-amp", "summary": "",
                 "published": iso(1), "date_basis": "provider_seen", "source": "bbc.com", "source_url": "bbc.com",
                 "language": "English", "source_country": "United Kingdom"}], provider="gdelt", feed={"key": "g", "publisher": "GDELT"})
    assert s.duplicate_headline == 1 and s.inserted == 0


def test_google_news_suffix_is_stripped_and_publisher_domain_used(blank):
    s = ingest([{"title": "Markets rally on rate hopes - Reuters", "link": "https://news.google.com/rss/articles/CBMi1?oc=5",
                 "summary": "", "published": iso(1), "source": "Reuters", "source_url": "https://www.reuters.com"}],
               provider="google_news", feed={"key": "g1", "publisher": "Google News · India", "language": "en", "category": "Business"})
    assert s.inserted == 1
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.headline == "Markets rally on rate hopes" and a.source_name == "Reuters" and a.publisher_domain == "reuters.com"
    assert a.via == "Google News" and a.provider == "google_news"
    assert a.country_code == "GB" and a.country_source == "publisher"      # Reuters registry entry; NOT the Google edition country


def test_original_publication_date_is_never_overwritten_by_updates(blank):
    ingest([make_entry("City council approves the new transit plan", "https://c.example/t", published=iso(30))])
    ingest([make_entry("City council approves the new transit plan", "https://c.example/t", published=iso(1), updated=iso(1))])
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    first = datetime.fromisoformat(a.published_at)
    assert datetime.now(timezone.utc) - first > timedelta(hours=29)     # still the ORIGINAL time
    assert a.latest_update_at and a.first_ingested_at and a.last_ingested_at >= a.first_ingested_at


def test_missing_date_is_flagged_not_silently_invented(blank):
    ingest([{"title": "A story with no date at all", "link": "https://d.example/1", "summary": ""}])
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.date_basis == "ingested"      # honest: this timestamp is when WE collected it


def test_future_dates_are_not_trusted(blank):
    ingest([make_entry("Time traveller headline appears today", "https://d.example/2", published=iso(-24 * 20))])
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.date_basis == "ingested" and datetime.fromisoformat(a.published_at) <= datetime.now(timezone.utc)


def test_gdelt_seendate_is_labelled_provider_seen(blank):
    ingest([{"title": "Summit ends without agreement", "link": "https://x.example/s", "summary": "", "published": "20261208T083000Z",
             "date_basis": "provider_seen", "source": "x.example", "source_url": "x.example", "language": "English", "source_country": "Kenya"}],
           provider="gdelt", feed={"key": "g", "publisher": "GDELT", "category": "World Politics"})
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.date_basis == "provider_seen" and a.country_code == "KE" and a.country_source == "provider" and a.region == "Africa"
    assert a.language_code == "en" and a.language_source == "provider" and a.language == "English"


def test_country_and_language_are_never_guessed(blank):
    # unknown .com publisher, no feed metadata, short English text: nothing to base a country/language on
    ingest([make_entry("Markets move", "https://random-blog.example.com/p/1")], feed={"key": "z", "publisher": "Random", "category": "Business"})
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.country_code == "" and a.language_code == "" and a.country_source == "" and a.language_source == ""


def test_language_detection_runs_only_with_enough_text(blank):
    long_es = ("El presidente anunció que el gobierno aprobará una nueva ley para reducir los precios de la energía en el país "
               "durante la próxima semana después de una larga reunión con los sindicatos")
    ingest([make_entry("Nueva ley de energía anunciada hoy", "https://p.example.com/1", summary=long_es)], feed={"key": "z", "publisher": "P"})
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.language_code == "es" and a.language_source == "detected"


def test_country_comes_from_feed_configuration_and_cctld(blank):
    ingest([make_entry("Rains lash the coast again", "https://x.example/1")],
           feed={"key": "k", "publisher": "The Hindu", "category": "World Politics", "country": "IN", "language": "en"})
    ingest([make_entry("Lokale Nachrichten aus der Stadt", "https://zeitung.example.de/1")], feed={"key": "z", "publisher": "Zeitung"})
    db = SessionLocal()
    a, b = db.query(Article).order_by(Article.id).all()
    db.close()
    assert (a.country_code, a.country_source, a.language_source) == ("IN", "feed", "feed")
    assert (b.country_code, b.country_source) == ("DE", "domain")


def test_provider_country_list_is_kept_only_when_unambiguous(blank):
    base = {"summary": "", "published": iso(1), "source": "S", "source_url": "https://s.example"}
    ingest([{**base, "title": "Single country story here", "link": "https://s.example/1", "source_country": ["india"]},
            {**base, "title": "Two country story here", "link": "https://s.example/2", "source_country": ["india", "china"]}],
           provider="newsdata", feed={"key": "n", "publisher": "NewsData.io"})
    db = SessionLocal()
    a, b = db.query(Article).order_by(Article.id).all()
    db.close()
    assert a.country_code == "IN" and b.country_code == ""


def test_reobserving_fills_empty_metadata_but_not_existing(blank):
    ingest([make_entry("Metro line opens to the public today", "https://m.example/1")], feed={"key": "k", "publisher": "M", "category": "World Politics"})
    ingest([make_entry("Metro line opens to the public today", "https://m.example/1", image="https://m.example/i.jpg")],
           feed={"key": "k", "publisher": "M", "category": "World Politics", "country": "IN", "language": "en"})
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.image_url == "https://m.example/i.jpg"


def test_legacy_rows_are_backfilled_without_inventing(blank):
    from app.ingestion import backfill_legacy_metadata
    db = SessionLocal()
    db.add_all([
        Article(category="Football", headline="Old BBC story about a cup tie", subheading="", content="x", source_name="BBC Sport",
                source_url="https://www.bbc.co.uk/sport/football/1?utm_source=a", published_at="2026-01-01T00:00:00+00:00", source_country="", language=""),
        Article(category="World Politics", headline="Legacy GDELT story", subheading="", content="x", source_name="example.in",
                source_url="https://example.in/s", published_at="2026-01-01T00:00:00+00:00", source_country="India", language="English"),
        Article(category="World Politics", headline="Mystery", subheading="", content="x", source_name="Somebody",
                source_url="https://mystery.example.com/m", published_at="2026-01-01T00:00:00+00:00", source_country="", language="")])
    db.commit()
    assert backfill_legacy_metadata(db) == 3 and backfill_legacy_metadata(db) == 0       # idempotent
    a, b, c = db.query(Article).order_by(Article.id).all()
    assert (a.country_code, a.country_source, a.language_code) == ("GB", "publisher", "en")
    assert (b.country_code, b.country_source, b.language_source) == ("IN", "provider", "provider")
    assert (c.country_code, c.language_code) == ("", "")        # nothing known -> nothing invented
    assert a.canonical_url == "bbc.co.uk/sport/football/1" and a.provider == "legacy"
    db.close()


def test_unwanted_provider_rows_never_crash_ingestion(blank):
    s = ingest([None.__class__.__name__ and {"title": None, "link": None}, {"title": "Fine headline for a story", "link": "https://ok.example/1"}])
    assert s.inserted == 1 and s.invalid == 1
