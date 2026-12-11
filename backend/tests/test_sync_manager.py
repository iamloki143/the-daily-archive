"""Background synchronisation: rotation, throttling recovery, failure isolation, health, quotas, lifecycle."""
import asyncio
import json
import threading
from datetime import timedelta

import pytest

from conftest import make_entry

from app import news_sources as NS
from app import sync_manager as SM
from app.config import settings
from app.database import SessionLocal
from app.http_client import FetchError
from app.models import Article, ProviderState, SourceState, SyncLease, SyncRun
from app.providers import gdelt, google_news, newsdata, rss
from app.providers.rss import FeedParseError
from app.text_utils import now_iso, now_utc, utc_iso


def feed(n, **kw):
    return {"category": "World Politics", "publisher": f"Pub {n}", "url": f"https://pub{n}.example/rss.xml", "country": "GB",
            "language": "en", "quality": 1.0, "key": f"rss:pub{n}", **kw}


def gq(n):
    return {"id": f"q{n}", "key": f"gdelt:q{n}", "category": "World Politics", "query": f"(election) sourcelang:l{n}", "label": f"Query {n}"}


@pytest.fixture()
def world(blank, monkeypatch):
    """Tiny, fully mocked provider world. Records every outbound call."""
    calls = {"rss": [], "gdelt": [], "gnews": [], "newsdata": []}
    monkeypatch.setattr(NS, "FEEDS", [feed(1), feed(2)])
    monkeypatch.setattr(NS, "GDELT_QUERIES", [gq(i) for i in range(5)])
    monkeypatch.setattr(NS, "google_edition_feeds", lambda: [{"key": f"gnews:{i}", "category": "Business", "url": f"https://news.google.com/rss?x={i}",
                                                           "publisher": f"GN {i}", "language": "en"} for i in range(3)])
    monkeypatch.setattr(settings, "GDELT_MAX_QUERIES_PER_CYCLE", 2)
    state = {"rss_fail": {}, "gdelt_error": None, "gdelt_entries": []}

    def fake_rss(f, **kw):
        calls["rss"].append(f["key"])
        err = state["rss_fail"].get(f["key"])
        if err:
            raise err
        return ([make_entry(f"Headline from {f['publisher']} about the regional vote", f"https://{f['key'][4:]}.example/a/1")], {"language": "en"}, {"status": 200})

    def fake_gdelt(query, **kw):
        calls["gdelt"].append(query)
        if state["gdelt_error"]:
            raise state["gdelt_error"]
        return list(state["gdelt_entries"]), {"status": 200, "attempts": 1}

    def fake_gnews(f, **kw):
        calls["gnews"].append(f["key"])
        return [], {}, {"status": 200}
    monkeypatch.setattr(rss, "fetch_feed", fake_rss)
    monkeypatch.setattr(gdelt, "fetch", fake_gdelt)
    monkeypatch.setattr(google_news, "fetch", fake_gnews)
    return type("W", (), {"calls": calls, "state": state})


def run(*names, force=False):
    return SM.run_providers(list(names), "manual", force=force)


def src(key):
    db = SessionLocal()
    try:
        return db.get(SourceState, key)
    finally:
        db.close()


# ------------------------------------------------------------------------------- GDELT
def test_gdelt_runs_only_a_few_queries_per_cycle_and_rotates_through_all(world):
    seen = []
    for _ in range(3):
        before = len(world.calls["gdelt"])
        run("gdelt")
        seen.extend(world.calls["gdelt"][before:])
        assert len(world.calls["gdelt"]) - before <= 2          # never the old "all six at once"
    assert len(seen) == 5 and len(set(seen)) == 5                # every query ran exactly once before any repeated


def test_gdelt_429_ends_the_cycle_and_does_not_stop_other_providers(world):
    world.state["gdelt_error"] = FetchError("HTTP 429", kind="rate_limited", status=429)
    out = run("rss", "gdelt")
    assert out["detail"]["outcomes"]["rss"] == "ok"                       # RSS unaffected
    assert out["detail"]["outcomes"]["gdelt"] == "failed"
    assert len(world.calls["gdelt"]) == 1                                  # stopped hammering after the first 429
    assert out["articles"]["inserted"] == 2 and out["status"] == "partial"
    st = src("gdelt:q0")
    assert st.status == "rate_limited" and st.http_status == 429 and st.consecutive_failures == 1 and st.next_retry_at


