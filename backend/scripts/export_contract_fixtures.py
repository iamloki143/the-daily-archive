"""Dump REAL API responses (from a throw-away database) as JSON fixtures for the frontend contract tests.

    python scripts/export_contract_fixtures.py ../frontend/src/test/contract

The frontend tests mock `fetch` with these exact payloads, and backend/tests/test_contract_fixtures.py fails if
the API's response shape drifts from them - so TypeScript types and the backend cannot silently diverge.
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))


def build(out_dir: Path) -> dict[str, object]:
    tmp = tempfile.mkdtemp()
    os.environ.update(DATABASE_URL=f"sqlite:///{tmp}/contract.db", DISABLE_SCHEDULER="1", TOPIC_DISCOVERY_ENABLED="0",
                      WIKIPEDIA_ENABLED="0", REDIS_URL="")
    os.environ.pop("NEWSDATA_API_KEY", None)
    from fastapi.testclient import TestClient
    from app.ingestion import ingest_and_index
    from app.main import app

    def at(h):
        return (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()

    feeds = [("BBC News", "GB", "en", "https://www.bbc.co.uk/news/world-1", "Fire in Delhi market kills five", 5, "Officials said five people died."),
             ("Al Jazeera", "QA", "en", "https://www.aljazeera.com/news/2", "Five dead in Delhi market fire", 4, "A blaze swept through a market."),
             ("The Hindu", "IN", "en", "https://www.thehindu.com/news/3", "Delhi market fire: death toll rises to seven", 2, "Two more victims were found.")]
    with TestClient(app) as c:
        for name, country, lang, link, title, h, summary in feeds:
            ingest_and_index([{"title": title, "link": link, "summary": summary, "published": at(h)}], provider="rss",
                             feed={"key": f"rss:{name}", "publisher": name, "category": "World Politics", "country": country, "language": lang})
        ingest_and_index([{"title": "Madrid aprueba nueva ley de vivienda tras el debate", "link": "https://elpais.com/x", "summary": "",
                           "published": at(3).replace("-", "").replace(":", "")[:15] + "Z", "date_basis": "provider_seen",
                           "source": "elpais.com", "source_url": "elpais.com", "language": "Spanish", "source_country": "Spain"}],
                          provider="gdelt", feed={"key": "gdelt:x", "publisher": "GDELT", "category": "World Politics"})
        topic = c.post("/api/topics", json={"name": "Delhi", "type": "Other", "aliases": ["New Delhi"]}).json()
        events = c.get("/api/events").json()
        eid = events["items"][0]["id"]
        c.post("/api/sync", params={"provider": "maintenance", "wait": "true"})
        data = {
            "topic_created": topic,
            "topics": c.get("/api/topics").json(),
            "global_news": c.get("/api/global/news", params={"limit": 5}).json(),
            "regions": c.get("/api/regions").json(),
            "languages": c.get("/api/languages").json(),
            "events": events,
            "event_detail": c.get(f"/api/events/{eid}").json(),
            "recommendation_feed": c.get("/api/recommendations/feed").json(),
            "recommendation_diagnostics": c.get("/api/recommendations/diagnostics").json(),
            "sources_status": c.get("/api/sources/status").json(),
            "sync_runs": c.get("/api/sync/runs").json(),
            "sync_status": c.get("/api/sync/status").json(),
            "article": c.get("/api/news", params={"limit": 1}).json()[0],
            "error_422": c.get("/api/global/news", params={"region": "Atlantis"}).json(),
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in data.items():
        (out_dir / f"{name}.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "frontend/src/test/contract")
    build(target)
    print(f"wrote fixtures to {target}")
