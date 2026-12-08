"""Per-article image enrichment, validation and de-duplication.

Order of preference for every article (each candidate is validated):
    1. the RSS/publisher-provided image stored on the article
    2. the publisher page's Open Graph / Twitter / JSON-LD image
    3. a relevance-checked Wikimedia Commons image (openly licensed, attributed)
    4. nothing -> the frontend draws a typographic editorial placeholder

An image is rejected when it is a site logo / default share image, is not a real
image, is too small, cannot be fetched, or is already used by an *unrelated*
story. Rejected URLs are kept in the database for auditing but never served.
"""
from __future__ import annotations

import json
import logging
import re
import struct
import threading
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from sqlalchemy import or_
from sqlalchemy.orm import Session

from . import cache_service
from .article_enrichment import _assert_public_host, _valid_http_url, find_commons_image
from .config import settings
from .conversation_memory import now_iso
from .database import SessionLocal
from .models import Article, ImageBlock
from .retrieval import stems

logger = logging.getLogger("daily_archive.images")

BAD_STATUSES = {"invalid", "missing", "duplicate"}
GENERIC_RE = re.compile(
    r"(logo|favicon|sprite|placeholder|blank\.|spacer|1x1|pixel|tracker|avatar|/icons?/|apple-touch|"
    r"social[-_]?(?:share|default)|/[^/?]*(?:default|fallback|generic)[^/?]*\.(?:jpe?g|png|webp|gif)(?:$|\?)|"
    r"news\.google\.com/(?!api/attachments)|gstatic\.com/news|\.svg(?:$|\?)|\.ico(?:$|\?))", re.I)
ALLOWED_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif", "image/avif")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) TheDailyArchive/0.5", "Accept": "image/*,*/*;q=0.5"}

_blocked: set[str] = set()
_worker_lock = threading.Lock()


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------
def image_key(url: str) -> str:
    """Identity of an image independent of its size variant / query string."""
    parts = urlsplit((url or "").strip().lower())
    path = re.sub(r"/(?:\d{2,4}x\d{2,4}|\d{2,4}x?n?)(?=/)", "/{size}", parts.path)
    path = re.sub(r"\.(?:webp|avif)$", "", path)
    return f"{parts.netloc}{path}"


def is_generic_url(url: str) -> bool:
    return bool(GENERIC_RE.search(url or ""))


def upgrade_url(url: str) -> str:
    """Request a larger rendition where the publisher's CDN documents it (BBC ichef)."""
    if "ichef.bbci.co.uk" not in url:
        return url
    upgraded = re.sub(r"/ace/(standard|ws)/\d{2,4}/", r"/ace/\1/976/", url)
    upgraded = re.sub(r"/images/ic/\d{2,4}x\d{2,4}/", "/images/ic/976x549/", upgraded)
    return upgraded


def load_blocklist(db: Session) -> set[str]:
    global _blocked
    _blocked = {row.image_key for row in db.query(ImageBlock).all()}
    return _blocked


def effective_image_url(a: Article) -> str:
    """The image the API serves: never a rejected, generic or blocklisted one."""
    url = a.image_url or ""
    if not url or (a.image_status or "unchecked") in BAD_STATUSES:
        return ""
    if is_generic_url(url) or image_key(url) in _blocked:
        return ""
    return url


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
@dataclass
class ImageCheck:
    ok: bool
    reason: str = ""
    transient: bool = False
    final_url: str = ""
    width: int | None = None
    height: int | None = None
    content_type: str = ""


