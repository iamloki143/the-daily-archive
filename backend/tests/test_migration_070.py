"""0.7.0 migration on an EXISTING database: nothing is deleted, rows/bookmarks/topics/views survive,
new columns/tables appear, a second run is a no-op, and legacy rows are enriched without inventing data."""
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def _legacy_db(path):
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE articles (id INTEGER PRIMARY KEY, category VARCHAR(80), headline VARCHAR(300), subheading VARCHAR(500), content TEXT,
      image_url VARCHAR(1000) DEFAULT '', image_credit VARCHAR(300) DEFAULT '', source_name VARCHAR(200), source_url VARCHAR(1000),
      published_at VARCHAR(80), event_date VARCHAR(80) DEFAULT '', ai_explanation TEXT DEFAULT '', detailed_summary TEXT DEFAULT '',
      detailed_summary_basis VARCHAR(40) DEFAULT '', is_video BOOLEAN DEFAULT 0, is_demo BOOLEAN DEFAULT 0,
      source_country VARCHAR(100) DEFAULT '', language VARCHAR(50) DEFAULT '', updated_at VARCHAR(80) DEFAULT '');
    CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, article_id INTEGER UNIQUE);
    CREATE TABLE followed_topics (id INTEGER PRIMARY KEY, name VARCHAR(120) UNIQUE, topic_type VARCHAR(40), created_at VARCHAR(80));
    CREATE TABLE article_views (id INTEGER PRIMARY KEY, article_id INTEGER UNIQUE, viewed_at VARCHAR(80), view_count INTEGER, section VARCHAR(80) DEFAULT '');
    CREATE TABLE preferences (id INTEGER PRIMARY KEY, category VARCHAR(80) UNIQUE, followed BOOLEAN);
    INSERT INTO articles (id,category,headline,content,source_name,source_url,published_at,source_country,language) VALUES
     (1,'Football','Man Utd stun rivals with late winner','Manchester United won.','BBC Sport','https://www.bbc.co.uk/sport/1?utm_source=a','2026-12-01T10:00:00+00:00','',''),
     (2,'World Politics','Legacy GDELT story about a summit','x','example.in','https://example.in/s','2026-12-02T10:00:00+00:00','India','English'),
     (3,'Technology','OpenAI unveils GPT-5 for enterprise customers','x','Somebody','https://mystery.example.com/m','2026-12-03T10:00:00+00:00','',''),
     (4,'Technology','Demo story','x','Demo','','2026-12-03T10:00:00+00:00','','');
    UPDATE articles SET is_demo=1 WHERE id=4;
    INSERT INTO bookmarks VALUES (1,1),(2,3);
    INSERT INTO followed_topics VALUES (1,'OpenAI','Company','2026-12-01'),(2,'Manchester United','Team','2026-12-01');
    INSERT INTO article_views VALUES (1,3,'2026-12-04',2,'');
    INSERT INTO preferences VALUES (1,'Football',1),(2,'Technology',0);
    """)
    con.commit()
    con.close()


def _run(code, tmp_path, db):
    env = {"DATABASE_URL": f"sqlite:///{db}", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "DISABLE_SCHEDULER": "1"}
    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def test_existing_database_is_upgraded_in_place_without_data_loss(tmp_path):
    db = tmp_path / "newspaper.db"
    _legacy_db(db)
    before = sqlite3.connect(db).execute("select id, headline, source_url, published_at, source_country, language from articles order by id").fetchall()
    _run("from app.migrations import run_migrations\nrun_migrations(); run_migrations()", tmp_path, db)      # second run = no-op
    con = sqlite3.connect(db)
    after = con.execute("select id, headline, source_url, published_at, source_country, language from articles order by id").fetchall()
    assert after == before                                                               # nothing rewritten, nothing deleted
    assert con.execute("select article_id from bookmarks order by id").fetchall() == [(1,), (3,)]
    assert con.execute("select name, topic_type from followed_topics order by id").fetchall() == [("OpenAI", "Company"), ("Manchester United", "Team")]
    assert con.execute("select article_id, view_count from article_views").fetchall() == [(3, 2)]
    assert con.execute("select category, followed from preferences order by id").fetchall() == [("Football", 1), ("Technology", 0)]
    cols = {r[1] for r in con.execute("pragma table_info(articles)")}
    assert {"canonical_url", "headline_key", "publisher_domain", "provider", "country_code", "region", "language_code", "country_source",
            "language_source", "date_basis", "article_type", "first_ingested_at", "last_ingested_at", "latest_update_at", "source_quality"} <= cols
    assert {"aliases_json", "profile_hash", "matched_through_id"} <= {r[1] for r in con.execute("pragma table_info(followed_topics)")}
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"topic_matches", "events", "event_articles", "provider_state", "source_state", "sync_runs", "provider_cache", "sync_lease"} <= tables
    assert con.execute("pragma integrity_check").fetchone() == ("ok",)
    assert con.execute("select count(*) from articles where canonical_url=''").fetchone()[0] == 4      # new columns default to empty


def test_startup_enrichment_of_a_legacy_database_is_honest_and_idempotent(tmp_path):
    db = tmp_path / "newspaper.db"
    _legacy_db(db)
    out = _run("""
        from app.migrations import run_migrations; run_migrations()
        from app.database import SessionLocal
        from app.ingestion import backfill_legacy_metadata
        from app.recommendation_service import sync_topic_matches, recommendations
        from app.events import backfill_events
        db = SessionLocal()
        print("backfilled", backfill_legacy_metadata(db), backfill_legacy_metadata(db))
        print("topics", sync_topic_matches(db), sync_topic_matches(db))
        print("events", backfill_events(db, days=3650)["events_total"])
        print("recs", [r["article_id"] for r in recommendations(db, 10)])
    """, tmp_path, db)
    assert "backfilled 4 0" in out                                  # idempotent
    assert "topics {'backfilled': 2" in out
    con = sqlite3.connect(db)
    rows = {r[0]: r[1:] for r in con.execute("select id, country_code, country_source, language_code, language_source, provider, canonical_url from articles")}
    assert rows[1][:2] == ("GB", "publisher") and rows[1][3] == "publisher" or rows[1][2] == "en"
    assert rows[2][:2] == ("IN", "provider") and rows[2][2:4] == ("en", "provider")        # legacy provider-supplied values keep provenance
    assert rows[3][:4] == ("", "", "", "")                                                  # unknown publisher: nothing invented
    assert rows[1][-1] == "bbc.co.uk/sport/1"                                              # tracking parameter normalised away
    assert con.execute("select count(*) from topic_matches").fetchone()[0] == 2           # existing follows matched against existing archive
    assert con.execute("select count(*) from articles").fetchone()[0] == 4 and con.execute("select count(*) from bookmarks").fetchone()[0] == 2
    assert "recs [3, 1]" in out or "recs [1, 3]" in out
