"""One ingestion pipeline for every provider (RSS, GDELT, Google News, NewsData.io).

Guarantees
----------
* Re-running a sync never inserts the same story twice (URL identity + same-publisher headline
  identity/similarity). Different publishers reporting the same story are kept as separate
  reports - they are grouped into a developing story by app.events, not discarded.
* `published_at` is the ORIGINAL publication time and is never overwritten. If a provider gives no
  usable date the row stores the ingestion time and says so in `date_basis` ('ingested').
  GDELT's `seendate` is stored as date_basis='provider_seen'.
* Country / language are only ever taken from provider metadata, feed configuration, the publisher
  registry, a country-code domain, or (language only) conservative text detection. Every value
  records where it came from (country_source / language_source). Nothing is guessed from topic.
* Counters have exact meanings (see IngestStats) and are reconciled against COUNT(*) by the caller.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Iterable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from .category_classifier import classify_article
from .config import settings
from .database import SessionLocal
from .geo import COUNTRIES, normalize_country, normalize_language, region_for_code
from .langid import detect_language
from .models import Article
from .news_sources import canonical_domain, publisher_info, publisher_quality
from .text_utils import (canonical_url, classify_article_type, clean_html, headline_key, headline_similarity,
                         host_of, is_http_url, now_iso, now_utc, parse_datetime, registered_domain,
                         strip_publisher_suffix, url_key, utc_iso)

logger = logging.getLogger("daily_archive.ingestion")

PLACEHOLDER = "Open the publisher's original report for the full story."
NEAR_DUPLICATE_SIMILARITY = 0.92          # same publisher + this similar => same story
DEDUPE_WINDOW_DAYS = 14
_REDIRECT_HOSTS = {"feeds.feedburner.com", "feedproxy.google.com", "feeds.feedblitz.com", "news.google.com"}
# ccTLDs that are NOT reliable country indicators (marketing / generic use).
_NON_COUNTRY_TLDS = {"io", "tv", "co", "me", "ai", "fm", "to", "ly", "cc", "ws", "gg", "im", "ac", "ag", "vc", "cx",
                     "nu", "tk", "sh", "la", "ms", "ai", "gl", "gd", "is", "so", "sc", "mu", "ph", "ge"}


@dataclass
class IngestStats:
    """Exact counter definitions.

    received            entries offered to the pipeline (before validation)
    invalid             rejected: no title, no http(s) link, or title too short
    duplicate_url       valid entries whose URL is already in the archive
    duplicate_headline  valid, new-URL entries rejected as the same story from the same publisher
    refreshed           subset of duplicate_url where the stored row gained information
    inserted            NEW article rows created.  received == invalid + duplicate_url + duplicate_headline + inserted
    """
    received: int = 0
    invalid: int = 0
    duplicate_url: int = 0
    duplicate_headline: int = 0
    refreshed: int = 0
    inserted: int = 0
    new_ids: list[int] = field(default_factory=list)

    def merge(self, other: "IngestStats") -> "IngestStats":
        for f in ("received", "invalid", "duplicate_url", "duplicate_headline", "refreshed", "inserted"):
            setattr(self, f, getattr(self, f) + getattr(other, f))
        self.new_ids.extend(other.new_ids)
        return self

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("received", "invalid", "duplicate_url", "duplicate_headline", "refreshed", "inserted")}


# ----------------------------------------------------------------------------- metadata resolution

def _cc_tld(domain: str) -> str:
    tld = (domain or "").rsplit(".", 1)[-1].lower()
    if len(tld) != 2 or tld in _NON_COUNTRY_TLDS:
        return ""
    if tld == "uk":
        return "GB"
    return tld.upper() if tld.upper() in COUNTRIES else ""


def resolve_country(entry: dict, feed: dict, provider: str, domain: str) -> tuple[str, str]:
    """(ISO2, source) of the PUBLISHER's country, or ('', '')."""
    got = normalize_country(entry.get("source_country"))
    if got:
        return got[0], "provider"
    if provider == "rss" and feed.get("country"):
        n = normalize_country(feed["country"])
        if n:
            return n[0], "feed"
    info = publisher_info(domain) if domain else None
    if info:
        n = normalize_country(info["country"])
        if n:
            return n[0], "publisher"
    cc = _cc_tld(domain)
    if cc:
        return cc, "domain"
    return "", ""