def sniff_image(head: bytes) -> tuple[str, int | None, int | None]:
    """Detect format and dimensions from the first bytes (no Pillow required)."""
    if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
        w, h = struct.unpack(">II", head[16:24])
        return "png", w, h
    if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
        w, h = struct.unpack("<HH", head[6:10])
        return "gif", w, h
    if head[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(head):
            if head[i] != 0xFF:
                i += 1
                continue
            marker = head[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg = struct.unpack(">H", head[i + 2:i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", head[i + 5:i + 9])
                return "jpeg", w, h
            i += 2 + seg
        return "jpeg", None, None
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and len(head) >= 30:
        chunk = head[12:16]
        if chunk == b"VP8 ":
            return "webp", struct.unpack("<H", head[26:28])[0] & 0x3FFF, struct.unpack("<H", head[28:30])[0] & 0x3FFF
        if chunk == b"VP8L":
            bits = struct.unpack("<I", head[21:25])[0]
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            return "webp", 1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little")
        return "webp", None, None
    if head[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif", None, None
    return "", None, None


def validate_image(url: str) -> ImageCheck:
    """Fetch the first 64 KB and verify it is a real, large-enough raster image.

    Every redirect hop is re-checked against private-network ranges (SSRF guard).
    Timeouts and connection errors are 'transient': the image is retried later
    rather than being judged broken.
    """
    current = url
    try:
        for _ in range(4):
            _assert_public_host(current)
            response = requests.get(current, headers=UA, timeout=(4, 6), stream=True, allow_redirects=False)
            if response.is_redirect or response.is_permanent_redirect:
                target = _valid_http_url(response.headers.get("Location", ""), current)
                response.close()
                if not target:
                    return ImageCheck(False, "bad_redirect")
                current = target
                continue
            if response.status_code not in (200, 206):
                response.close()
                transient = response.status_code in (408, 429) or response.status_code >= 500
                return ImageCheck(False, f"http_{response.status_code}", transient=transient)
            ctype = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            length = response.headers.get("Content-Length", "")
            head = b""
            for chunk in response.iter_content(8192):
                head += chunk
                if len(head) >= 65536:
                    break
            response.close()
            if length.isdigit() and int(length) < 1500:
                return ImageCheck(False, "too_small_file", content_type=ctype)
            fmt, w, h = sniff_image(head)
            if not fmt or (ctype and not ctype.startswith(ALLOWED_TYPES) and ctype != "application/octet-stream"):
                return ImageCheck(False, "unsupported_format", content_type=ctype)
            if w is not None and w < settings.IMAGE_MIN_WIDTH:
                return ImageCheck(False, "too_small", final_url=current, width=w, height=h, content_type=ctype)
            if w and h and (w / max(h, 1) > 4 or h / max(w, 1) > 3):
                return ImageCheck(False, "banner_aspect", final_url=current, width=w, height=h, content_type=ctype)
            return ImageCheck(True, "ok", final_url=current, width=w, height=h, content_type=ctype)
        return ImageCheck(False, "too_many_redirects")
    except (requests.Timeout, requests.ConnectionError):
        return ImageCheck(False, "unreachable", transient=True)
    except ValueError as exc:
        return ImageCheck(False, f"blocked:{str(exc)[:40]}")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Image validation error for %s: %s", url, exc)
        return ImageCheck(False, "error", transient=True)


# ---------------------------------------------------------------------------
# Candidate discovery
# ---------------------------------------------------------------------------
def publisher_image_candidates(page_url: str) -> list[str]:
    """Open Graph / Twitter / JSON-LD images from the article's own page (no body <img> guessing)."""
    if not page_url or urlsplit(page_url).netloc.endswith("news.google.com"):
        return []  # aggregator redirect pages only expose Google's generic card
    _assert_public_host(page_url)
    response = requests.get(page_url, headers={**UA, "Accept": "text/html,application/xhtml+xml"}, timeout=(4, 10),
                            allow_redirects=False)
    if response.is_redirect or response.is_permanent_redirect:
        target = _valid_http_url(response.headers.get("Location", ""), page_url)
        _assert_public_host(target)
        response = requests.get(target, headers={**UA, "Accept": "text/html"}, timeout=(4, 10), allow_redirects=False)
    response.raise_for_status()
    base = response.url
    soup = BeautifulSoup(response.text[:600_000], "html.parser")
    found: list[str] = []
    for key, attr in (("property", "og:image"), ("property", "og:image:secure_url"), ("name", "twitter:image"),
                      ("name", "twitter:image:src"), ("itemprop", "image")):
        for tag in soup.find_all("meta", attrs={key: attr}, limit=2):
            if tag.get("content"):
                found.append(tag["content"])
    for tag in soup.find_all("link", rel=lambda v: v and "image_src" in v, limit=2):
        if tag.get("href"):
            found.append(tag["href"])
    for script in soup.find_all("script", type="application/ld+json", limit=4):
        try:
            data = json.loads(script.string or "")
        except (ValueError, TypeError):
            continue
        for node in (data if isinstance(data, list) else [data]):
            image = node.get("image") if isinstance(node, dict) else None
            for item in (image if isinstance(image, list) else [image]):
                if isinstance(item, str):
                    found.append(item)
                elif isinstance(item, dict) and item.get("url"):
                    found.append(item["url"])
    out = []
    for candidate in found:
        resolved = _valid_http_url(candidate, base)
        if resolved and resolved not in out:
            out.append(resolved)
    return out[:5]


# ---------------------------------------------------------------------------
# Assignment
# ---------------------------------------------------------------------------
def headline_similarity(a: str, b: str) -> float:
    sa, sb = set(stems(a, True)), set(stems(b, True))
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def usage_map(db: Session) -> dict[str, list[tuple[int, str]]]:
    """image_key -> [(article_id, headline)] for every article with a servable image."""
    usage: dict[str, list[tuple[int, str]]] = {}
    rows = db.query(Article.id, Article.headline, Article.image_url, Article.image_status).filter(
        Article.is_demo.is_(False), Article.image_url != "").all()
    for aid, headline, url, status in rows:
        if (status or "unchecked") in BAD_STATUSES:
            continue
        usage.setdefault(image_key(url), []).append((aid, headline))
    return usage


def _reused_by_unrelated(key: str, article: Article, usage) -> bool:
    others = [(i, h) for i, h in usage.get(key, []) if i != article.id]
    if not others:
        return False
    if len(others) + 1 > settings.IMAGE_MAX_REUSE:
        return True
    return any(headline_similarity(article.headline, h) < 0.25 for _, h in others)


def _evaluate(url: str, article: Article, usage) -> tuple[ImageCheck, str]:
    """Return (check, final_url). A rejected image carries the reason in check.reason."""
    if is_generic_url(url):
        return ImageCheck(False, "generic"), url
    key = image_key(url)
    if key in _blocked:
        return ImageCheck(False, "blocklisted"), url
    if _reused_by_unrelated(key, article, usage):
        return ImageCheck(False, "reused_by_unrelated_story"), url
    bigger = upgrade_url(url)
    if bigger != url:
        check = validate_image(bigger)
        if check.ok:
            return check, bigger
    check = validate_image(url)
    return check, url


def _commit_image(db: Session, article: Article, url: str, source: str, credit: str, usage) -> None:
    article.image_url = url[:1000]
    article.image_source = source
    article.image_credit = credit[:300]
    article.image_status = "valid"
    article.image_checked_at = now_iso()
    article.image_attempts = 0
    usage.setdefault(image_key(url), []).append((article.id, article.headline))
    db.commit()
    cache_service.invalidate_article(article.id, bump=False)


def enrich_article_image(db: Session, article: Article, usage: dict | None = None, force: bool = False) -> dict:
    """Find and store a validated, article-specific image. Returns a small result dict."""
    usage = usage if usage is not None else usage_map(db)
    if not force and article.image_url and article.image_status == "valid" and not is_generic_url(article.image_url) \
            and image_key(article.image_url) not in _blocked:
        return {"found": True, "provider": article.image_source or "stored", "image_url": article.image_url,
                "credit": article.image_credit}
    # Never let an article "reuse" its own previously stored URL as evidence of duplication.
    if article.image_url:
        key = image_key(article.image_url)
        usage[key] = [(i, h) for i, h in usage.get(key, []) if i != article.id]
    transient = False
    tried: list[str] = []

    # 1) image supplied with the feed
    if article.image_url:
        check, final = _evaluate(article.image_url, article, usage)
        tried.append(f"feed:{check.reason}")
        if check.ok:
            _commit_image(db, article, final, article.image_source or "rss_media",
                          article.image_credit or f"Image: {article.source_name}", usage)
            return {"found": True, "provider": "rss_media", "image_url": final, "credit": article.image_credit}
        transient = transient or check.transient

    # 2) the publisher page's own metadata image
    try:
        for candidate in publisher_image_candidates(article.source_url):
            check, final = _evaluate(candidate, article, usage)
            tried.append(f"publisher:{check.reason}")
            if check.ok:
                _commit_image(db, article, final, "publisher_og", f"Image: {article.source_name}", usage)
                return {"found": True, "provider": "publisher", "image_url": final, "credit": article.image_credit}
            transient = transient or check.transient
    except Exception as exc:
        tried.append(f"publisher_page:{str(exc)[:50]}")
        transient = transient or isinstance(exc, (requests.Timeout, requests.ConnectionError))

    # 3) openly licensed, relevance-checked fallback
    if settings.IMAGE_COMMONS_FALLBACK:
        try:
            fallback = find_commons_image(article.headline)
            if fallback.get("image_url"):
                check, final = _evaluate(fallback["image_url"], article, usage)
                tried.append(f"commons:{check.reason}")
                if check.ok:
                    _commit_image(db, article, final, "wikimedia_commons", fallback.get("credit") or "Wikimedia Commons", usage)
                    return {"found": True, "provider": "wikimedia_commons", "image_url": final, "credit": article.image_credit}
        except Exception as exc:
            tried.append(f"commons_error:{str(exc)[:40]}")
            transient = True

    # 4) nothing relevant: record why; the UI shows an editorial placeholder.
    had_image = bool(article.image_url)
    article.image_status = "unchecked" if transient else ("invalid" if had_image else "missing")
    article.image_checked_at = now_iso()
    article.image_attempts = (article.image_attempts or 0) + 1
    db.commit()
    cache_service.invalidate_article(article.id, bump=False)
    return {"found": False, "provider": "none", "image_url": "", "credit": "", "tried": tried}


def audit_duplicate_images(db: Session) -> dict:
    """Detect one image shared by unrelated stories (site defaults, logos) and stop serving it.

    Identical image URLs are *not* a problem when the stories are the same event
    (small, similar headlines). Otherwise the image key is blocklisted and the
    affected articles are reset so enrichment can find a story-specific image.
    """
    groups = usage_map(db)
    newly_blocked, reset = 0, 0
    for key, members in groups.items():
        if len(members) < 2 or key in _blocked:
            continue
        unrelated = len(members) > settings.IMAGE_MAX_REUSE or any(
            headline_similarity(a[1], b[1]) < 0.25 for i, a in enumerate(members) for b in members[i + 1:])
        if not unrelated:
            continue
        db.add(ImageBlock(image_key=key[:1000], reason=f"shared by {len(members)} unrelated stories", created_at=now_iso()))
        _blocked.add(key)
        newly_blocked += 1
        ids = [m[0] for m in members]
        for article in db.query(Article).filter(Article.id.in_(ids)).all():
            article.image_status = "duplicate"
            article.image_attempts = 0
            reset += 1
    # Generic URLs already stored (logos, defaults) are reset the same way.
    for article in db.query(Article).filter(Article.is_demo.is_(False), Article.image_url != "",
                                            Article.image_status.notin_(list(BAD_STATUSES))).all():
        if is_generic_url(article.image_url):
            article.image_status = "invalid"
            reset += 1
    db.commit()
    return {"blocked_keys": newly_blocked, "articles_reset": reset, "total_blocked": len(_blocked)}


def _needs_work(db: Session, limit: int) -> list[Article]:
    """Articles whose visible image is missing, rejected, or not yet validated."""
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=settings.IMAGE_RETRY_HOURS)).isoformat()
    q = db.query(Article).filter(Article.is_demo.is_(False)).filter(or_(
        Article.image_status == "duplicate",
        (Article.image_status == "unchecked"),
        (Article.image_status.in_(("missing", "invalid")) & (Article.image_attempts < 3) & (Article.image_checked_at < cutoff)),
    ))
    # gaps first (readers see them), then not-yet-validated images, newest first
    rows = q.order_by(Article.published_at.desc()).limit(limit * 4).all()
    rows.sort(key=lambda a: (0 if not effective_image_url(a) else 1))
    return rows[:limit]


def enrich_batch(limit: int | None = None) -> dict:
    """Validate/assign images for up to `limit` articles. Safe to call concurrently (single worker)."""
    if not _worker_lock.acquire(blocking=False):
        return {"status": "already_running"}
    db = SessionLocal()
    try:
        load_blocklist(db)
        audit = audit_duplicate_images(db)
        usage = usage_map(db)
        found = checked = 0
        for article in _needs_work(db, limit or settings.IMAGE_ENRICH_BATCH):
            checked += 1
            try:
                if enrich_article_image(db, article, usage)["found"]:
                    found += 1
            except Exception:
                db.rollback()
                logger.exception("Image enrichment failed for article %s", article.id)
        return {"status": "ok", "checked": checked, "found": found, **audit}
    finally:
        db.close()
        _worker_lock.release()


def kick_background_enrichment() -> None:
    """Run one enrichment batch in a daemon thread (called after each feed sync)."""
    if settings.DISABLE_SCHEDULER:
        return
    threading.Thread(target=enrich_batch, name="daily-archive-images", daemon=True).start()