def test_failed_gdelt_query_is_not_retried_until_its_retry_time_then_recovers(world):
    world.state["gdelt_error"] = FetchError("HTTP 429", kind="rate_limited", status=429)
    run("gdelt")
    world.state["gdelt_error"] = None
    world.calls["gdelt"].clear()
    run("gdelt")
    assert "(election) sourcelang:l0" not in world.calls["gdelt"]          # still backing off: skipped, rotation moved on
    db = SessionLocal(); s = db.get(SourceState, "gdelt:q0"); s.next_retry_at = utc_iso(now_utc() - timedelta(minutes=1)); db.commit(); db.close()
    world.calls["gdelt"].clear()
    for _ in range(4):                                                       # fair rotation: untried queries go first, then the retry
        run("gdelt")
    assert "(election) sourcelang:l0" in world.calls["gdelt"]               # recovery on a later cycle
    st = src("gdelt:q0")
    assert st.status == "ok" and st.consecutive_failures == 0 and st.next_retry_at == ""


def test_retry_after_from_the_server_sets_the_schedule(world):
    world.state["gdelt_error"] = FetchError("HTTP 429", kind="rate_limited", status=429, retry_after=1800)
    run("gdelt")
    from app.text_utils import parse_datetime
    delta = (parse_datetime(src("gdelt:q0").next_retry_at) - now_utc()).total_seconds()
    assert 1700 < delta <= 1850


def test_identical_gdelt_query_is_served_from_cache_not_refetched(world, monkeypatch):
    monkeypatch.setattr(NS, "GDELT_QUERIES", [gq(0)])
    run("gdelt"); run("gdelt")
    assert len(world.calls["gdelt"]) == 1
    assert SM.get_sync_status()["last_run"]["detail"].get("gdelt_cached") == ["q0"]


def test_gdelt_query_error_is_recorded_not_fatal(world):
    world.state["gdelt_error"] = gdelt.GdeltQueryError("The specified phrase is too short.")
    out = run("gdelt")
    assert out["sources"]["failed"] >= 1 and src("gdelt:q0").status == "error"


# ------------------------------------------------------------------------------- RSS health
def test_unavailable_feed_is_never_counted_as_successful(world):
    world.state["rss_fail"]["rss:pub1"] = FetchError("HTTP 404", kind="http_error", status=404)
    out = run("rss")
    assert out["sources"] == {"total": 2, "ok": 1, "failed": 1, "skipped": 0}
    assert any("Pub 1" in e and "404" in e for e in out["errors"])
    assert src("rss:pub1").status == "error" and src("rss:pub1").http_status == 404 and src("rss:pub2").status == "ok"


def test_feed_returning_404_repeatedly_is_disabled_and_reprobed_daily(world):
    world.state["rss_fail"]["rss:pub1"] = FetchError("HTTP 404", kind="http_error", status=404)
    for _ in range(5):
        run("rss", force=True)
    st = src("rss:pub1")
    from app.text_utils import parse_datetime
    assert st.status == "disabled" and st.not_found_count == 5
    assert (parse_datetime(st.next_retry_at) - now_utc()) > timedelta(hours=23)
    n = len(world.calls["rss"])
    run("rss")                                                     # not forced: disabled feed is skipped
    assert world.calls["rss"][n:] == ["rss:pub2"]


def test_malformed_feed_is_isolated(world):
    world.state["rss_fail"]["rss:pub1"] = FeedParseError("received an HTML page instead of a feed")
    out = run("rss")
    assert out["sources"]["ok"] == 1 and out["articles"]["inserted"] == 1 and "HTML page" in out["errors"][0]


def test_unexpected_exception_in_one_source_does_not_kill_the_run(world):
    world.state["rss_fail"]["rss:pub1"] = RuntimeError("boom")
    out = run("rss")
    assert out["sources"]["ok"] == 1 and out["sources"]["failed"] == 1


def test_retry_schedule_grows_exponentially_and_is_capped():
    d = SM.retry_delay_minutes
    assert [d(n, 500, "http_error", None) for n in (1, 2, 3, 4)] == [5, 15, 45, 135]
    assert d(20, 500, "http_error", None) == 720 and d(1, 403, "http_error", None) >= 360 and d(1, 429, "rate_limited", 120) == 2.0


# ------------------------------------------------------------------------------- accounting
def test_run_counters_reconcile_with_the_database(world):
    first = run("rss")
    assert first["articles"]["inserted"] == 2
    assert first["live_articles_after"] - first["live_articles_before"] == first["articles"]["inserted"] and first["detail"]["reconciled"]
    second = run("rss", force=True)
    a = second["articles"]
    assert a["inserted"] == 0 and a["duplicate_url"] == 2 and a["received"] == 2
    assert second["live_articles_after"] == first["live_articles_after"]


def test_status_never_mixes_a_running_syncs_state_with_old_totals(world):
    run("rss")
    db = SessionLocal()
    db.add(SyncRun(trigger="manual", providers="rss", started_at=now_iso(), status="running")); db.commit(); db.close()
    s = SM.get_sync_status()
    assert s["running"] and s["current_run"]["providers"] == ["rss"] and s["counters_describe"] == "last_finished_run"
    assert s["added"] == 2 and s["last_run"]["status"] in {"ok", "partial"}      # the finished run's numbers, labelled as such


