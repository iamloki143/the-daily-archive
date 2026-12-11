"""A polite HTTP client for news providers.

* Requests to the same limiter key are spaced by a minimum interval (sequential, never bursty).
* HTTP 429 and transient 5xx / network errors are retried with exponential backoff + jitter.
* `Retry-After` is honoured. If the server asks us to wait longer than we are willing to block a
  worker thread, we raise `FetchError(kind="rate_limited", retry_after=...)` immediately so the
  scheduler can defer the work instead of sleeping.
* Permanent errors (400/401/403/404/410...) are NOT retried; they are reported with their status.
* Responses are streamed and capped in size (protects against runaway or hostile feeds).

Clock, sleep, jitter and the requests session are injectable, so retry behaviour is unit-tested
deterministically without real waiting.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from typing import Callable, Optional

import requests

from .config import settings

logger = logging.getLogger("daily_archive.http")

RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """kind: rate_limited | http_error | timeout | connection | too_large | redirect_loop | cancelled"""

    def __init__(self, message: str, *, kind: str, status: Optional[int] = None,
                 retry_after: Optional[float] = None, attempts: int = 1):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.attempts = attempts


@dataclass
class FetchResult:
    status: int
    content: bytes
    headers: dict = field(default_factory=dict)
    final_url: str = ""
    attempts: int = 1
    elapsed: float = 0.0

    @property
    def text(self) -> str:
        enc = "utf-8"
        ctype = self.headers.get("content-type", "")
        if "charset=" in ctype:
            enc = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        return self.content.decode(enc, errors="replace")


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Seconds from a Retry-After header (delta-seconds or HTTP-date); None if absent/invalid."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


class RateLimiter:
    """Thread-safe minimum spacing between requests that share a key (e.g. 'gdelt', 'host:bbc.co.uk')."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._clock, self._sleep = clock, sleep
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, key: str, min_interval: float, stop: Optional[threading.Event] = None) -> None:
        if min_interval <= 0:
            return
        with self._lock:
            now = self._clock()
            ready_at = self._last.get(key, -1e18) + min_interval
            delay = max(0.0, ready_at - now)
            # Reserve our slot before sleeping so concurrent callers queue behind us.
            self._last[key] = max(now, ready_at)
        if delay > 0:
            if stop is not None:
                if stop.wait(delay):
                    raise FetchError("cancelled", kind="cancelled")
            else:
                self._sleep(delay)

    def mark(self, key: str) -> None:
        """Record 'a request just finished' (so the interval is measured from completion)."""
        with self._lock:
            self._last[key] = max(self._last.get(key, 0.0), self._clock())


class PoliteHttp:
    def __init__(self, session: Optional[requests.Session] = None, limiter: Optional[RateLimiter] = None,
                 sleep: Callable[[float], None] = time.sleep, rng: Optional[random.Random] = None):
        self.session = session or requests.Session()
        self.session.max_redirects = 5
        self.limiter = limiter or RateLimiter()
        self._sleep = sleep
        self._rng = rng or random.Random()

    def _pause(self, seconds: float, stop: Optional[threading.Event]) -> None:
        if seconds <= 0:
            return
        if stop is not None:
            if stop.wait(seconds):
                raise FetchError("cancelled", kind="cancelled")
        else:
            self._sleep(seconds)

    def get(self, url: str, *, params: Optional[dict] = None, key: str = "default", min_interval: float = 0.0,
            timeout: float = 20.0, max_retries: int = 2, backoff_base: float = 2.0, backoff_cap: float = 60.0,
            max_bytes: Optional[int] = None, headers: Optional[dict] = None,
            max_retry_after: Optional[float] = None, stop: Optional[threading.Event] = None) -> FetchResult:
        max_bytes = max_bytes or settings.RSS_MAX_BYTES
        max_retry_after = settings.HTTP_MAX_RETRY_AFTER_SECONDS if max_retry_after is None else max_retry_after
        hdrs = {"User-Agent": settings.HTTP_USER_AGENT, "Accept": "*/*", "Accept-Encoding": "gzip, deflate"}
        hdrs.update(headers or {})
        started = time.monotonic()
        last_error: Optional[FetchError] = None
        for attempt in range(1, max_retries + 2):
            self.limiter.wait(key, min_interval, stop)
            try:
                resp = self.session.get(url, params=params, headers=hdrs, timeout=timeout, stream=True, allow_redirects=True)
            except requests.exceptions.TooManyRedirects as exc:
                raise FetchError(f"too many redirects: {exc}", kind="redirect_loop", attempts=attempt) from exc
            except requests.exceptions.Timeout as exc:
                last_error = FetchError(f"timeout after {timeout}s", kind="timeout", attempts=attempt)
                logger.info("%s: timeout (attempt %d)", key, attempt)
            except requests.exceptions.RequestException as exc:
                last_error = FetchError(f"{type(exc).__name__}: {str(exc)[:160]}", kind="connection", attempts=attempt)
                logger.info("%s: connection error (attempt %d): %s", key, attempt, exc)
            else:
                self.limiter.mark(key)
                status = resp.status_code
                if status in RETRY_STATUSES:
                    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
                    snippet = ""
                    try:
                        snippet = resp.raw.read(160, decode_content=True).decode("utf-8", "replace").strip()[:120]
                    except Exception:  # pragma: no cover
                        pass
                    finally:
                        resp.close()
                    kind = "rate_limited" if status == 429 else "http_error"
                    last_error = FetchError(f"HTTP {status}" + (f": {snippet}" if snippet else ""), kind=kind,
                                            status=status, retry_after=retry_after, attempts=attempt)
                    if retry_after is not None and retry_after > max_retry_after:
                        raise last_error          # too long to block a worker: let the scheduler defer
                    if attempt <= max_retries:
                        delay = retry_after if retry_after is not None else min(
                            backoff_cap, backoff_base * (2 ** (attempt - 1)) + self._rng.uniform(0, 1))
                        logger.info("%s: HTTP %d, retrying in %.1fs (attempt %d/%d)", key, status, delay, attempt, max_retries + 1)
                        self._pause(delay, stop)
                        self.limiter.mark(key)
                        continue
                    raise last_error
                if status >= 400:
                    resp.close()
                    raise FetchError(f"HTTP {status}", kind="http_error", status=status, attempts=attempt)
                try:
                    body = bytearray()
                    for chunk in resp.iter_content(chunk_size=65536):
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise FetchError(f"response larger than {max_bytes} bytes", kind="too_large", status=status, attempts=attempt)
                finally:
                    resp.close()
                return FetchResult(status=status, content=bytes(body),
                                   headers={k.lower(): v for k, v in resp.headers.items()},
                                   final_url=str(resp.url), attempts=attempt, elapsed=time.monotonic() - started)
            if attempt <= max_retries:
                self._pause(min(backoff_cap, backoff_base * (2 ** (attempt - 1)) + self._rng.uniform(0, 1)), stop)
        assert last_error is not None
        raise last_error


# Process-wide client so every provider shares one limiter (limits are per key, not per call site).
http = PoliteHttp()
