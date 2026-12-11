"""Hardened RSS / Atom parsing and feed fetching."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit

from ..config import settings
from ..http_client import FetchError, PoliteHttp, http as default_http
from ..text_utils import clean_html


class FeedParseError(Exception):
    pass


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower()


def child_text(element, names):
    wanted = {name.lower() for name in names}
    for child in list(element):
        if local_name(child.tag) in wanted:
            if child.text and child.text.strip():
                return child.text.strip()
            if len(child):   # Atom content may contain nested XHTML
                return ET.tostring(child, encoding="unicode", method="html")
    return ""


_CTRL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BARE_AMP = re.compile(rb"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")


def _safe_root(xml_bytes: bytes):
    if not xml_bytes or not xml_bytes.strip():
        raise FeedParseError("empty response")
    if len(xml_bytes) > settings.RSS_MAX_BYTES:
        raise FeedParseError("feed too large")
    head = xml_bytes[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        raise FeedParseError("received an HTML page instead of a feed (blocked, moved or login wall)")
    # Entity declarations enable "billion laughs" expansion attacks; legitimate news feeds do not need them.
    if b"<!entity" in xml_bytes[:50000].lower():
        raise FeedParseError("XML entity declarations are not allowed")
    try:
        return ET.fromstring(xml_bytes)
    except ET.ParseError as first:
        repaired = _BARE_AMP.sub(b"&amp;", _CTRL.sub(b"", xml_bytes))
        try:
            return ET.fromstring(repaired)
        except ET.ParseError:
            raise FeedParseError(f"malformed XML: {first}") from first


def parse_feed_ex(xml_bytes: bytes, feed_url: str = "") -> tuple[list[dict], dict]:
    """Return (entries, feed_meta). feed_meta has `language` as declared by the publisher, if any."""
    root = _safe_root(xml_bytes)
    meta = {"language": "", "title": ""}
    for node in root.iter():
        name = local_name(node.tag)
        if name == "language" and node.text and not meta["language"]:
            meta["language"] = node.text.strip()
        if name == "title" and node.text and not meta["title"]:
            meta["title"] = node.text.strip()
        if meta["language"] and meta["title"]:
            break
    xml_lang = root.attrib.get("{http://www.w3.org/XML/1998/namespace}lang", "")
    if xml_lang and not meta["language"]:
        meta["language"] = xml_lang
    nodes = [n for n in root.iter() if local_name(n.tag) in {"item", "entry"}]
    if not nodes and local_name(root.tag) not in {"rss", "feed", "rdf"}:
        raise FeedParseError(f"not an RSS/Atom feed (root element <{local_name(root.tag)}>)")
    return [e for e in (_parse_entry(n, feed_url) for n in nodes) if e is not None], meta


def parse_feed(xml_bytes: bytes, feed_url: str = "") -> list[dict]:
    """Backward-compatible: entries only."""
    return parse_feed_ex(xml_bytes, feed_url)[0]


def _parse_entry(entry, feed_url: str) -> dict | None:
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
    published = child_text(entry, ["pubdate", "published", "date", "issued", "created"])
    updated = child_text(entry, ["updated", "modified"])
    date_basis = "published"
    if not published and updated:
        published, date_basis = updated, "updated"
    image_candidates: list[tuple[int, str]] = []
    is_video = False
    for node in entry.iter():
        tag = local_name(node.tag)
        url = node.attrib.get("url") or node.attrib.get("href")
        media_type = (node.attrib.get("type") or "").lower()
        medium = (node.attrib.get("medium") or "").lower()
        try:
            width = int(node.attrib.get("width") or 0)
        except (TypeError, ValueError):
            width = 0
        if not url or tag == "source":
            continue
        if media_type.startswith("video/") or medium == "video":
            is_video = True
        elif media_type.startswith("image/") or medium == "image" or tag in {"thumbnail", "enclosure"}:
            image_candidates.append((width, url))
    if summary:
        for match in re.finditer(r"<img\b[^>]*>", summary, re.IGNORECASE):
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
                        wm = re.search(r"(\d+)w$", bits[1]) if len(bits) > 1 else None
                        image_candidates.append((int(wm.group(1)) if wm else 0, bits[0]))
    image = max(image_candidates, key=lambda item: item[0])[1] if image_candidates else ""
    if image:
        image = urljoin(feed_url or link, image.strip())
        if urlsplit(image).scheme not in {"http", "https"}:
            image = ""
    source, source_url = "", ""
    for child in list(entry):
        if local_name(child.tag) == "source":
            source = clean_html(child.text or "")
            source_url = child.attrib.get("url", "")
            break
    lang = entry.attrib.get("{http://www.w3.org/XML/1998/namespace}lang", "")
    return {"title": title, "link": link, "summary": summary, "published": published, "updated": updated,
            "date_basis": date_basis, "image": image, "is_video": is_video, "source": source,
            "source_url": source_url, "language": lang}


def fetch_feed(feed: dict, *, client: PoliteHttp | None = None, provider_key: str | None = None,
               min_interval: float | None = None, stop=None) -> tuple[list[dict], dict, dict]:
    """GET + parse one feed. Returns (entries, feed_meta, fetch_info). Raises FetchError / FeedParseError."""
    client = client or default_http
    host = (urlsplit(feed["url"]).hostname or "").lower()
    result = client.get(
        feed["url"], key=provider_key or f"host:{host}",
        min_interval=settings.RSS_MIN_HOST_INTERVAL_SECONDS if min_interval is None else min_interval,
        timeout=settings.RSS_TIMEOUT_SECONDS, max_retries=1, backoff_base=2.0, stop=stop,
        headers={"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5"})
    entries, meta = parse_feed_ex(result.content, result.final_url or feed["url"])
    return entries, meta, {"status": result.status, "attempts": result.attempts, "final_url": result.final_url}
