"""Small, dependency-free helpers shared by ingestion, event grouping and recommendations.

Everything here is pure (no I/O, no database) so it is cheap to unit-test.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# --------------------------------------------------------------------------- HTML


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if value:
            self.parts.append(value)


def clean_html(value: str) -> str:
    """Strip markup, collapse whitespace. Never raises."""
    parser = _TextExtractor()
    try:
        parser.feed(value or "")
        text = " ".join(parser.parts)
    except Exception:  # pragma: no cover - HTMLParser is very tolerant
        text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------- URLs

_TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src", "ref_url",
    "cmpid", "cmp", "ocid", "ito", "taid", "spm", "source", "src", "referrer", "partner", "rss", "rssfeed",
    "xtor", "at_medium", "at_campaign", "at_custom1", "at_custom2", "at_custom3", "at_custom4",
    "smid", "smtyp", "ncid", "sr_share", "cid", "ns_mchannel", "ns_source", "ns_campaign", "ns_linkname",
    "ns_fee", "intcmp", "cmpid_", "mod", "mkt_tok", "_ga", "yclid", "twclid", "wt.mc_id",
}
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu", "or", "ne", "go", "gob", "nic", "mil"}


def is_http_url(url: str) -> bool:
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return False
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def canonical_url(url: str) -> str:
    """Display/storage form: tracking parameters and fragments removed, otherwise untouched."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return (url or "").strip()
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def url_key(url: str) -> str:
    """Identity form used for duplicate detection.

    Scheme, `www.`, fragment, tracking parameters, trailing slash, default ports and
    host case are ignored; remaining query parameters are order-independent.
    """
    try:
        parts = urlsplit(canonical_url(url))
    except ValueError:
        return (url or "").strip().lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m.") and host.count(".") >= 2:   # mobile sub-domain of the same site
        host = host[2:]
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1:
        path = path.rstrip("/")
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return f"{host}{path}" + (f"?{query}" if query else "")


def host_of(url: str) -> str:
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def registered_domain(host_or_url: str) -> str:
    """bbc.co.uk for news.bbc.co.uk; theguardian.com for www.theguardian.com."""
    host = host_of(host_or_url) if "/" in host_or_url or ":" in host_or_url else (host_or_url or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    labels = [p for p in host.split(".") if p]
    if len(labels) <= 2:
        return ".".join(labels)
    if len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


# --------------------------------------------------------------------------- headlines

_SUFFIX = re.compile(r"\s+[-–—|·•]\s+([^-–—|·•]{2,45})$")
_STOP = set("""a an the and or but if then than this that these those is are was were be been being to of in on at by for from with
without into over after before as it its their his her they them he she we you your our will would could should may might can has have
had do does did not no nor so very more most less about across against between during through up down out off again here there when
where why how what which who whom says said say new latest update updates report reports amid over""".split())


def strip_publisher_suffix(title: str) -> str:
    """Google News (and some feeds) append ' - Publisher'; remove one short trailing segment."""
    title = (title or "").strip()
    m = _SUFFIX.search(title)
    if m and len(m.group(1).split()) <= 6 and len(title) - len(m.group(0)) >= 12:
        return title[: m.start()].rstrip()
    return title


def headline_key(title: str) -> str:
    """Stable normalised headline: case, accents, punctuation and publisher suffix are ignored."""
    title = strip_publisher_suffix(unicodedata.normalize("NFKC", title or ""))
    return re.sub(r"[\W_]+", " ", title.lower()).strip()[:300]


def _stem(token: str) -> str:
    if len(token) > 6 and token.endswith("ing"):
        token = token[:-3]
    elif len(token) > 5 and token.endswith("ed"):
        token = token[:-2]
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is", "ics")):
        return token[:-1]
    return token


def headline_tokens(title: str) -> list[str]:
    """Informative tokens (stop-words dropped, light stemming) for similarity comparisons."""
    key = headline_key(title).replace("'", " ")
    return [_stem(t) for t in key.split() if (len(t) > 2 or t.isdigit()) and t not in _STOP]


def jaccard(a: set[str] | frozenset[str], b: set[str] | frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def headline_similarity(a: str, b: str) -> float:
    """0..1 token-set similarity: max of Jaccard and (damped) containment, so a short headline
    contained in a longer one still scores high without letting 1-2 shared words match."""
    ta, tb = set(headline_tokens(a)), set(headline_tokens(b))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    contain = inter / min(len(ta), len(tb)) if min(len(ta), len(tb)) >= 4 else 0.0
    return max(jaccard(ta, tb), contain * 0.9)


# --------------------------------------------------------------------------- dates

_FORMATS = ("%Y%m%dT%H%M%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
            "%a, %d %b %Y %H:%M:%S", "%d %b %Y %H:%M:%S", "%d/%m/%Y %H:%M:%S")


def parse_datetime(raw: str | None) -> datetime | None:
    """Parse the date formats seen in RSS/Atom/GDELT/NewsData into an aware UTC datetime.

    Values without a time zone are interpreted as UTC (documented limitation: some small
    publishers emit local time without an offset). Returns None when unparseable.
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    dt: datetime | None = None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            dt = None
    if dt is None:
        for fmt in _FORMATS:
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return utc_iso(now_utc())


def age_hours(iso: str, now: datetime | None = None) -> float:
    dt = parse_datetime(iso)
    if dt is None:
        return 24.0 * 365
    return max(0.0, ((now or now_utc()) - dt).total_seconds() / 3600.0)


def hours_ago_iso(hours: float) -> str:
    return utc_iso(now_utc() - timedelta(hours=hours))


# --------------------------------------------------------------------------- article-type cues

_OPINION_URL = re.compile(r"/(opinion|opinions|commentisfree|comment|editorial|editorials|columns?|viewpoint|perspectives?)(/|$)", re.I)
_ANALYSIS_URL = re.compile(r"/(analysis|explainers?|explained|in-depth|long-reads?|features?)(/|$)", re.I)
_OPINION_HEAD = re.compile(r"^\s*(opinion|editorial|comment|column|view|letters?)\s*[:|\-–—]", re.I)
_ANALYSIS_HEAD = re.compile(r"^\s*(analysis|explainer|explained|what we know|why|how)\b\s*[:|\-–—]?", re.I)
_SPECULATIVE = re.compile(
    r"\b(reportedly|allegedly|rumou?rs?|rumou?red|speculation|speculat\w+|sources? (say|said)|unconfirmed|"
    r"could|might|poised to|expected to|set to|likely to|tipped to|eyeing|considering|weighs?|weighing|"
    r"bracing for|predict\w*)\b|(?-i:\bmay\b)", re.I)


def classify_article_type(headline: str, url: str = "") -> str:
    """Conservative heuristic label: report | analysis | opinion | speculative.

    It reads only the headline and URL path cues; it is NOT fact-checking. 'report' is the
    default and means "no analysis/opinion/hedging cue was found in the headline or URL".
    """
    path = urlsplit(url or "").path
    head = headline or ""
    if _OPINION_URL.search(path) or _OPINION_HEAD.search(head):
        return "opinion"
    if _ANALYSIS_URL.search(path) or _ANALYSIS_HEAD.search(head):
        return "analysis"
    if _SPECULATIVE.search(head):
        return "speculative"
    return "report"
