"""Rate-limit handling, retries and caps of the polite HTTP client (no real network, no real sleeping)."""
import pytest
import requests

from app.http_client import FetchError, PoliteHttp, RateLimiter, parse_retry_after


class FakeResp:
    def __init__(self, status=200, body=b"ok", headers=None, url="https://x.test/"):
        self.status_code, self._body, self.headers, self.url = status, body, headers or {}, url

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]

    def close(self):
        pass


class FakeSession:
    def __init__(self, script):
        self.script, self.calls, self.max_redirects = list(script), 0, 5

    def get(self, url, **kw):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Clock:
    def __init__(self):
        self.t, self.sleeps = 1000.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(round(s, 3))
        self.t += s


def client(script):
    clock = Clock()
    limiter = RateLimiter(clock=clock.now, sleep=clock.sleep)

    class NoJitter:
        def uniform(self, a, b):
            return 0.0
    return PoliteHttp(session=FakeSession(script), limiter=limiter, sleep=clock.sleep, rng=NoJitter()), clock


def test_429_is_retried_and_retry_after_is_honoured():
    c, clock = client([FakeResp(429, headers={"Retry-After": "7"}), FakeResp(200, b"data")])
    result = c.get("https://x.test/", key="gdelt", max_retries=2)
    assert result.content == b"data" and result.attempts == 2
    assert 7.0 in clock.sleeps          # slept exactly what the server asked


def test_exponential_backoff_without_retry_after():
    c, clock = client([FakeResp(503), FakeResp(503), FakeResp(200, b"fine")])
    c.get("https://x.test/", key="k", max_retries=3, backoff_base=2.0)
    assert clock.sleeps == [2.0, 4.0]    # 2 * 2**0, 2 * 2**1


def test_retries_exhausted_raises_with_status():
    c, _ = client([FakeResp(429), FakeResp(429), FakeResp(429)])
    with pytest.raises(FetchError) as e:
        c.get("https://x.test/", key="k", max_retries=2)
    assert e.value.kind == "rate_limited" and e.value.status == 429 and e.value.attempts == 3


def test_long_retry_after_is_not_slept_through():
    """If the server wants a long pause we defer (raise) instead of blocking a worker thread."""
    c, clock = client([FakeResp(429, headers={"Retry-After": "3600"})])
    with pytest.raises(FetchError) as e:
        c.get("https://x.test/", key="k", max_retries=3, max_retry_after=60)
    assert e.value.retry_after == 3600 and clock.sleeps == []


@pytest.mark.parametrize("status", [403, 404, 410, 401])
def test_permanent_errors_are_not_retried(status):
    c, _ = client([FakeResp(status)])
    with pytest.raises(FetchError) as e:
        c.get("https://x.test/", key="k", max_retries=3)
    assert e.value.status == status and c.session.calls == 1


def test_timeouts_and_connection_errors_are_retried():
    c, clock = client([requests.exceptions.Timeout(), requests.exceptions.ConnectionError("boom"), FakeResp(200, b"ok")])
    assert c.get("https://x.test/", key="k", max_retries=3).content == b"ok"
    assert len(clock.sleeps) == 2


def test_oversized_response_is_rejected():
    c, _ = client([FakeResp(200, b"x" * 5000)])
    with pytest.raises(FetchError) as e:
        c.get("https://x.test/", key="k", max_bytes=1000)
    assert e.value.kind == "too_large"


def test_redirect_loop_is_reported():
    c, _ = client([requests.exceptions.TooManyRedirects("loop")])
    with pytest.raises(FetchError) as e:
        c.get("https://x.test/", key="k")
    assert e.value.kind == "redirect_loop"


def test_requests_to_one_key_are_spaced_sequentially():
    c, clock = client([FakeResp(200), FakeResp(200), FakeResp(200)])
    for _ in range(3):
        c.get("https://x.test/", key="gdelt", min_interval=10.0)
    assert clock.sleeps == [10.0, 10.0]  # first request immediate, then 10 s between each


def test_different_keys_do_not_wait_for_each_other():
    c, clock = client([FakeResp(200), FakeResp(200)])
    c.get("https://a.test/", key="host:a", min_interval=10.0)
    c.get("https://b.test/", key="host:b", min_interval=10.0)
    assert clock.sleeps == []


def test_parse_retry_after_forms():
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("garbage") is None
    assert parse_retry_after("Wed, 21 Oct 2099 07:28:00 GMT") > 1000