def resolve_language(entry: dict, feed: dict, domain: str, text: str) -> tuple[str, str]:
    """(ISO 639-1, source) or ('', ''). Detection only runs when nothing else supplied a language."""
    for value, source in ((entry.get("language"), "provider"), (feed.get("language"), "feed"),
                          (feed.get("channel_language"), "feed")):
        n = normalize_language(value)
        if n:
            return n[0], source
    info = publisher_info(domain) if domain else None
    if info:
        n = normalize_language(info["language"])
        if n:
            return n[0], "publisher"
    det = detect_language(text)
    if det and det[1] >= 0.5:
        return det[0], "detected"
    return "", ""


def resolve_publisher(entry: dict, feed: dict, provider: str, link: str) -> tuple[str, str, str]:
    """(publisher display name, registered domain, via label)."""
    hint = entry.get("source_url") or ""
    domain = canonical_domain(hint) if hint else ""
    if not domain:
        host = host_of(link)
        if host and host not in _REDIRECT_HOSTS:
            domain = canonical_domain(host)
        elif provider == "rss" and feed.get("url"):
            domain = canonical_domain(host_of(feed["url"]))
    info = publisher_info(domain) if domain else None
    given = clean_html(entry.get("source") or "")
    if provider == "google_news":
        name, via = given or (info["name"] if info else domain), "Google News"
    elif provider == "gdelt":
        name, via = (info["name"] if info else (given or domain)), "GDELT"
    elif provider == "newsdata":
        name, via = given or (info["name"] if info else domain), "NewsData.io"
    else:
        name = info["name"] if info else (feed.get("publisher") or given or domain)
        via = feed.get("publisher", "")
    return (name or "Global news source")[:200], domain, via[:200]


# ----------------------------------------------------------------------------- helpers

def _feed_image(url: str) -> tuple[str, str]:
    from .image_service import is_generic_url
    url = (url or "").strip()
    if not url or is_generic_url(url):
        return "", ""
    return url[:1000], "rss_media"


def _identity(domain: str, name: str) -> str:
    return domain or f"name:{(name or '').strip().lower()}"


def _chunks(items: list, size: int = 400):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _article_dates(entry: dict, now) -> tuple[str, str, str]:
    """(published_at, date_basis, latest_update_at)."""
    dt = parse_datetime(entry.get("published"))
    basis = entry.get("date_basis") or "published"
    if dt is None or dt > now + timedelta(days=1):
        published, basis = utc_iso(now), "ingested"
    else:
        published = utc_iso(dt)
    upd = parse_datetime(entry.get("updated"))
    latest = utc_iso(upd) if upd and upd > (parse_datetime(published) or now) and upd <= now + timedelta(days=1) else ""
    return published, basis, latest


# ----------------------------------------------------------------------------- the pipeline