def test_sync_history_and_provider_state_are_persisted(world):
    run("rss", "gdelt")
    db = SessionLocal()
    assert db.query(SyncRun).count() == 1
    states = {p.provider: p for p in db.query(ProviderState).all()}
    db.close()
    assert states["rss"].status == "ok" and states["rss"].last_success_at and states["rss"].next_due_at and states["rss"].total_inserted == 2


# ------------------------------------------------------------------------------- NewsData
def test_newsdata_is_inert_without_a_key(world, monkeypatch):
    monkeypatch.setattr(settings, "NEWSDATA_API_KEY", "")
    called = []
    monkeypatch.setattr(newsdata, "fetch", lambda *a, **k: called.append(1))
    out = run("newsdata")
    assert called == [] and out["detail"]["outcomes"]["newsdata"] == "unconfigured"


def test_newsdata_respects_the_daily_quota(world, monkeypatch):
    monkeypatch.setattr(settings, "NEWSDATA_API_KEY", "k")
    monkeypatch.setattr(settings, "NEWSDATA_DAILY_REQUEST_LIMIT", 2)
    n = []
    monkeypatch.setattr(newsdata, "fetch", lambda plan=None, **k: (n.append(plan["id"]), ([], {"status": 200}))[1])
    run("newsdata", force=True); run("newsdata", force=True)
    assert len(n) == 2 and SM.get_sync_status()["last_run"]["detail"]["newsdata_daily_quota_reached"]
    ov = {p["provider"]: p for p in _overview()}["newsdata"]
    assert ov["daily_requests_used"] == 2 and ov["daily_request_limit"] == 2


def _overview():
    db = SessionLocal()
    try:
        return SM.provider_overview(db)
    finally:
        db.close()


# ------------------------------------------------------------------------------- concurrency & lifecycle
def test_two_syncs_cannot_run_at_once_across_processes(world):
    other = SM.Lease()
    assert other.acquire()
    try:
        assert run("rss") == {"status": "already_running"}
    finally:
        other.release()
    assert run("rss")["status"] in {"ok", "partial"}


def test_expired_lease_is_taken_over(world):
    db = SessionLocal()
    db.add(SyncLease(name="sync", holder="dead-process", expires_at=utc_iso(now_utc() - timedelta(minutes=5)))); db.commit(); db.close()
    assert run("rss")["status"] == "ok"


def test_interrupted_runs_are_marked_failed_after_a_restart(world):
    db = SessionLocal()
    db.add(SyncRun(trigger="schedule", providers="rss", started_at=now_iso(), status="running"))
    db.add(ProviderState(provider="rss", status="running")); db.commit(); db.close()
    SM.scheduler.recover_after_restart()
    db = SessionLocal()
    assert db.query(SyncRun).one().status == "failed" and db.get(ProviderState, "rss").status == "idle"
    db.close()


