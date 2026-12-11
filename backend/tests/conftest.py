"""Test fixtures: temp SQLite DB, deterministic seeded newspaper, stubbed Ollama/network."""
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="daily-archive-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{TMP}/test.db"
os.environ["DISABLE_SCHEDULER"] = "1"
os.environ["EXTERNAL_NEWS_ENABLED"] = "0"
os.environ["WIKIPEDIA_ENABLED"] = "0"
os.environ["TOPIC_DISCOVERY_ENABLED"] = "0"   # tests must never reach the network
os.environ.pop("NEWSDATA_API_KEY", None)
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6390/0")
os.environ["REDIS_RETRY_SECONDS"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SEED = [
    # (category, headline, content, source, published)
    ("Football", "Man Utd v Coventry kicks off 95 minutes late after fan blockade", "Manchester United's match against Coventry City was delayed after fans blocked the team bus at Old Trafford. Kick-off came 95 minutes late.", "BBC Sport", "2026-12-05T20:00:00+00:00"),
    ("Football", "Pochettino credits players after 'tough' day", "Manchester United head coach Mauricio Pochettino praised his players after their 3-1 win over Coventry, his first win in the job.", "BBC Sport", "2026-12-05T21:00:00+00:00"),
    ("World Politics", "Man United fans block team bus, delaying Coventry match", "Fans of Manchester United blocked the team's bus, delaying the match against Coventry City.", "Al Jazeera", "2026-12-05T20:30:00+00:00"),
    ("Football", "Scotland's World Cup dream ends despite win in Sweden", "Scotland lost the Women's World Cup play-off 2-1 on aggregate to miss out on a first major tournament since 2019.", "BBC Sport", "2026-12-04T20:00:00+00:00"),
    ("Football", "Local side Inverurie Loco win 13-goal thriller", "A thirteen goal game in the Highland League saw a stunning comeback.", "BBC Sport", "2026-12-05T18:00:00+00:00"),
    ("Football", "Man City sign midfielder in 125 million pound deal", "Manchester City completed a record signing in the Premier League transfer market.", "BBC Sport", "2026-12-03T10:00:00+00:00"),
    ("Football", "Real Madrid win Champions League tie", "Real Madrid beat their rivals in a Champions League night game.", "BBC Sport", "2026-12-02T10:00:00+00:00"),
    ("Technology", "OpenAI and Anthropic say their discovery prompted encryption warning", "OpenAI and Anthropic researchers found that artificial intelligence models can break some encryption.", "BBC News", "2026-12-05T10:00:00+00:00"),
    ("Technology", "Clubs adopt artificial intelligence to scout players", "Football clubs are using artificial intelligence software to analyse player data and scouting.", "The Hindu", "2026-12-04T10:00:00+00:00"),
    ("Technology", "Nvidia chief faces Senate hearing on artificial intelligence chips", "Nvidia's chief executive answered questions on artificial intelligence chip exports.", "BBC News", "2026-12-03T10:00:00+00:00"),
    ("World Politics", "Senate passes spending bill after long debate", "The Senate passed a spending bill 62-38 after a long debate in Washington.", "The Guardian", "2026-12-05T09:00:00+00:00"),
    ("Indian Politics", "Parliament session ends with key bills passed", "The Lok Sabha passed several bills before adjourning.", "The Hindu", "2026-12-05T08:00:00+00:00"),
    ("Stock Market", "Sensex ends higher on banking rally", "The Sensex closed higher as banking shares rallied.", "Moneycontrol", "2026-12-05T07:00:00+00:00"),
    ("Entertainment", "Marvel announces new film slate", "Marvel Studios revealed its upcoming films.", "Variety", "2026-12-01T07:00:00+00:00"),
]
IMAGES = {  # per-article images; first two stories share a generic default on purpose
    0: "https://img.example.com/muns/coventry-1200.jpg",
    1: "https://img.example.com/muns/pochettino-1200.jpg",
    2: "https://img.example.com/default/news-default.jpg",
    7: "https://img.example.com/ai/openai-1200.jpg",
    4: "https://ichef.bbci.co.uk/images/ic/240x135/p0m1ww2j.jpg",
    5: "https://ichef.bbci.co.uk/images/ic/240x135/p0m1ww2j.jpg",
    6: "https://ichef.bbci.co.uk/images/ic/240x135/p0m1ww2j.jpg",
    8: "https://ichef.bbci.co.uk/images/ic/240x135/p0m1ww2j.jpg",
}


@pytest.fixture(scope="session")
def app_module():
    from app import main
    return main


@pytest.fixture()
def client(app_module):
    from app import cache_service, retrieval
    from app.database import SessionLocal, engine
    from app.models import Article, Base
    from app import image_service
    cache_service.reset_for_tests()
    retrieval.reset_index()
    image_service._blocked.clear()
    with TestClient(app_module.app) as c:
        db = SessionLocal()
        for table in reversed(Base.metadata.sorted_tables):
            if table.name != "preferences":
                db.execute(table.delete())
        for i, (cat, head, body, src, pub) in enumerate(SEED):
            db.add(Article(category=cat, headline=head, subheading="", content=body, source_name=src,
                           source_url=f"https://publisher.example.com/{i}", published_at=pub, is_demo=False,
                           image_url=IMAGES.get(i, ""), updated_at=pub))
        db.commit()
        db.close()
        image_service._blocked.clear()
        cache_service.bump_generation()
        retrieval.reset_index()
        yield c


@pytest.fixture()
def db():
    from app.database import SessionLocal
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def fake_ollama(monkeypatch):
    """Replace the model call; returns a list of prompts and lets tests set replies."""
    calls = {"prompts": [], "replies": []}

    def fake(prompt, max_output_tokens=0, temperature=0.2, timeout=None):
        calls["prompts"].append(prompt)
        reply = calls["replies"].pop(0) if calls["replies"] else None
        if callable(reply):
            reply = reply(prompt)
        if isinstance(reply, Exception):
            raise reply
        return reply or "**From the sources:** The first retrieved report covers this story in detail and is the main evidence for it [1]."
    from app import chat_service, explanation_service
    monkeypatch.setattr(chat_service, "generate_ollama_text", fake)
    monkeypatch.setattr(explanation_service, "generate_ollama_text", fake)
    return calls


def _wipe(keep_prefs=True):
    from app.database import SessionLocal
    from app.models import Base, Preference
    db = SessionLocal()
    for table in reversed(Base.metadata.sorted_tables):
        if table.name != "preferences":
            db.execute(table.delete())
    for pref in db.query(Preference).all():
        pref.followed = True                    # tests must not leak section preferences into each other
    db.commit()
    db.close()


@pytest.fixture()
def blank(client):
    """The API client with an EMPTY archive (no seed stories); cleans up after itself so later tests
    that share the database see no leftovers (articles, followed topics, matches, events)."""
    _wipe()
    from app import cache_service, retrieval
    cache_service.bump_generation()
    retrieval.reset_index()
    yield client
    _wipe()
    cache_service.bump_generation()
    retrieval.reset_index()


def make_entry(title, link=None, summary="", published=None, **extra):
    from datetime import datetime, timedelta, timezone
    published = published or (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    n = abs(hash(title)) % 10**8
    return {"title": title, "link": link or f"https://news.example.org/a/{n}", "summary": summary,
            "published": published, **extra}


def ingest(entries, provider="rss", feed=None, index=True):
    """Run the real pipeline (ingest + topic matching + events) against the test database."""
    from app.ingestion import ingest_and_index
    return ingest_and_index(entries, provider=provider, feed=feed or {"key": "rss:test", "publisher": "Test Wire",
                                                                       "category": "World Politics", "country": "GB", "language": "en"})
