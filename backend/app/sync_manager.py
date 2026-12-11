"""Background synchronisation for every news provider.

Design
------
* ONE controlled asyncio task (started/stopped from the FastAPI lifespan) wakes every
  SYNC_TICK_SECONDS and runs at most one *due* provider job on a single-worker executor. No other
  threads are created, there is no `while True` outside that task, and shutdown interrupts waits.
* A DB lease (`sync_lease`) guarantees one job at a time even with several workers/containers.
* Each provider has an interval and persisted state (`provider_state`); each feed/query/edition has
  persisted health (`source_state`) with exponential retry schedules, so failures recover after a
  restart. A failing source never blocks other sources or other providers.
* GDELT: queries are rotated (least-recently-successful first), a few per cycle, strictly one at a
  time with spacing + backoff; results are cached; a 429 ends the cycle early and defers the rest.
* Every run is recorded in `sync_runs` with exact counters and a before/after COUNT(*) reconciliation.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from typing import Callable, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import news_sources as NS
from .config import settings
from .database import SessionLocal
from .http_client import FetchError
from .ingestion import IngestStats, after_ingest, backfill_legacy_metadata, ingest_entries
from .models import (Article, FollowedTopic, ProviderCache, ProviderState, SourceState, SyncLease, SyncRun)
from .providers import gdelt, google_news, newsdata, rss
from .providers.gdelt import GdeltQueryError
from .providers.rss import FeedParseError
from .text_utils import now_iso, now_utc, parse_datetime, utc_iso

logger = logging.getLogger("daily_archive.sync")

PROVIDER_ORDER = ["maintenance", "topics", "rss", "google_news", "gdelt", "newsdata"]
RSS_RUN_BUDGET_SECONDS = 600
MAX_ERRORS_RECORDED = 60


# ----------------------------------------------------------------------------- small helpers

def _later(iso: str, now=None) -> bool:
    dt = parse_datetime(iso)
    return bool(dt and dt > (now or now_utc()))


def _plus(minutes: float = 0, seconds: float = 0) -> str:
    return utc_iso(now_utc() + timedelta(minutes=minutes, seconds=seconds))


def _short(msg: object, n: int = 280) -> str:
    return str(msg).replace("\n", " ")[:n]


def retry_delay_minutes(failures: int, status: int | None, kind: str, retry_after: float | None) -> float:
    """Schedule for re-trying a failing source: 5, 15, 45, 135, 360 minutes, capped at 12 h."""
    if retry_after:
        return min(max(retry_after / 60.0, 1.0), 360.0)
    base = min(720.0, 5.0 * (3 ** max(0, failures - 1)))
    if status == 403:
        base = max(base, 360.0)
    if status in (404, 410):
        base = max(base, 120.0)
    if kind == "rate_limited":
        base = max(base, 15.0)
    return base


# ----------------------------------------------------------------------------- lease (cross-process)

class Lease:
    def __init__(self, name: str = "sync", ttl: int | None = None):
        self.name, self.ttl = name, ttl or settings.SYNC_LEASE_SECONDS
        self.holder = f"{uuid.uuid4().hex[:12]}"

    def acquire(self) -> bool:
        db = SessionLocal()
        try:
            now = now_iso()
            expires = _plus(seconds=self.ttl)
            try:
                db.add(SyncLease(name=self.name, holder=self.holder, expires_at=expires))
                db.commit()
                return True
            except IntegrityError:
                db.rollback()
            rows = (db.query(SyncLease).filter(SyncLease.name == self.name)
                    .filter((SyncLease.expires_at < now) | (SyncLease.holder == self.holder))
                    .update({"holder": self.holder, "expires_at": expires}, synchronize_session=False))
            db.commit()
            return rows == 1
        finally:
            db.close()

    def renew(self) -> None:
        db = SessionLocal()
        try:
            db.query(SyncLease).filter(SyncLease.name == self.name, SyncLease.holder == self.holder).update(
                {"expires_at": _plus(seconds=self.ttl)}, synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def release(self) -> None:
        db = SessionLocal()
        try:
            db.query(SyncLease).filter(SyncLease.name == self.name, SyncLease.holder == self.holder).update(
                {"expires_at": utc_iso(now_utc() - timedelta(seconds=1))}, synchronize_session=False)
            db.commit()
        finally:
            db.close()


# ----------------------------------------------------------------------------- run context

class RunContext:
    def __init__(self, stop: threading.Event, lease: Lease, force: bool):
        self.stop, self.lease, self.force = stop, lease, force
        self.stats = IngestStats()
        self.sources_total = self.sources_ok = self.sources_failed = self.sources_skipped = 0
        self.requests = 0
        self.errors: list[str] = []
        self.detail: dict = {}

    def error(self, msg: str) -> None:
        if len(self.errors) < MAX_ERRORS_RECORDED:
            self.errors.append(msg)


# ----------------------------------------------------------------------------- source processing

def _source_state(db: Session, key: str, provider: str, label: str, url: str) -> SourceState:
    st = db.get(SourceState, key)
    if st is None:
        st = SourceState(source_key=key, provider=provider, label=label[:300], url=url[:1000])
        db.add(st)
        db.flush()
    else:
        st.label, st.url = label[:300], url[:1000]
    return st


def _register_failure(st: SourceState, exc: Exception, provider_label: str) -> tuple[str, Optional[float]]:
    kind = getattr(exc, "kind", "error")
    status = getattr(exc, "status", None)
    retry_after = getattr(exc, "retry_after", None)
    st.consecutive_failures += 1
    st.total_failures += 1
    st.http_status = status or 0
    st.last_error = _short(exc)
    if status in (404, 410):
        st.not_found_count += 1
    else:
        st.not_found_count = 0
    if st.not_found_count >= 5:
        st.status = "disabled"
        st.next_retry_at = _plus(minutes=24 * 60)       # re-probed once a day in case the feed returns
    else:
        st.status = "rate_limited" if kind == "rate_limited" else "error"
        st.next_retry_at = _plus(minutes=retry_delay_minutes(st.consecutive_failures, status, kind, retry_after))
    return kind, retry_after


def process_source(ctx: RunContext, db: Session, *, provider: str, key: str, label: str, url: str,
                   fetch: Callable[[], tuple[list[dict], dict, dict]], feed_ctx: dict) -> str:
    """Fetch + ingest one source with full health bookkeeping. Returns ok|failed|skipped|rate_limited."""
    ctx.sources_total += 1
    st = _source_state(db, key, provider, label, url)
    if not ctx.force and st.next_retry_at and _later(st.next_retry_at):
        ctx.sources_skipped += 1
        db.commit()
        return "skipped"
    st.last_attempt_at, st.total_attempts = now_iso(), st.total_attempts + 1
    db.commit()
    ctx.lease.renew()
    ctx.requests += 1
    try:
        entries, meta, info = fetch()
        if meta.get("language"):
            feed_ctx = {**feed_ctx, "channel_language": meta["language"]}
        stats = ingest_entries(db, entries, provider=provider, feed=feed_ctx)
    except (FetchError, FeedParseError, GdeltQueryError) as exc:
        db.rollback()
        st = _source_state(db, key, provider, label, url)
        if isinstance(exc, FeedParseError):
            exc.kind, exc.status, exc.retry_after = "parse_error", None, None      # type: ignore[attr-defined]
        if isinstance(exc, GdeltQueryError):
            exc.kind, exc.status, exc.retry_after = "invalid_query", None, None    # type: ignore[attr-defined]
        kind, _ra = _register_failure(st, exc, label)
        db.commit()
        ctx.sources_failed += 1
        ctx.error(f"{label}: {_short(exc, 200)}")
        logger.warning("%s source failed: %s -> %s", provider, label, _short(exc, 160))
        return "rate_limited" if kind == "rate_limited" else "failed"
    except Exception as exc:       # never let one source take the run down
        db.rollback()
        st = _source_state(db, key, provider, label, url)
        _register_failure(st, exc, label)
        db.commit()
        ctx.sources_failed += 1
        ctx.error(f"{label}: unexpected {type(exc).__name__}: {_short(exc, 160)}")
        logger.exception("%s source crashed: %s", provider, label)
        return "failed"
    st.status, st.http_status = "ok", int(info.get("status") or 200)
    st.last_success_at, st.last_error = now_iso(), ""
    st.consecutive_failures = st.not_found_count = 0
    st.next_retry_at = ""
    st.last_items, st.last_inserted = stats.received, stats.inserted
    st.total_inserted += stats.inserted
    db.commit()
    ctx.sources_ok += 1
    ctx.stats.merge(stats)
    return "ok"


def _order_by_staleness(db: Session, items: list[dict], key_field: str = "key") -> list[dict]:
    """Never-tried first, then least-recently-successful; keeps registry order for ties."""
    states = {s.source_key: s for s in db.query(SourceState).filter(SourceState.source_key.in_([i[key_field] for i in items])).all()}

    def sort_key(pair):
        idx, item = pair
        s = states.get(item[key_field])
        return (0 if s is None or not s.last_attempt_at else 1, s.last_success_at if s else "", idx)
    return [i for _, i in sorted(enumerate(items), key=sort_key)]


# ----------------------------------------------------------------------------- provider jobs

def run_rss(ctx: RunContext, db: Session) -> None:
    import time
    started = time.monotonic()
    for feed in _order_by_staleness(db, NS.enabled_feeds()):
        if ctx.stop.is_set() or time.monotonic() - started > RSS_RUN_BUDGET_SECONDS:
            ctx.detail["rss_budget_exhausted"] = True
            break
        process_source(ctx, db, provider="rss", key=feed["key"], label=f"{feed['publisher']}", url=feed["url"],
                       fetch=lambda f=feed: rss.fetch_feed(f, stop=ctx.stop), feed_ctx=feed)


def run_google_news(ctx: RunContext, db: Session) -> None:
    feeds = _order_by_staleness(db, NS.google_edition_feeds())
    done = 0
    for feed in feeds:
        if ctx.stop.is_set() or done >= settings.GOOGLE_NEWS_MAX_FEEDS_PER_CYCLE:
            break
        st = db.get(SourceState, feed["key"])
        if not ctx.force and st and st.next_retry_at and _later(st.next_retry_at):
            continue
        res = process_source(ctx, db, provider="google_news", key=feed["key"], label=feed["publisher"], url=feed["url"],
                             fetch=lambda f=feed: google_news.fetch(f, stop=ctx.stop), feed_ctx=feed)
        done += 1
        if res == "rate_limited":
            ctx.detail["google_news_rate_limited"] = True
            break


def run_gdelt(ctx: RunContext, db: Session) -> None:
    """A few rotated queries per cycle, strictly sequential. A 429 (after in-call retries) ends the cycle."""
    queries = _order_by_staleness(db, NS.GDELT_QUERIES)
    attempted = 0
    for q in queries:
        if ctx.stop.is_set() or attempted >= settings.GDELT_MAX_QUERIES_PER_CYCLE:
            break
        st = db.get(SourceState, q["key"])
        if not ctx.force and st and st.next_retry_at and _later(st.next_retry_at):
            ctx.sources_total += 1
            ctx.sources_skipped += 1
            continue
        cache = db.get(ProviderCache, f"gdelt:{q['key']}")
        if cache and not ctx.force and _later(cache.expires_at):
            ctx.sources_total += 1
            ctx.sources_skipped += 1
            ctx.detail.setdefault("gdelt_cached", []).append(q["id"])
            continue
        feed_ctx = {"key": q["key"], "publisher": "GDELT", "category": q["category"]}

        def fetch(q=q):
            entries, info = gdelt.fetch(q["query"], stop=ctx.stop)
            return entries, {}, info
        res = process_source(ctx, db, provider="gdelt", key=q["key"], label=f"GDELT · {q['label']}",
                             url=f"{settings.GDELT_URL}?query={q['id']}", fetch=fetch, feed_ctx=feed_ctx)
        attempted += 1
        if res == "ok":
            row = db.get(ProviderCache, f"gdelt:{q['key']}") or ProviderCache(cache_key=f"gdelt:{q['key']}")
            row.fetched_at, row.expires_at = now_iso(), _plus(minutes=settings.GDELT_CACHE_MINUTES)
            row.item_count = ctx.stats.received
            db.merge(row)
            db.commit()
        elif res == "rate_limited":
            ctx.detail["gdelt_rate_limited"] = True
            break           # do not keep hammering a server that just told us to slow down


def run_newsdata(ctx: RunContext, db: Session) -> None:
    if not newsdata.configured():
        return
    state = _provider_state(db, "newsdata")
    today = now_utc().strftime("%Y-%m-%d")
    if state.usage_day != today:
        state.usage_day, state.usage_requests = today, 0
    done = 0
    for plan in _order_by_staleness(db, [{**p, "key": NS.source_key("newsdata", p["id"])} for p in newsdata.QUERY_PLAN]):
        if ctx.stop.is_set() or done >= 3:
            break
        if state.usage_requests >= settings.NEWSDATA_DAILY_REQUEST_LIMIT:
            ctx.detail["newsdata_daily_quota_reached"] = True
            break
        feed_ctx = {"key": plan["key"], "publisher": "NewsData.io", "category": plan["desk"]}
        res = process_source(ctx, db, provider="newsdata", key=plan["key"], label=f"NewsData.io · {plan['label']}",
                             url=settings.NEWSDATA_BASE_URL,
                             fetch=lambda p=plan: (lambda e, i: (e, {}, i))(*newsdata.fetch(p, stop=ctx.stop)), feed_ctx=feed_ctx)
        if res != "skipped":
            state.usage_requests += 1
            done += 1
            db.commit()
        if res == "rate_limited":
            break


def discover_topic_rows(ctx: RunContext, db: Session, topics: list[FollowedTopic]) -> None:
    from .recommendation_service import profile_for
    for topic in topics:
        if ctx.stop.is_set():
            break
        prof = profile_for(topic)
        aliases = [a.lstrip("=") for a in prof.exact if a.lower() != topic.name.lower() and not a.startswith("=")][:3]
        category = NS_TYPE_DESK.get((topic.topic_type or "other").lower(), "World Politics")
        feed = google_news.topic_feed(topic.name, aliases, category)
        feed["key"] = NS.source_key("gnews-topic", str(topic.id))
        res = process_source(ctx, db, provider="google_news", key=feed["key"], label=f"Google News · topic “{topic.name}”",
                             url=feed["url"], fetch=lambda f=feed: google_news.fetch(f, stop=ctx.stop), feed_ctx=feed)
        topic = db.get(FollowedTopic, topic.id)
        if topic is not None:
            topic.last_discovery_at = now_iso()
            topic.last_discovery_status = {"ok": "ok", "skipped": "waiting (retry scheduled)", "failed": "failed (will retry)",
                                           "rate_limited": "rate limited (will retry)"}.get(res, res)
            db.commit()


NS_TYPE_DESK = {"team": "Football", "competition": "Football", "company": "Technology", "technology": "Technology",
                "entertainment": "Entertainment"}


def run_topics(ctx: RunContext, db: Session) -> None:
    if not settings.TOPIC_DISCOVERY_ENABLED:
        return
    topics = db.query(FollowedTopic).order_by(FollowedTopic.last_discovery_at, FollowedTopic.id).limit(6).all()
    discover_topic_rows(ctx, db, topics)


def run_maintenance(ctx: RunContext, db: Session) -> None:
    from .events import backfill_events, prune_empty_events
    from .recommendation_service import sync_topic_matches
    ctx.detail["legacy_backfilled"] = backfill_legacy_metadata(db)
    ctx.detail["topic_sync"] = sync_topic_matches(db)
    ctx.detail["events"] = backfill_events(db, days=14)
    ctx.detail["events_pruned"] = prune_empty_events(db)
    ctx.detail["cache_purged"] = (db.query(ProviderCache).filter(ProviderCache.expires_at < now_iso())
                                  .delete(synchronize_session=False))
    keep = settings.SYNC_RUN_HISTORY
    old = db.query(SyncRun.id).order_by(SyncRun.id.desc()).offset(keep).all()
    if old:
        db.query(SyncRun).filter(SyncRun.id.in_([i for (i,) in old])).delete(synchronize_session=False)
    db.commit()


PROVIDERS: dict[str, dict] = {
    "maintenance": {"run": run_maintenance, "interval": lambda: 360, "enabled": lambda: True, "network": False},
    "topics": {"run": run_topics, "interval": lambda: settings.GOOGLE_NEWS_INTERVAL_MINUTES, "enabled": lambda: settings.TOPIC_DISCOVERY_ENABLED, "network": True},
    "rss": {"run": run_rss, "interval": lambda: settings.RSS_INTERVAL_MINUTES, "enabled": lambda: settings.RSS_ENABLED, "network": True},
    "google_news": {"run": run_google_news, "interval": lambda: settings.GOOGLE_NEWS_INTERVAL_MINUTES, "enabled": lambda: settings.GOOGLE_NEWS_ENABLED, "network": True},
    "gdelt": {"run": run_gdelt, "interval": lambda: settings.GDELT_INTERVAL_MINUTES, "enabled": lambda: settings.GDELT_ENABLED, "network": True},
    "newsdata": {"run": run_newsdata, "interval": lambda: settings.NEWSDATA_INTERVAL_MINUTES, "enabled": lambda: newsdata.configured(), "network": True},
}


def _provider_state(db: Session, name: str) -> ProviderState:
    """Get-or-create (WRITE path: only used by sync jobs and the scheduler)."""
    st = db.get(ProviderState, name)
    if st is None:
        st = ProviderState(provider=name)
        db.add(st)
        db.flush()
    return st


def _provider_state_ro(db: Session, name: str) -> ProviderState:
    """Read-only variant for API requests: a missing row is returned as a transient default object and is
    never added to the session, so GET endpoints cannot start a write transaction."""
    return db.get(ProviderState, name) or ProviderState(provider=name, status="idle", enabled=True, consecutive_failures=0,
                                                         last_requests=0, last_inserted=0, total_inserted=0, usage_requests=0,
                                                         usage_day="", last_started_at="", last_finished_at="", last_success_at="",
                                                         last_error="", next_due_at="")


# ----------------------------------------------------------------------------- run orchestration

_local_lock = threading.Lock()


def _live_count(db: Session) -> int:
    return db.query(func.count(Article.id)).filter(Article.is_demo.is_(False)).scalar() or 0


def run_providers(names: list[str], trigger: str = "schedule", *, force: bool = False,
                  stop: Optional[threading.Event] = None) -> dict:
    """Run the named provider jobs sequentially under the lease. Returns the run summary (dict)."""
    stop = stop or threading.Event()
    names = [n for n in PROVIDER_ORDER if n in names]
    if not _local_lock.acquire(blocking=False):
        return {"status": "already_running"}
    lease = Lease()
    try:
        if not lease.acquire():
            return {"status": "already_running"}
        db = SessionLocal()
        try:
            run = SyncRun(trigger=trigger, providers=",".join(names), started_at=now_iso(), status="running",
                          articles_before=_live_count(db))
            db.add(run)
            db.commit()
            run_id = run.id
            ctx = RunContext(stop, lease, force)
            outcomes: dict[str, str] = {}
            for name in names:
                if stop.is_set():
                    break
                outcomes[name] = _run_one(ctx, db, name)
            if ctx.stats.new_ids:
                try:
                    ctx.detail["indexing"] = after_ingest(db, ctx.stats.new_ids)
                    from .image_service import kick_background_enrichment
                    kick_background_enrichment()
                except Exception:
                    db.rollback()
                    logger.exception("post-ingest indexing failed")
            run = db.get(SyncRun, run_id)
            after = _live_count(db)
            s = ctx.stats
            run.finished_at, run.sources_total, run.sources_ok = now_iso(), ctx.sources_total, ctx.sources_ok
            run.sources_failed, run.sources_skipped = ctx.sources_failed, ctx.sources_skipped
            run.received, run.inserted, run.refreshed = s.received, s.inserted, s.refreshed
            run.duplicate_url, run.duplicate_headline, run.invalid = s.duplicate_url, s.duplicate_headline, s.invalid
            run.articles_after = after
            ctx.detail["outcomes"] = outcomes
            ctx.detail["reconciled"] = (after - run.articles_before == s.inserted)
            if not ctx.detail["reconciled"]:
                ctx.detail["reconcile_note"] = ("Net change in live articles differs from inserted rows: another writer "
                                                "(e.g. a second process) changed the archive during this run.")
            attempted = ctx.sources_ok + ctx.sources_failed
            run.status = ("ok" if ctx.sources_failed == 0 else "partial" if ctx.sources_ok else "failed") if attempted else "ok"
            run.errors_json, run.detail_json = json.dumps(ctx.errors), json.dumps(ctx.detail, default=str)
            db.commit()
            return run_summary(run)
        finally:
            db.close()
    finally:
        lease.release()
        _local_lock.release()


def _run_one(ctx: RunContext, db: Session, name: str) -> str:
    spec = PROVIDERS[name]
    state = _provider_state(db, name)
    if not spec["enabled"]():
        state.status = "unconfigured" if name == "newsdata" else "disabled"
        state.next_due_at = _plus(minutes=60)
        db.commit()
        return state.status
    before = IngestStats().merge(ctx.stats)
    ok0, fail0, req0 = ctx.sources_ok, ctx.sources_failed, ctx.requests
    state.status, state.last_started_at = "running", now_iso()
    db.commit()
    try:
        spec["run"](ctx, db)
        crashed = ""
    except Exception as exc:
        db.rollback()
        crashed = f"{type(exc).__name__}: {_short(exc, 200)}"
        logger.exception("provider %s crashed", name)
        ctx.error(f"{name}: {crashed}")
    state = _provider_state(db, name)
    ok, failed = ctx.sources_ok - ok0, ctx.sources_failed - fail0
    state.last_finished_at, state.last_requests = now_iso(), ctx.requests - req0
    state.last_inserted = ctx.stats.inserted - before.inserted
    state.total_inserted += state.last_inserted
    if crashed or (failed and not ok):
        state.status, state.consecutive_failures = "failed", state.consecutive_failures + 1
        state.last_error = crashed or "; ".join(ctx.errors[-3:])[:500]
    else:
        state.status = "partial" if failed else "ok"
        state.consecutive_failures = 0
        state.last_success_at = now_iso()
        state.last_error = "; ".join(ctx.errors[-2:])[:500] if failed else ""
    interval = spec["interval"]()
    backoff = min(360, interval * (2 ** min(state.consecutive_failures, 4))) if state.consecutive_failures else interval
    if ctx.detail.get("gdelt_rate_limited") and name == "gdelt":
        backoff = max(backoff, interval * 2)
    state.next_due_at = _plus(minutes=backoff)
    db.commit()
    return state.status


def run_summary(run: SyncRun) -> dict:
    return {
        "id": run.id, "status": run.status, "trigger": run.trigger, "providers": run.providers.split(",") if run.providers else [],
        "started_at": run.started_at, "finished_at": run.finished_at or None,
        "sources": {"total": run.sources_total, "ok": run.sources_ok, "failed": run.sources_failed, "skipped": run.sources_skipped},
        "articles": {"received": run.received, "inserted": run.inserted, "refreshed": run.refreshed,
                     "duplicate_url": run.duplicate_url, "duplicate_headline": run.duplicate_headline, "invalid": run.invalid},
        "live_articles_before": run.articles_before, "live_articles_after": run.articles_after,
        "errors": json.loads(run.errors_json or "[]"), "detail": json.loads(run.detail_json or "{}"),
    }


# ----------------------------------------------------------------------------- scheduler

class SyncScheduler:
    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self._executor: Optional[ThreadPoolExecutor] = None
        self._task: Optional[asyncio.Task] = None
        self._pending: Optional[Future] = None
        self._current: Optional[Future] = None
        self._lock = threading.Lock()

    @property
    def executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="daily-archive-sync")
        return self._executor

    # -- lifecycle -----------------------------------------------------------
    def recover_after_restart(self) -> None:
        """A crash/kill can leave 'running' rows and a held lease behind; make them honest."""
        db = SessionLocal()
        try:
            n = (db.query(SyncRun).filter(SyncRun.status == "running")
                 .update({"status": "failed", "finished_at": now_iso(),
                          "errors_json": json.dumps(["Interrupted by a restart or crash"])}, synchronize_session=False))
            db.query(ProviderState).filter(ProviderState.status == "running").update({"status": "idle"}, synchronize_session=False)
            for name in PROVIDER_ORDER:
                _provider_state(db, name)
            db.commit()
            if n:
                logger.warning("Marked %d interrupted sync run(s) as failed", n)
        finally:
            db.close()

    async def start(self) -> None:
        self.stop_event.clear()
        await asyncio.to_thread(self.recover_after_restart)
        if settings.DISABLE_SCHEDULER:
            logger.info("Sync scheduler disabled (DISABLE_SCHEDULER)")
            return
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="daily-archive-sync-loop")
        logger.info("Sync scheduler started (tick %ss)", settings.SYNC_TICK_SECONDS)

    async def stop(self) -> None:
        self.stop_event.set()                  # interrupts rate-limit waits and the between-source checks
        if self._task:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
            self._task = None
        # Let a job that is mid-flight finish its bookkeeping (run row, provider state, lease) before exiting.
        running = [f for f in (self._current, self._pending) if f is not None and not f.done()]
        for fut in running:
            try:
                await asyncio.wait_for(asyncio.wrap_future(fut), timeout=15)
            except Exception:
                logger.warning("A sync job did not stop within 15 s; startup recovery will mark it interrupted")
        if self._executor:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None
        logger.info("Sync scheduler stopped")

    async def _loop(self) -> None:
        try:
            await asyncio.sleep(settings.SYNC_STARTUP_DELAY_SECONDS)
            while not self.stop_event.is_set():
                ran = False
                try:
                    name = await asyncio.to_thread(self.pick_due)
                    if name:
                        self._current = self.executor.submit(run_providers, [name], "schedule", stop=self.stop_event)
                        await asyncio.wrap_future(self._current)
                        ran = True
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("scheduler tick failed")
                await asyncio.sleep(settings.SYNC_BETWEEN_JOBS_SECONDS if ran else settings.SYNC_TICK_SECONDS)
        except asyncio.CancelledError:
            pass

    def pick_due(self) -> Optional[str]:
        db = SessionLocal()
        try:
            now = now_utc()
            due = []
            for name in PROVIDER_ORDER:
                if not PROVIDERS[name]["enabled"]():
                    continue
                st = _provider_state(db, name)
                nd = parse_datetime(st.next_due_at)
                if nd is None or nd <= now:
                    due.append((nd or now - timedelta(days=365), PROVIDER_ORDER.index(name), name))
            db.commit()
            return sorted(due)[0][2] if due else None
        finally:
            db.close()

    # -- manual ----------------------------------------------------------------
    def busy(self) -> bool:
        return _local_lock.locked() or bool(self._pending and not self._pending.done())

    def trigger(self, providers: Optional[list[str]] = None, *, wait: bool = False, timeout: float = 120.0,
                force: bool = True) -> dict:
        """Queue a manual sync. Never blocks the API unless wait=True (used by tests/CLI)."""
        names = [p for p in (providers or PROVIDER_ORDER) if p in PROVIDERS]
        with self._lock:
            if self.busy():
                return {"status": "already_running"}
            self._pending = self.executor.submit(run_providers, names, "manual", force=force, stop=self.stop_event)
            fut = self._pending
        if wait:
            try:
                return {"status": "completed", "run": fut.result(timeout=timeout)}
            except Exception as exc:
                return {"status": "error", "message": _short(exc)}
        return {"status": "started", "providers": names}


scheduler = SyncScheduler()


# ----------------------------------------------------------------------------- status views

def provider_overview(db: Session) -> list[dict]:
    out = []
    for name in PROVIDER_ORDER:
        st = _provider_state_ro(db, name)
        spec = PROVIDERS[name]
        sources = db.query(SourceState).filter(SourceState.provider == name).all() if name in ("rss", "gdelt", "newsdata", "google_news") else []
        out.append({
            "provider": name, "enabled": bool(spec["enabled"]()), "configured": name != "newsdata" or newsdata.configured(),
            "status": st.status, "interval_minutes": spec["interval"](),
            "last_started_at": st.last_started_at or None, "last_finished_at": st.last_finished_at or None,
            "last_success_at": st.last_success_at or None, "next_due_at": st.next_due_at or None,
            "consecutive_failures": st.consecutive_failures, "last_error": st.last_error or None,
            "last_requests": st.last_requests, "last_inserted": st.last_inserted, "total_inserted": st.total_inserted,
            "sources": {"tracked": len(sources), "ok": sum(1 for s in sources if s.status == "ok"),
                        "error": sum(1 for s in sources if s.status in ("error", "rate_limited")),
                        "disabled": sum(1 for s in sources if s.status == "disabled")},
            **({"daily_requests_used": st.usage_requests if st.usage_day == now_utc().strftime("%Y-%m-%d") else 0,
                "daily_request_limit": settings.NEWSDATA_DAILY_REQUEST_LIMIT} if name == "newsdata" else {}),
        })
    return out


def source_overview(db: Session, provider: Optional[str] = None) -> list[dict]:
    q = db.query(SourceState)
    if provider:
        q = q.filter(SourceState.provider == provider)
    return [{
        "key": s.source_key, "provider": s.provider, "label": s.label, "url": s.url, "status": s.status,
        "http_status": s.http_status or None, "last_attempt_at": s.last_attempt_at or None,
        "last_success_at": s.last_success_at or None, "last_error": s.last_error or None,
        "consecutive_failures": s.consecutive_failures, "next_retry_at": s.next_retry_at or None,
        "last_items": s.last_items, "last_inserted": s.last_inserted, "total_inserted": s.total_inserted,
        "total_attempts": s.total_attempts, "total_failures": s.total_failures,
    } for s in q.order_by(SourceState.provider, SourceState.label).all()]


def get_sync_status() -> dict:
    """Backward-compatible status dict (old keys kept) built from persisted runs - so it is correct
    after restarts and never shows a previous run's counters as if they were current."""
    db = SessionLocal()
    try:
        runs = db.query(SyncRun).order_by(SyncRun.id.desc()).limit(1).all()
        running = db.query(SyncRun).filter(SyncRun.status == "running").first()
        last = runs[0] if runs else None
        finished = db.query(SyncRun).filter(SyncRun.status != "running").order_by(SyncRun.id.desc()).first()
        success = db.query(SyncRun).filter(SyncRun.status.in_(["ok", "partial"])).order_by(SyncRun.id.desc()).first()
        fs = run_summary(finished) if finished else None
        total_sources = len(NS.enabled_feeds()) + len(NS.GDELT_QUERIES) + (1 if newsdata.configured() else 0)
        msg = "News sync has not run yet."
        if running:
            msg = f"Sync in progress ({running.providers})…"
        elif fs:
            a = fs["articles"]
            msg = (f"Last run ({fs['providers'] and ', '.join(fs['providers'])}): {a['inserted']} new stories from "
                   f"{fs['sources']['ok']}/{fs['sources']['total']} sources "
                   f"({a['duplicate_url'] + a['duplicate_headline']} duplicates skipped, {fs['sources']['failed']} failed).")
        return {
            "running": bool(running) or scheduler.busy(),
            "last_started_at": last.started_at if last else None,
            "last_finished_at": finished.finished_at if finished else None,
            "last_success_at": success.finished_at if success else None,
            "added": fs["articles"]["inserted"] if fs else 0,
            "checked": fs["articles"]["received"] if fs else 0,
            "successful_feeds": fs["sources"]["ok"] if fs else 0,
            "total_feeds": fs["sources"]["total"] if fs else total_sources,
            "errors": fs["errors"] if fs else [],
            "message": msg,
            "provider_status": {p["provider"]: p for p in provider_overview(db)},
            "last_run": fs,
            # The run in flight (if any). Its counters are only written when it finishes, so `added`/`checked`
            # above ALWAYS describe the last FINISHED run and are never a mix of two runs.
            "current_run": ({"id": running.id, "providers": running.providers.split(","), "started_at": running.started_at}
                            if running else None),
            "counters_describe": "last_finished_run",
            "live_articles": _live_count(db),
        }
    finally:
        db.close()
