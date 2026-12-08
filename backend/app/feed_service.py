import logging
import re
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit, urljoin, parse_qsl, urlencode, quote_plus

import requests
from sqlalchemy.orm import Session

from . import cache_service
from .config import settings
from .database import SessionLocal
from .models import Article, FollowedTopic
from .news_sources import FEEDS
from .category_classifier import classify_article

logger = logging.getLogger("daily_archive.feeds")
_sync_lock = threading.Lock()
_stop_scheduler = threading.Event()
_scheduler_thread = None
_sync_status = {
    "running": False,
    "last_started_at": None,
    "last_finished_at": None,
    "last_success_at": None,
    "added": 0,
    "checked": 0,
    "successful_feeds": 0,
    "total_feeds": len(FEEDS),
    "errors": [],
    "message": "News sync has not run yet.",
}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        value = data.strip()
        if value:
            self.parts.append(value)


def clean_html(value: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(value or "")
        text = " ".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", text).strip()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower()


def child_text(element, names):
    wanted = {name.lower() for name in names}
    for child in list(element):
        if local_name(child.tag) in wanted:
            if child.text and child.text.strip():
                return child.text.strip()
            # Atom content can contain nested XHTML markup.
            return ET.tostring(child, encoding="unicode", method="html")
    return ""


def canonical_url(url: str) -> str:
    parts = urlsplit((url or "").strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "mc_cid", "mc_eid"}]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def parse_feed(xml_bytes: bytes, feed_url: str = ""):
    root = ET.fromstring(xml_bytes)
    entries = [node for node in root.iter() if local_name(node.tag) in {"item", "entry"}]
    parsed = []
    for entry in entries:
        title = child_text(entry, ["title"])
        link = child_text(entry, ["link"])
        if not link.startswith(("http://", "https://")):
            link = ""
            for child in list(entry):
                if local_name(child.tag) == "link":
                    candidate = child.attrib.get("href", "")
                    if candidate.startswith(("http://", "https://")) and child.attrib.get("rel", "alternate") == "alternate":
                        link = candidate
                        break
        summary = child_text(entry, ["description", "summary", "encoded", "content"])
        published = child_text(entry, ["pubdate", "published", "updated", "date"])
        image_candidates = []
        is_video = False
        for node in entry.iter():
            tag = local_name(node.tag)
            url = node.attrib.get("url") or node.attrib.get("href")
            media_type = (node.attrib.get("type") or "").lower()
            medium = (node.attrib.get("medium") or "").lower()
            width = node.attrib.get("width")
            try:
                width = int(width) if width else 0
            except (TypeError, ValueError):
                width = 0
            if not url:
                continue
            if media_type.startswith("video/") or medium == "video":
                is_video = True
            elif (media_type.startswith("image/") or medium == "image" or tag in {"thumbnail", "enclosure"}) and width >= 400:
                image_candidates.append((width, url))
            elif (media_type.startswith("image/") or medium == "image" or tag == "thumbnail"):
                image_candidates.append((width, url))
        if summary:
            # RSS descriptions often embed lazy-loaded images or srcset variants.
            # Keep the largest declared candidate instead of silently losing it.
            for match in re.finditer(r'<img\b[^>]*>', summary, re.IGNORECASE):
                tag_text = match.group(0)
                for attr in ("data-src", "data-original", "src"):
                    found = re.search(rf'{attr}=["\']([^"\']+)', tag_text, re.IGNORECASE)
                    if found:
                        image_candidates.append((0, found.group(1)))
                srcset = re.search(r'srcset=["\']([^"\']+)', tag_text, re.IGNORECASE)
                if srcset:
                    for candidate in srcset.group(1).split(","):
                        bits = candidate.strip().split()
                        if bits:
                            width_match = re.search(r"(\d+)w$", bits[1]) if len(bits) > 1 else None
                            image_candidates.append((int(width_match.group(1)) if width_match else 0, bits[0]))
        image = max(image_candidates, key=lambda item: item[0])[1] if image_candidates else ""
        if image:
            image = urljoin(feed_url or link, image.strip())
            if urlsplit(image).scheme not in {"http", "https"}:
                image = ""
        source = child_text(entry, ["source"])
        parsed.append({"title": title, "link": link, "summary": summary, "published": published, "image": image, "is_video": is_video, "source": clean_html(source)})
    return parsed


def published_iso(raw: str) -> str:
    if raw:
        try:
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except Exception:
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            except Exception:
                pass
    return datetime.now(timezone.utc).isoformat()


def configured_feeds() -> list[dict]:
    """Combine broad publisher feeds with RSS searches for each followed topic."""
    feeds = list(FEEDS)
    db = SessionLocal()
    try:
        topics = db.query(FollowedTopic).all()
        for topic in topics:
            kind = (topic.topic_type or "Other").lower()
            if kind in {"team", "competition"}:
                category = "Football"
            elif kind in {"company", "technology"}:
                category = "Technology"
            elif kind == "entertainment":
                category = "Entertainment"
            else:
                category = "World Politics"
            query = quote_plus(topic.name)
            feeds.append({
                "category": category,
                "publisher": f"Google News · {topic.name}",
                "url": f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en",
            })
    finally:
        db.close()
    return feeds


def _headline_key(title: str) -> str:
    """Normalised headline used to skip the same story arriving via another feed."""
    title = re.sub(r"\s[-–|]\s[^-–|]{2,40}$", "", title or "")   # Google News appends " - Publisher"
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _feed_image(url: str) -> tuple[str, str]:
    """(image_url, image_source) for a feed entry; generic site images are dropped at ingestion."""
    from .image_service import is_generic_url
    url = (url or "").strip()
    if not url or is_generic_url(url):
        return "", ""
    return url[:1000], "rss_media"


