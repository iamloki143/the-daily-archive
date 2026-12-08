"""Upgrade an OLD-schema database in place without losing data (uses a throwaway sqlite file)."""
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path


def test_old_schema_upgrades_and_keeps_rows(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE articles (id INTEGER PRIMARY KEY, category VARCHAR(80), headline VARCHAR(300), subheading VARCHAR(500), content TEXT,
      image_url VARCHAR(1000), image_credit VARCHAR(300) DEFAULT '', source_name VARCHAR(200), source_url VARCHAR(1000), published_at VARCHAR(80),
      event_date VARCHAR(80), ai_explanation TEXT, detailed_summary TEXT DEFAULT '', detailed_summary_basis VARCHAR(40) DEFAULT '', is_video BOOLEAN, is_demo BOOLEAN DEFAULT 0);
    CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, article_id INTEGER UNIQUE);
    CREATE TABLE chat_conversations (id INTEGER PRIMARY KEY, section VARCHAR(80), article_id INTEGER, title VARCHAR(200), created_at VARCHAR(80), updated_at VARCHAR(80));
    CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, conversation_id INTEGER, role VARCHAR(20), content TEXT, sources_json TEXT, created_at VARCHAR(80));
    CREATE TABLE article_views (id INTEGER PRIMARY KEY, article_id INTEGER UNIQUE, viewed_at VARCHAR(80), view_count INTEGER);
    INSERT INTO articles VALUES (1,'Football','H','','body','http://i/1.jpg','','BBC','http://a/1','2026-01-01','','', 'old summary','RSS excerpt only',0,0);
    INSERT INTO bookmarks VALUES (1,1);
    INSERT INTO chat_conversations VALUES (1,'Football',1,'t','a','b');
    INSERT INTO chat_messages VALUES (1,1,'user','hello','[]','a');
    INSERT INTO article_views VALUES (1,1,'a',3);
    """)
    con.commit(); con.close()
    code = textwrap.dedent("""
        from app.migrations import run_migrations
        run_migrations(); run_migrations()   # idempotent
    """)
    env = {"DATABASE_URL": f"sqlite:///{db}", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    con = sqlite3.connect(db)
    assert con.execute("select count(*) from articles").fetchone()[0] == 1
    assert con.execute("select article_id from bookmarks").fetchall() == [(1,)]
    assert con.execute("select detailed_summary, image_status, explanation_version from articles").fetchone() == ("old summary", "unchecked", 0)
    assert con.execute("select content, meta_json from chat_messages").fetchone() == ("hello", "{}")
    assert con.execute("select view_count, section from article_views").fetchone() == (3, "")
    assert con.execute("select summary, client_id from chat_conversations").fetchone() == ("", "")
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"conversation_articles", "image_blocklist"} <= tables