def ingest_entries(db: Session, entries: Iterable[dict], *, provider: str, feed: Optional[dict] = None,
                   now=None) -> IngestStats:
    """Validate, de-duplicate and store entries. Commits once. Does not run event/topic indexing."""
    feed = feed or {}
    now = now or now_utc()
    stamp = utc_iso(now)
    stats = IngestStats()
    entries = list(entries)[: settings.MAX_ENTRIES_PER_FEED]

    prepared = []
    for entry in entries:
        stats.received += 1
        title = clean_html(entry.get("title", ""))
        link = canonical_url((entry.get("link") or "").strip())
        if not title or len(title) < 8 or not is_http_url(link):
            stats.invalid += 1
            continue
        name, domain, via = resolve_publisher(entry, feed, provider, link)
        if provider == "google_news":
            title = strip_publisher_suffix(title) if re.search(re.escape(name[:20]) + r"\s*$", title, re.I) else title
        prepared.append({"entry": entry, "title": title, "link": link, "ukey": url_key(link),
                         "hkey": headline_key(title), "name": name, "domain": domain, "via": via})

    # --- load what the archive already knows about this batch (bounded queries)
    ukeys = list({p["ukey"] for p in prepared})
    known_urls: dict[str, Article] = {}
    for chunk in _chunks(ukeys):
        for a in db.query(Article).filter(Article.canonical_url.in_(chunk)).all():
            known_urls[a.canonical_url] = a
    raw_links = [p["link"] for p in prepared if p["ukey"] not in known_urls]
    for chunk in _chunks(raw_links):     # legacy rows not yet backfilled
        for a in db.query(Article).filter(Article.source_url.in_(chunk)).all():
            known_urls.setdefault(url_key(a.source_url), a)

    cutoff = utc_iso(now - timedelta(days=DEDUPE_WINDOW_DAYS))
    domains = list({p["domain"] for p in prepared if p["domain"]})
    recent: dict[str, list[tuple[str, str]]] = {}       # identity -> [(headline_key, headline)]
    for chunk in _chunks(domains, 200):
        for hk, hl, dom in db.query(Article.headline_key, Article.headline, Article.publisher_domain).filter(
                Article.publisher_domain.in_(chunk), Article.published_at >= cutoff).all():
            recent.setdefault(dom, []).append((hk or headline_key(hl), hl))
    hkeys = list({p["hkey"] for p in prepared if p["hkey"]})
    legacy_unowned: set[str] = set()                     # same headline from un-backfilled legacy rows
    for chunk in _chunks(hkeys):
        for (hk,) in db.query(Article.headline_key).filter(Article.headline_key.in_(chunk), Article.publisher_domain == "").all():
            legacy_unowned.add(hk)

    seen_urls: set[str] = set()
    new_rows: list[Article] = []
    for p in prepared:
        entry, title, link = p["entry"], p["title"], p["link"]
        existing = known_urls.get(p["ukey"])
        if existing is not None or p["ukey"] in seen_urls:
            stats.duplicate_url += 1
            if existing is not None and _refresh(existing, entry, p, feed, provider, stamp, now):
                stats.refreshed += 1
            continue
        ident = _identity(p["domain"], p["name"])
        bucket = recent.setdefault(ident, [])
        if p["hkey"] and (p["hkey"] in {k for k, _h in bucket} or
                          p["hkey"] in legacy_unowned or
                          any(headline_similarity(title, h) >= NEAR_DUPLICATE_SIMILARITY for _k, h in bucket)):
            stats.duplicate_headline += 1
            continue
        bucket.append((p["hkey"], title))
        seen_urls.add(p["ukey"])

        excerpt = clean_html(entry.get("summary", ""))[:6000]
        if not excerpt or headline_key(excerpt) == p["hkey"]:
            excerpt = PLACEHOLDER
        published, basis, latest = _article_dates(entry, now)
        country, country_src = resolve_country(entry, feed, provider, p["domain"])
        lang_text = f"{title}. {'' if excerpt == PLACEHOLDER else excerpt}"
        lang, lang_src = resolve_language(entry, feed, p["domain"], lang_text)
        category = classify_article(headline=title, content=excerpt,
                                    fallback=entry.get("category") or feed.get("category") or "World Politics")
        image, image_source = _feed_image(entry.get("image", ""))
        info = publisher_info(p["domain"]) if p["domain"] else None
        quality = info["quality"] if info else float(feed.get("quality") or 0.9)
        cn = normalize_country(country)
        new_rows.append(Article(
            category=category, headline=title[:300], subheading="", content=excerpt,
            image_url=image, image_source=image_source, image_status="unchecked", updated_at=stamp,
            source_name=p["name"], source_url=link[:1000],
            source_country=(cn[1] if cn else ""), language=(normalize_language(lang)[1] if lang else ""),
            published_at=published, event_date="", ai_explanation="", is_video=bool(entry.get("is_video")), is_demo=False,
            canonical_url=p["ukey"][:1000], headline_key=p["hkey"][:300], publisher_domain=p["domain"][:200],
            provider=provider, via=p["via"], feed_key=(feed.get("key") or "")[:60],
            country_code=country, region=region_for_code(country), language_code=lang,
            country_source=country_src, language_source=lang_src, date_basis=basis,
            article_type=classify_article_type(title, link), first_ingested_at=stamp, last_ingested_at=stamp,
            latest_update_at=latest, source_quality=quality,
        ))
    if new_rows:
        db.add_all(new_rows)
        db.flush()
        stats.new_ids = [a.id for a in new_rows]
        stats.inserted = len(new_rows)
    db.commit()
    return stats


def _refresh(existing: Article, entry: dict, p: dict, feed: dict, provider: str, stamp: str, now) -> bool:
    """Re-observation: record it, fill EMPTY metadata, never overwrite published_at."""
    changed = False
    existing.last_ingested_at = stamp
    if not existing.first_ingested_at:
        pass    # legacy row: unknown first-ingest time stays unknown (not invented)
    upd = parse_datetime(entry.get("updated"))
    pub = parse_datetime(existing.published_at)
    if upd and pub and upd > pub and upd <= now + timedelta(days=1):
        iso = utc_iso(upd)
        if iso > (existing.latest_update_at or ""):
            existing.latest_update_at = iso
            changed = True
    if not existing.image_url:
        img, src = _feed_image(entry.get("image", ""))
        if img:
            existing.image_url, existing.image_source, changed = img, src, True
    if not existing.country_code:
        c, s = resolve_country(entry, feed, provider, existing.publisher_domain or p["domain"])
        if c:
            existing.country_code, existing.region, existing.country_source, changed = c, region_for_code(c), s, True
            existing.source_country = existing.source_country or COUNTRIES[c][0]
    if not existing.language_code:
        l, s = resolve_language(entry, feed, existing.publisher_domain or p["domain"], "")
        if l and s != "detected":
            existing.language_code, existing.language_source, changed = l, s, True
            existing.language = existing.language or (normalize_language(l) or ("", ""))[1]
    if not existing.canonical_url:
        existing.canonical_url, existing.headline_key = p["ukey"][:1000], p["hkey"][:300]
        existing.publisher_domain = existing.publisher_domain or p["domain"]
        changed = True
    return changed


