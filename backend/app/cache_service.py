"""Optional Redis cache. SQLite stays the durable store; Redis only speeds things up.

* Every operation swallows Redis errors, so the app keeps working when Redis is
  down and automatically reconnects after `REDIS_RETRY_SECONDS`.
* A "generation" counter is part of retrieval/answer cache keys. Bumping it
  (when articles change) invalidates every dependent entry in O(1).
"""
import json
import logging
import threading
import time
from typing import Any

from .config import settings

logger = logging.getLogger(__name__)
PREFIX = "dailyarchive:"
_lock = threading.Lock()
_client = None
_last_attempt = 0.0
_local_generation = 0
_pending_bump = False   # a bump happened while Redis was unreachable


def _connect():
    import redis
    client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True,
                                  socket_connect_timeout=1, socket_timeout=1)
    client.ping()
    return client


def _redis():
    """Return a live client or None, retrying at most every REDIS_RETRY_SECONDS."""
    global _client, _last_attempt, _pending_bump
    if _client is not None:
        return _client
    now = time.monotonic()
    with _lock:
        if _client is not None:
            return _client
        if _last_attempt and now - _last_attempt < settings.REDIS_RETRY_SECONDS:
            return None
        _last_attempt = now
        try:
            _client = _connect()
            logger.info("Redis cache connected")
            if _pending_bump:  # entries written before the outage may now be stale
                _client.incr(PREFIX + "gen")
                _pending_bump = False
        except Exception as exc:
            logger.warning("Redis unavailable; continuing without Redis cache: %s", exc)
            _client = None
    return _client


def _lost(exc: Exception) -> None:
    global _client, _last_attempt
    logger.warning("Redis operation failed; falling back to SQLite-only: %s", exc)
    _client = None
    _last_attempt = time.monotonic()


def reset_for_tests() -> None:
    global _client, _last_attempt, _local_generation, _pending_bump
    _client, _last_attempt, _local_generation, _pending_bump = None, 0.0, 0, False


def get_json(key: str):
    client = _redis()
    if not client:
        return None
    try:
        value = client.get(key)
        return json.loads(value) if value else None
    except Exception as exc:
        _lost(exc)
        return None


def set_json(key: str, value: Any, ttl: int = 86400) -> None:
    client = _redis()
    if not client:
        return
    try:
        client.setex(key, ttl, json.dumps(value, ensure_ascii=False))
    except Exception as exc:
        _lost(exc)


def delete(*keys: str) -> None:
    client = _redis()
    if not client or not keys:
        return
    try:
        client.delete(*keys)
    except Exception as exc:
        _lost(exc)


def delete_pattern(pattern: str) -> None:
    client = _redis()
    if not client:
        return
    try:
        keys = list(client.scan_iter(match=pattern, count=200))
        if keys:
            client.delete(*keys)
    except Exception as exc:
        _lost(exc)


def generation() -> int:
    """Monotonic marker of 'the archive changed'. Falls back to a local counter."""
    client = _redis()
    if client:
        try:
            value = client.get(PREFIX + "gen")
            return int(value) if value else 0
        except Exception as exc:
            _lost(exc)
    return _local_generation


def bump_generation() -> None:
    global _local_generation, _pending_bump
    _local_generation += 1
    client = _redis()
    if client:
        try:
            client.incr(PREFIX + "gen")
            return
        except Exception as exc:
            _lost(exc)
    _pending_bump = True


def invalidate_article(article_id: int, *, bump: bool = True) -> None:
    """Call whenever an article row changes (content, image, explanation, category).

    `bump=False` is for changes that cannot affect retrieval ranking (e.g. images),
    so the retrieval/answer caches are kept.
    """
    delete(f"{PREFIX}article:{article_id}", f"{PREFIX}explanation:{article_id}")
    delete_pattern(f"{PREFIX}explain:*:{article_id}:*")
    if bump:
        bump_generation()


def status() -> dict:
    client = _redis()
    info = {"enabled": client is not None, "backend": "redis" if client else "sqlite_fallback",
            "generation": generation()}
    if client:
        try:
            info["keys"] = client.dbsize()
        except Exception:
            pass
    return info
