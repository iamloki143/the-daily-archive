"""Live verification of every configured news source. Read-only: does NOT touch your database.

    python -m app.tools.verify_feeds                 # RSS feeds + 1 Google News feed + 1 GDELT query (+ NewsData if keyed)
    python -m app.tools.verify_feeds --only rss      # just publisher feeds
    python -m app.tools.verify_feeds --only gdelt --gdelt-queries 3
    python -m app.tools.verify_feeds --json > report.json

Exit status is 0 when every source checked is usable, 1 if any failed (so it can run in CI/cron).
Each source is reported as OK / FAIL with HTTP status, number of parsed items, newest item date and the error.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from ..config import settings
from ..http_client import FetchError
from ..news_sources import GDELT_QUERIES, enabled_feeds, google_edition_feeds
from ..providers import gdelt, google_news, newsdata, rss
from ..providers.rss import FeedParseError
from ..text_utils import parse_datetime


def _newest(entries: list[dict]) -> str:
    dts = [d for d in (parse_datetime(e.get("published")) for e in entries) if d]
    return max(dts).strftime("%Y-%m-%d %H:%M") if dts else "-"


def _check(kind: str, label: str, fn) -> dict:
    started = time.monotonic()
    row = {"kind": kind, "label": label, "ok": False, "http": None, "items": 0, "newest": "-", "error": "", "seconds": 0.0}
    try:
        entries, info = fn()
        row.update(ok=len(entries) > 0, http=info.get("status"), items=len(entries), newest=_newest(entries))
        if not entries:
            row["error"] = "reachable but returned 0 items"
    except (FetchError, FeedParseError, gdelt.GdeltQueryError) as exc:
        row.update(error=f"{type(exc).__name__}: {exc}", http=getattr(exc, "status", None))
    except Exception as exc:  # noqa: BLE001
        row.update(error=f"unexpected {type(exc).__name__}: {exc}")
    row["seconds"] = round(time.monotonic() - started, 1)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["rss", "google", "gdelt", "newsdata"])
    ap.add_argument("--gdelt-queries", type=int, default=1)
    ap.add_argument("--google-feeds", type=int, default=1)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rows: list[dict] = []
    if args.only in (None, "rss"):
        for f in enabled_feeds():
            rows.append(_check("rss", f["publisher"], lambda f=f: (lambda e, m, i: (e, i))(*rss.fetch_feed(f))))
    if args.only in (None, "google"):
        for f in google_edition_feeds()[: args.google_feeds]:
            rows.append(_check("google_news", f["publisher"], lambda f=f: (lambda e, m, i: (e, i))(*google_news.fetch(f))))
    if args.only in (None, "gdelt"):
        for q in GDELT_QUERIES[: args.gdelt_queries]:
            rows.append(_check("gdelt", q["label"], lambda q=q: gdelt.fetch(q["query"])))
    if args.only in (None, "newsdata"):
        if newsdata.configured():
            rows.append(_check("newsdata", "NewsData.io latest", lambda: (lambda e, i: (e, i))(*newsdata.fetch(newsdata.QUERY_PLAN[0]))))
        elif args.only == "newsdata":
            rows.append({"kind": "newsdata", "label": "NewsData.io", "ok": False, "error": "NEWSDATA_API_KEY not set (optional provider)",
                         "http": None, "items": 0, "newest": "-", "seconds": 0})
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        w = max((len(r["label"]) for r in rows), default=10)
        for r in rows:
            print(f"{'OK  ' if r['ok'] else 'FAIL'} {r['kind']:<12} {r['label']:<{w}} http={r['http'] or '-':<4} items={r['items']:<4} newest={r['newest']:<16} {r['seconds']:>5}s {r['error']}")
        ok = sum(1 for r in rows if r["ok"])
        print(f"\n{ok}/{len(rows)} sources usable.")
    return 0 if rows and all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
