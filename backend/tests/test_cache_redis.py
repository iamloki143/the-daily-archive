"""Redis behaviour against a REAL redis-server (started on port 6390 for the test)."""
import shutil
import subprocess
import time

import pytest

from app import cache_service

pytestmark = pytest.mark.skipif(not shutil.which("redis-server"), reason="redis-server binary not installed")
H = {"X-Client-Id": "testclient12345"}


@pytest.fixture()
def redis_proc():
    proc = subprocess.Popen(["redis-server", "--port", "6390", "--save", "", "--appendonly", "no"], stdout=subprocess.DEVNULL)
    time.sleep(0.6)
    yield proc
    proc.terminate(); proc.wait()


def test_cache_used_then_survives_outage_then_reconnects(client, fake_ollama, redis_proc):
    cache_service.reset_for_tests()
    assert cache_service.status()["enabled"] is True
    q = {"message": "Why is Manchester United struggling?", "article_id": 1}
    first = client.post("/api/chat", json=q, headers=H).json()
    calls = len(fake_ollama["prompts"])
    second = client.post("/api/chat", json=q, headers=H).json()      # separate conversation, same opening question
    assert len(fake_ollama["prompts"]) == calls                       # answered from Redis, no model call
    assert second["message"]["meta"].get("cache") == "redis"
    assert second["conversation_id"] != first["conversation_id"]      # but stored in its OWN conversation

    redis_proc.terminate(); redis_proc.wait()                          # TEST 7: stop Redis
    r = client.post("/api/chat", json={"message": "Why is Manchester United struggling?", "article_id": 2}, headers=H)
    assert r.status_code == 200                                        # still answers (SQLite + uncached retrieval)
    assert client.get("/api/news").status_code == 200
    assert client.get("/api/cache/status").json()["backend"] == "sqlite_fallback"
    assert client.post("/api/news/1/detail").status_code in (200, 422)


def test_followup_answers_are_not_cached_across_conversations(client, fake_ollama, redis_proc):
    cache_service.reset_for_tests()
    c1 = client.post("/api/chat", json={"message": "Why is Manchester United struggling?"}, headers=H).json()["conversation_id"]
    client.post("/api/chat", json={"message": "why is that?", "conversation_id": c1}, headers=H)
    n = len(fake_ollama["prompts"])
    c2 = client.post("/api/chat", json={"message": "Tell me about Real Madrid"}, headers=H).json()["conversation_id"]
    client.post("/api/chat", json={"message": "why is that?", "conversation_id": c2}, headers=H)
    assert len(fake_ollama["prompts"]) == n + 2                        # follow-ups never served from another chat's cache


def test_invalidation_on_article_change(client, fake_ollama, redis_proc):
    cache_service.reset_for_tests()
    q = {"message": "Why is Manchester United struggling?", "article_id": 1}
    client.post("/api/chat", json=q, headers=H)
    n = len(fake_ollama["prompts"])
    cache_service.invalidate_article(1)                                # an article was updated
    client.post("/api/chat", json=q, headers=H)
    assert len(fake_ollama["prompts"]) == n + 1                        # stale answer was not reused


def test_reconnect_after_restart(client, redis_proc):
    cache_service.reset_for_tests()
    assert cache_service.status()["enabled"]
    redis_proc.terminate(); redis_proc.wait()
    assert cache_service.get_json("x") is None and not cache_service.status()["enabled"]
    p = subprocess.Popen(["redis-server", "--port", "6390", "--save", ""], stdout=subprocess.DEVNULL); time.sleep(0.6)
    try:
        assert cache_service.status()["enabled"]                       # REDIS_RETRY_SECONDS=0 in tests
    finally:
        p.terminate(); p.wait()