def store_entries(feed_config: dict, entries: list[dict]) -> dict:
    """Persist normalized provider entries into the shared article archive."""
    added = 0
    checked = 0
    db: Session = SessionLocal()
    try:
        known_titles = {_headline_key(h) for (h,) in db.query(Article.headline).order_by(Article.id.desc()).limit(8000).all()}
        now_stamp = datetime.now(timezone.utc).isoformat()
        for entry in entries[:100]:
            title = clean_html(entry.get("title", ""))
            link = canonical_url(entry.get("link", ""))
            if not title or not link or not urlsplit(link).scheme.startswith("http"):
                continue
            checked += 1
            exists = db.query(Article.id).filter(Article.source_url == link).first()
            if exists:
                continue
            title_key = _headline_key(title)
            if title_key in known_titles:
                continue
            known_titles.add(title_key)
            excerpt = clean_html(entry.get("summary", "")) or "Open the publisher's original report for the full story."
            excerpt = excerpt[:6000]
            article_category = classify_article(
                headline=title,
                content=excerpt,
                fallback=entry.get("category") or feed_config.get("category", "World Politics"),
            )
            feed_image, feed_image_source = _feed_image(entry.get("image", ""))
            db.add(Article(
                category=article_category,
                headline=title[:300],
                subheading="",
                content=excerpt,
                image_url=feed_image,
                image_source=feed_image_source,
                image_status="unchecked",
                updated_at=now_stamp,
                source_name=(entry.get("source") or feed_config.get("publisher", "Global news source"))[:200],
                source_url=link[:1000],
                source_country=(entry.get("source_country") or "")[:80],
                language=(entry.get("language") or "")[:40],
                published_at=published_iso(entry.get("published", "")),
                event_date="",
                ai_explanation="",
                is_video=bool(entry.get("is_video", False)),
                is_demo=False,
            ))
            added += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {"publisher": feed_config.get("publisher", "Global news source"),
            "category": feed_config.get("category", "World Politics"),
            "checked": checked, "added": added}


def fetch_one_feed(feed_config: dict) -> dict:
    response = requests.get(
        feed_config["url"],
        headers={"User-Agent": "TheDailyArchive/1.0 (personal news reader)"},
        timeout=18,
    )
    response.raise_for_status()
    entries = parse_feed(response.content, feed_config["url"])
    return store_entries(feed_config, entries)


def sync_all_feeds() -> dict:
    if not _sync_lock.acquire(blocking=False):
        return {"status": "already_running", **_sync_status}
    _sync_status.update({
        "running": True,
        "last_started_at": datetime.now(timezone.utc).isoformat(),
        "errors": [],
        "message": "Checking configured RSS feeds…",
    })
    total_added = 0
    total_checked = 0
    successful_feeds = 0
    errors = []
    try:
        feeds = configured_feeds()
        for config in feeds:
            try:
                result = fetch_one_feed(config)
                total_added += result["added"]
                total_checked += result["checked"]
                successful_feeds += 1
            except Exception as exc:
                message = f"{config['publisher']} ({config['category']}): {str(exc)[:240]}"
                errors.append(message)
                logger.warning("RSS feed failed: %s", message)
        # Global providers are separate from publisher RSS and feed the same archive.
        try:
            from .global_news_service import fetch_global_news, provider_status
            for result in fetch_global_news():
                total_added += result.get("added", 0)
                total_checked += result.get("checked", 0)
                if result.get("successful_queries", 0) > 0 or (not result.get("errors") and not result.get("error")):
                    successful_feeds += 1
                if result.get("errors"):
                    errors.extend([f"{result['provider']}: {item}" for item in result["errors"]])
                elif result.get("error"):
                    errors.append(f"{result['provider']}: {result['error']}")
        except Exception as exc:
            errors.append(f"Global news providers: {str(exc)[:240]}")
            logger.exception("Global news provider sync failed")
        if total_added:
            cache_service.bump_generation()   # new stories: retrieval / answer caches are stale
            try:
                from .image_service import kick_background_enrichment
                kick_background_enrichment()
            except Exception:
                logger.exception("Could not start image enrichment")
        finished = datetime.now(timezone.utc).isoformat()
        _sync_status.update({
            "running": False,
            "last_finished_at": finished,
            "last_success_at": finished if successful_feeds else _sync_status.get("last_success_at"),
            "added": total_added,
            "checked": total_checked,
            "successful_feeds": successful_feeds,
            "total_feeds": len(feeds) + 1 + (1 if settings.NEWSDATA_API_KEY else 0),
            "provider_status": __import__("app.global_news_service", fromlist=["provider_status"]).provider_status(),
            "errors": errors,
            "message": f"Checked {successful_feeds}/{len(feeds) + 1 + (1 if settings.NEWSDATA_API_KEY else 0)} sources; added {total_added} new stories.",
        })
        return {"status": "ok" if successful_feeds else "failed", **_sync_status}
    finally:
        _sync_status["running"] = False
        _sync_lock.release()


def _scheduler_loop():
    # First collection on startup, then check every 20 minutes.
    sync_all_feeds()
    while not _stop_scheduler.wait(20 * 60):
        sync_all_feeds()


def start_scheduler():
    global _scheduler_thread
    if settings.DISABLE_SCHEDULER:
        logger.info("RSS scheduler disabled by DISABLE_SCHEDULER")
        return
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _stop_scheduler.clear()
    _scheduler_thread = threading.Thread(target=_scheduler_loop, name="daily-archive-rss", daemon=True)
    _scheduler_thread.start()


def stop_scheduler():
    _stop_scheduler.set()


def get_sync_status() -> dict:
    return dict(_sync_status)
