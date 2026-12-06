"""Publisher-page metadata and a detailed, attributed summary helper.

The app stores publisher headlines/excerpts and an AI-written summary. It does
not republish the publisher's full copyrighted article text.
"""
from __future__ import annotations

import re
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup


def _valid_http_url(value: str, base_url: str) -> str:
    if not value:
        return ""
    value = urljoin(base_url, value.strip())
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return ""
    if value.lower().startswith(("data:", "javascript:")):
        return ""
    return value



def _assert_public_host(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("Invalid publisher URL")
    host = parts.hostname
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, None)]
        except OSError as exc:
            raise ValueError("Publisher host could not be resolved") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Publisher URL does not resolve to a public host")


def image_url_is_usable(url: str) -> bool:
    """Reject dead/non-image metadata while validating every redirect host."""
    current = url
    try:
        for _ in range(4):
            _assert_public_host(current)
            response = requests.get(
                current, headers={"User-Agent": "Mozilla/5.0 TheDailyArchive/1.0", "Range": "bytes=0-1023"},
                timeout=8, stream=True, allow_redirects=False,
            )
            if response.is_redirect or response.is_permanent_redirect:
                target = _valid_http_url(response.headers.get("Location", ""), current)
                response.close()
                if not target:
                    return False
                current = target
                continue
            content_type = response.headers.get("Content-Type", "").lower()
            ok = response.status_code in (200, 206) and content_type.startswith("image/")
            response.close()
            return ok
        return False
    except Exception:
        return False


def extract_publisher_page(url: str) -> dict:
    _assert_public_host(url)
    response = requests.get(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/125 Safari/537.36 TheDailyArchive/0.3",
            "Accept": "text/html,application/xhtml+xml",
        },
        timeout=18,
        allow_redirects=False,
    )
    if response.is_redirect or response.is_permanent_redirect:
        target = _valid_http_url(response.headers.get("Location", ""), url)
        _assert_public_host(target)
        response = requests.get(
            target,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/125 Safari/537.36 TheDailyArchive/0.3", "Accept": "text/html,application/xhtml+xml"},
            timeout=18,
            allow_redirects=False,
        )
    response.raise_for_status()
    if "text/html" not in response.headers.get("Content-Type", "text/html").lower():
        raise ValueError("Publisher URL did not return an HTML article page")

    _assert_public_host(response.url)
    soup = BeautifulSoup(response.text, "html.parser")
    image = ""
    image_candidates = []
    for key, attr in (("property", "og:image"), ("name", "twitter:image"), ("itemprop", "image")):
        tag = soup.find("meta", attrs={key: attr})
        if tag and tag.get("content"):
            image_candidates.append(tag.get("content"))
    for tag in soup.find_all("link", rel=lambda value: value and "image_src" in value, limit=3):
        if tag.get("href"):
            image_candidates.append(tag.get("href"))
    for tag in soup.find_all("img", limit=30):
        width = tag.get("width")
        try:
            width = int(re.sub(r"[^0-9]", "", str(width))) if width else 0
        except ValueError:
            width = 0
        srcset = tag.get("srcset", "")
        if srcset:
            options = []
            for item in srcset.split(","):
                bits = item.strip().split()
                if bits:
                    descriptor = bits[1] if len(bits) > 1 else "1x"
                    score = int(descriptor[:-1]) if descriptor.endswith("w") and descriptor[:-1].isdigit() else 0
                    options.append((score, bits[0]))
            if options:
                image_candidates.append(max(options)[1])
        if width >= 400 or not width:
            image_candidates.extend([tag.get("data-src", ""), tag.get("data-lazy-src", ""), tag.get("src", "")])
    for candidate in image_candidates[:8]:
        candidate = _valid_http_url(candidate, response.url)
        if candidate and not re.search(r"(logo|icon|avatar|pixel|tracker|1x1)", candidate, re.I):
            if image_url_is_usable(candidate):
                image = candidate
                break

    # Prefer the publisher's article/main region; fall back to the document body.
    for node in soup.select("script, style, nav, aside, footer, header, form, noscript, svg"):
        node.decompose()
    container = soup.find("article") or soup.find("main") or soup.body or soup
    paragraphs = []
    for p in container.find_all(["p", "h2", "h3"]):
        text = " ".join(p.stripped_strings)
        if len(text) >= 45 and text not in paragraphs:
            paragraphs.append(text)
    extracted = "\n\n".join(paragraphs)
    # Limit the text sent to the local model; do not store the full publisher text.
    return {
        "image_url": image,
        "article_text": extracted[:24000],
        "page_title": (soup.title.get_text(" ", strip=True) if soup.title else "")[:300],
        "final_url": response.url,
    }


def find_commons_image(headline: str) -> dict:
    """Find a plausibly related, openly licensed fallback image on Wikimedia Commons.

    This is a last resort after RSS media and publisher Open Graph metadata. It
    deliberately returns no image when the result title is not relevant enough.
    """
    from html import unescape
    from urllib.parse import quote

    words = {w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", headline or "")}
    stop = {"the", "and", "for", "with", "from", "after", "before", "over", "under", "into", "says", "new", "live", "news", "what", "how"}
    words -= stop
    if not words:
        return {"image_url": "", "credit": ""}
    query = " ".join(sorted(words)[:8])
    response = requests.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
            "gsrlimit": 12, "prop": "imageinfo",
            "iiprop": "url|extmetadata", "iiurlwidth": 1400,
        },
        headers={"User-Agent": "TheDailyArchive/1.0 (personal news reader; image attribution enabled)"},
        timeout=12,
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    ranked = []
    for page in pages.values():
        title = page.get("title", "")
        title_words = {w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", title)} - stop
        overlap = words & title_words
        score = len(overlap) / max(1, min(len(words), 5))
        if len(overlap) < 2 and score < 0.35:
            continue
        if re.search(r"(logo|icon|flag|map|diagram|coat of arms|poster)", title, re.I):
            continue
        info = (page.get("imageinfo") or [{}])[0]
        image_url = info.get("thumburl") or info.get("url", "")
        if not image_url.startswith("https://"):
            continue
        meta = info.get("extmetadata", {})
        artist = meta.get("Artist", {}).get("value", "")
        license_name = meta.get("LicenseShortName", {}).get("value", "")
        artist = re.sub(r"<[^>]+>", " ", unescape(artist)).strip()
        credit = " · ".join(x for x in (artist[:180], license_name[:80], "Wikimedia Commons") if x)
        ranked.append((score, image_url, credit))
    if not ranked:
        return {"image_url": "", "credit": ""}
    ranked.sort(reverse=True)
    return {"image_url": ranked[0][1], "credit": ranked[0][2]}