# ----------------------------------------------------------------------------- orchestration helper

def after_ingest(db: Session, new_ids: list[int]) -> dict:
    """Index new rows: topic matches + developing-story assignment. Failures never break ingestion."""
    out = {"topic_matches": 0, "events_touched": 0}
    if not new_ids:
        return out
    try:
        from .recommendation_service import match_new_articles
        out["topic_matches"] = match_new_articles(db, new_ids)
    except Exception:
        db.rollback()
        logger.exception("topic matching failed for %d new articles", len(new_ids))
    try:
        from .events import assign_articles_to_events
        out["events_touched"] = assign_articles_to_events(db, new_ids)
    except Exception:
        db.rollback()
        logger.exception("event grouping failed for %d new articles", len(new_ids))
    try:
        from . import cache_service
        cache_service.bump_generation()      # retrieval / answer caches are stale after new stories
    except Exception:  # pragma: no cover
        logger.exception("cache bump failed")
    return out


def ingest_and_index(entries: list[dict], *, provider: str, feed: Optional[dict] = None) -> IngestStats:
    """Open a session, ingest, index. Used by providers' jobs and by tests."""
    db = SessionLocal()
    try:
        stats = ingest_entries(db, entries, provider=provider, feed=feed)
        after_ingest(db, stats.new_ids)
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ----------------------------------------------------------------------------- legacy backfill

def backfill_legacy_metadata(db: Session, batch: int = 500, max_rows: int = 20000) -> int:
    """Fill the new 0.7.0 columns for rows created by older versions. Idempotent, additive,
    only touches rows whose canonical_url is still ''. Values keep their provenance:
    legacy provider-supplied country/language -> 'provider'; publisher registry -> 'publisher';
    country-code TLD -> 'domain'; conservative detection -> 'detected'. Nothing is invented.
    """
    done = 0
    while done < max_rows:
        rows = db.query(Article).filter(Article.canonical_url == "").order_by(Article.id).limit(batch).all()
        if not rows:
            break
        for a in rows:
            link = a.source_url or ""
            a.canonical_url = (url_key(link) if is_http_url(link) else f"legacy:{a.id}")[:1000]
            a.headline_key = headline_key(a.headline)[:300]
            host = host_of(link)
            if host and host not in _REDIRECT_HOSTS:
                a.publisher_domain = canonical_domain(host)[:200]
            elif re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", (a.source_name or "").lower()):
                a.publisher_domain = canonical_domain(a.source_name.lower())[:200]
            if "news.google.com" in host and not a.via:
                a.via = "Google News"
            info = publisher_info(a.publisher_domain) if a.publisher_domain else None
            if not a.country_code:
                got = normalize_country(a.source_country)
                if got:
                    a.country_code, a.country_source = got[0], "provider"
                elif info and normalize_country(info["country"]):
                    a.country_code, a.country_source = normalize_country(info["country"])[0], "publisher"
                elif _cc_tld(a.publisher_domain):
                    a.country_code, a.country_source = _cc_tld(a.publisher_domain), "domain"
                a.region = region_for_code(a.country_code) if a.country_code else ""
            if not a.language_code:
                got = normalize_language(a.language)
                if got:
                    a.language_code, a.language_source = got[0], "provider"
                elif info and normalize_language(info["language"]):
                    a.language_code, a.language_source = normalize_language(info["language"])[0], "publisher"
                else:
                    det = detect_language(f"{a.headline}. {'' if a.content == PLACEHOLDER else a.content}")
                    if det and det[1] >= 0.5:
                        a.language_code, a.language_source = det[0], "detected"
            if not a.article_type:
                a.article_type = classify_article_type(a.headline, link)
            if not a.provider:
                a.provider = "legacy"
            a.source_quality = info["quality"] if info else 0.9
        db.commit()
        done += len(rows)
    if done:
        logger.info("Backfilled 0.7.0 metadata for %d existing articles", done)
    return done