def test_scheduler_loop_runs_due_providers_once_and_stops_cleanly(world, monkeypatch):
    monkeypatch.setattr(settings, "DISABLE_SCHEDULER", False)
    monkeypatch.setattr(settings, "SYNC_STARTUP_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "SYNC_TICK_SECONDS", 1)
    monkeypatch.setattr(settings, "SYNC_BETWEEN_JOBS_SECONDS", 0.05)
    ran = []

    def fake_run(names, trigger="schedule", **kw):
        ran.append(names[0])
        db = SessionLocal(); st = SM._provider_state(db, names[0]); st.next_due_at = utc_iso(now_utc() + timedelta(hours=1)); db.commit(); db.close()
        return {"status": "ok"}
    monkeypatch.setattr(SM, "run_providers", fake_run)
    sched = SM.SyncScheduler()

    async def go():
        await sched.start()
        await asyncio.sleep(3)
        await sched.stop()
        return sched._task
    task = asyncio.run(go())
    assert task is None and sched.stop_event.is_set()
    assert len(ran) == len(set(ran))                       # each due provider ran once; none ran twice in a tight loop
    assert "rss" in ran and "gdelt" in ran and "maintenance" in ran
    assert "newsdata" not in ran                           # unconfigured providers are never scheduled


def test_scheduler_does_nothing_when_disabled(world, monkeypatch):
    monkeypatch.setattr(settings, "DISABLE_SCHEDULER", True)
    sched = SM.SyncScheduler()
    asyncio.run(sched.start())
    assert sched._task is None


# ------------------------------------------------------------------------------- API
def test_post_sync_returns_immediately_and_reports_already_running(blank, monkeypatch):
    gate, started = threading.Event(), threading.Event()

    def slow(names, trigger="schedule", **kw):
        started.set(); gate.wait(5); return {"status": "ok"}
    monkeypatch.setattr(SM, "run_providers", slow)
    first = blank.post("/api/sync").json()
    assert first["status"] == "started" and "message" in first                     # did not wait for the sync to finish
    assert started.wait(3)
    assert blank.post("/api/sync").json()["status"] == "already_running"
    gate.set()
    SM.scheduler._pending.result(timeout=5)


def test_post_sync_wait_returns_the_completed_run(world, blank):
    r = blank.post("/api/sync", params={"provider": "rss", "wait": "true"}).json()
    assert r["status"] == "completed" and r["added"] == 2 and r["successful_feeds"] == 2 and r["total_feeds"] == 2
    assert blank.get("/api/sync/status").json()["last_run"]["articles"]["inserted"] == 2
    runs = blank.get("/api/sync/runs").json()["runs"]
    assert runs and runs[0]["providers"] == ["rss"]


def test_sync_rejects_unknown_providers(blank):
    r = blank.post("/api/sync", params={"provider": "nope"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_admin_token_protects_maintenance_endpoints(blank, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_TOKEN", "s3cret")
    assert blank.post("/api/sync").status_code == 401
    assert blank.post("/api/recommendations/reindex").status_code == 401
    assert blank.post("/api/sync", params={"provider": "maintenance", "wait": "true"}, headers={"X-Admin-Token": "s3cret"}).status_code == 200
    assert blank.get("/api/news").status_code == 200                               # reading stays open


def test_no_api_key_or_secret_appears_in_any_status_response(world, blank, monkeypatch):
    monkeypatch.setattr(settings, "NEWSDATA_API_KEY", "SECRET-KEY-123")
    monkeypatch.setattr(settings, "ADMIN_TOKEN", "")
    run("rss")
    for path in ["/api/sources", "/api/sources/status", "/api/providers", "/api/sync/status", "/api/sync/runs", "/api/health/deep", "/api/health"]:
        body = blank.get(path)
        assert body.status_code == 200 and "SECRET-KEY-123" not in body.text, path
    assert blank.get("/api/sources").json()["global_providers"]["newsdata"]["configured"] is True


def test_deep_health_reports_database_and_providers(world, blank):
    run("rss")
    h = blank.get("/api/health/deep").json()
    assert h["database"]["ok"], h
    assert h["status"] == "ok", h
    assert h["providers"]["rss"] == "ok", h
    assert "scheduler" in h


def test_end_to_end_rss_fetch_parse_ingest_with_mocked_http(blank, monkeypatch):
    """Same path as production (http client -> parser -> pipeline) with only the network faked."""
    from app.http_client import FetchResult
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title><language>de</language>
    <item><title>Bundestag beschliesst neues Gesetz zur Energiepolitik</title><link>https://zeitung.example.de/a1?utm_source=x</link>
    <description>Die Regierung hat am Montag ein neues Gesetz beschlossen.</description><pubDate>Tue, 08 Dec 2026 10:15:00 GMT</pubDate></item></channel></rss>"""

    class FakeClient:
        def get(self, url, **kw):
            return FetchResult(status=200, content=xml, final_url=url, attempts=1)
    monkeypatch.setattr(rss, "default_http", FakeClient())
    monkeypatch.setattr(NS, "FEEDS", [feed(1, url="https://zeitung.example.de/feed", language="")])
    out = run("rss")
    assert out["articles"]["inserted"] == 1
    db = SessionLocal(); a = db.query(Article).one(); db.close()
    assert a.language_code == "de" and a.language_source == "feed" and a.published_at.startswith("2026-12-08T10:15")
    assert a.source_url == "https://zeitung.example.de/a1"                         # tracking parameter removed


def test_graceful_stop_lets_an_inflight_job_finalize_its_run(world, monkeypatch):
    """SIGTERM during a sync must not leave a run stuck as 'running' (startup recovery is only the safety net)."""
    entered = threading.Event()

    def slow_rss(ctx, db):
        entered.set()
        ctx.stop.wait(10)                    # a long job that notices the stop signal
    monkeypatch.setitem(SM.PROVIDERS["rss"], "run", slow_rss)
    sched = SM.SyncScheduler()

    async def go():
        sched.executor.submit(lambda: None).result()
        sched._current = sched.executor.submit(SM.run_providers, ["rss"], "schedule", stop=sched.stop_event)
        await asyncio.to_thread(entered.wait, 5)
        await sched.stop()
    asyncio.run(go())
    db = SessionLocal()
    run_row = db.query(SyncRun).one()
    db.close()
    assert run_row.status in {"ok", "partial", "failed"} and run_row.finished_at       # finalized, not 'running'
    lease = SM.Lease()
    assert lease.acquire()                                                           # the lease was released by the finished job
    lease.release()
