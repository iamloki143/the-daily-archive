"""Relevance-ranked archive search (SQLite FTS5, with a LIKE fallback).

Why this exists: `/api/search` used to be a substring `LIKE` ordered by date, so a story that merely
mentioned a word once outranked the story about it, plural/singular variants missed, and different
wordings of one subject ("Vandalur Zoo tiger" vs "Arignar Anna Zoological Park") never met.

How it works
  * `article_fts` is an *external-content* FTS5 index over `articles` (headline, subheading, content,
    source_name) kept in sync by triggers, so ingestion code needs no changes. It uses the Porter
    stemmer ("fossils" finds "fossil").
  * A query is tried strictly first (every word must appear). Only if that finds too little is it
    relaxed to "any word", and alias phrases are added from the entity registry (topics.py) and the
    SEARCH_SYNONYMS table below. The mode that produced the results is returned, never hidden.
  * Candidates are ranked by weighted BM25 (headline > summary > body) plus a small recency boost.
  * Everything is additive: no article row is touched; the index can be dropped and rebuilt at any time.

Limits (documented honestly): this is lexical search plus curated aliases, not embeddings. Two
stories that share no words and no known alias will not be linked.
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from .models import Article
from .text_utils import parse_datetime
from .topics import ENTITIES, detect_entities

logger = logging.getLogger("daily_archive.search")

FTS_TABLE = "article_fts"
BM25_WEIGHTS = (10.0, 4.0, 1.0, 2.0)          # headline, subheading, content, source_name
RECENCY_MAX, RECENCY_HALF_LIFE_DAYS = 0.25, 10.0   # multiplier up to 1.25x for brand-new stories
CANDIDATES = 500                                # ranked candidates fetched before filters/pagination
STRICT_MIN_RESULTS = 3                          # fewer strict hits than this -> relax to "any word"
STOP = set("a an the of in on at to for and or is are was were with by from about what whats who when where why how".split())

# Curated "same subject, different words" groups. Every phrase in a group is an alias of the others.
# Add to this list freely; it is intentionally plain data.
SEARCH_SYNONYMS: list[list[str]] = [
    ["vandalur zoo", "vandalur", "arignar anna zoological park", "aazp"],
    ["chennai tiger", "tiger t37", "vandalur tiger"],
    ["paleontology", "palaeontology", "fossil", "fossils", "dinosaur", "prehistoric"],
    ["hydrothermal vent", "hydrothermal vents", "black smoker", "deep-sea vent"],
    ["man utd", "man united", "manchester united", "mufc"],
    ["artificial intelligence", "machine learning", "generative ai"],
]


# ----------------------------------------------------------------------------------- FTS maintenance
def ensure_fts(connection) -> bool:
    """Create the index, triggers and (when out of date) backfill it. Idempotent; returns availability."""
    try:
        connection.execute(text(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5("
            "headline, subheading, content, source_name, content='articles', content_rowid='id', "
            "tokenize='porter unicode61 remove_diacritics 2')"))
        connection.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS articles_fts_ai AFTER INSERT ON articles BEGIN "
            f"INSERT INTO {FTS_TABLE}(rowid, headline, subheading, content, source_name) "
            "VALUES (new.id, new.headline, new.subheading, new.content, new.source_name); END"))
        connection.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS articles_fts_ad AFTER DELETE ON articles BEGIN "
            f"INSERT INTO {FTS_TABLE}({FTS_TABLE}, rowid, headline, subheading, content, source_name) "
            "VALUES ('delete', old.id, old.headline, old.subheading, old.content, old.source_name); END"))
        connection.execute(text(
            f"CREATE TRIGGER IF NOT EXISTS articles_fts_au AFTER UPDATE OF headline, subheading, content, source_name ON articles BEGIN "
            f"INSERT INTO {FTS_TABLE}({FTS_TABLE}, rowid, headline, subheading, content, source_name) "
            "VALUES ('delete', old.id, old.headline, old.subheading, old.content, old.source_name); "
            f"INSERT INTO {FTS_TABLE}(rowid, headline, subheading, content, source_name) "
            "VALUES (new.id, new.headline, new.subheading, new.content, new.source_name); END"))
        indexed = connection.execute(text(f"SELECT count(*) FROM {FTS_TABLE}_docsize")).scalar() or 0
        total = connection.execute(text("SELECT count(*) FROM articles")).scalar() or 0
        if indexed != total:
            logger.info("Rebuilding search index (%s indexed, %s articles)", indexed, total)
            connection.execute(text(f"INSERT INTO {FTS_TABLE}({FTS_TABLE}) VALUES ('rebuild')"))
        return True
    except Exception as exc:                    # FTS5 missing in this SQLite build, or a non-SQLite database
        logger.warning("Full-text search unavailable, falling back to substring search: %s", exc)
        return False


def fts_available(db: Session) -> bool:
    try:
        db.execute(text(f"SELECT 1 FROM {FTS_TABLE} LIMIT 1"))
        return True
    except Exception:
        db.rollback()
        return False


# ----------------------------------------------------------------------------------- query building
def _words(q: str) -> list[str]:
    return [w for w in re.findall(r"\w+", (q or "").replace("’", "'").lower(), flags=re.UNICODE) if w not in STOP]


def _phrase(p: str) -> str:
    ws = re.findall(r"\w+", p.lower(), flags=re.UNICODE)
    return '"' + " ".join(ws) + '"' if ws else ""


def expansions(q: str) -> list[str]:
    """Alias phrases that share a subject with the query (curated groups + the entity registry)."""
    low = " " + " ".join(re.findall(r"\w+", (q or "").lower(), flags=re.UNICODE)) + " "
    out: list[str] = []
    for group in SEARCH_SYNONYMS:
        if any(f" {' '.join(re.findall(r'\w+', g))} " in low for g in group):
            out += [g for g in group if f" {' '.join(re.findall(r'\w+', g))} " not in low]
    for key in detect_entities(q):
        aliases = ENTITIES.get(key, ([], "", ""))[0]
        out += [a.lstrip("=") for a in aliases if len(a.lstrip("=")) > 3][:6]
        if key not in low:
            out.append(key)
    seen, uniq = set(), []
    for p in out:
        k = p.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq[:10]


def build_match(q: str, mode: str, expand: bool = True) -> tuple[str, list[str]]:
    """FTS5 MATCH expression for `mode` in {'all', 'any'} and the alias phrases it used."""
    words = _words(q)
    if not words:
        return "", []
    terms = [f'"{w}"' for w in words]
    aliases = expansions(q) if expand else []
    alias_terms = [_phrase(a) for a in aliases if _phrase(a)]
    if mode == "all":
        core = "(" + " AND ".join(terms) + ")"
        # an alias may stand in for the whole query ("Vandalur Zoo tiger" == "Arignar Anna Zoological Park")
        return (" OR ".join([core] + alias_terms) if alias_terms and len(words) > 1 else core), aliases
    return " OR ".join(terms + alias_terms), aliases


# ----------------------------------------------------------------------------------- running a search
@dataclass
class SearchResult:
    articles: list[Article]
    total: int
    mode: str                          # all_terms | any_term | substring
    expanded_with: list[str] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    engine: str = "fts5"


def _recency(published_at: str, now: datetime) -> float:
    dt = parse_datetime(published_at)
    if dt is None:
        return 1.0
    days = max(0.0, (now - dt).total_seconds() / 86400)
    return 1.0 + RECENCY_MAX * math.pow(0.5, days / RECENCY_HALF_LIFE_DAYS)


def _ranked_ids(db: Session, match: str) -> list[tuple[int, float]]:
    if not match:
        return []
    try:
        rows = db.execute(text(
            f"SELECT rowid, bm25({FTS_TABLE}, {', '.join(str(w) for w in BM25_WEIGHTS)}) AS s FROM {FTS_TABLE} "
            f"WHERE {FTS_TABLE} MATCH :m ORDER BY s LIMIT :n"), {"m": match, "n": CANDIDATES}).all()
    except Exception as exc:
        db.rollback()
        logger.warning("FTS query failed (%s): %s", match[:80], exc)
        return []
    return [(r[0], -float(r[1])) for r in rows]        # bm25() is negative-better; flip so bigger = better


def _like_filter(q: str):
    term = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return or_(Article.headline.ilike(term, escape="\\"), Article.subheading.ilike(term, escape="\\"),
               Article.content.ilike(term, escape="\\"), Article.category.ilike(term, escape="\\"),
               Article.source_name.ilike(term, escape="\\"))


def apply_source(query, source: str | None):
    if not source:
        return query
    s = "%" + source.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return query.filter(or_(Article.source_name.ilike(s, escape="\\"), Article.publisher_domain.ilike(s, escape="\\")))


def search(db: Session, q: str, filters, *, source: str | None = None, sort: str = "relevance",
           limit: int = 50, offset: int = 0, expand: bool = True) -> SearchResult:
    base = db.query(Article).filter(Article.is_demo.is_(False))
    base = apply_source(filters.apply(base), source)

    if not fts_available(db):
        q_ = base.filter(_like_filter(q))
        total = q_.count()
        rows = q_.order_by(Article.published_at.desc()).offset(offset).limit(limit).all()
        return SearchResult(rows, total, "substring", engine="like")

    mode_used, aliases, ranked = "all_terms", [], []
    for mode, label in (("all", "all_terms"), ("any", "any_term")):
        match, aliases = build_match(q, mode, expand)
        ranked = _ranked_ids(db, match)
        mode_used = label
        if mode == "all" and len(ranked) >= STRICT_MIN_RESULTS:
            break
        if mode == "all" and ranked:               # a few strict hits: keep them, relaxed ones follow
            strict_ids = {i for i, _ in ranked}
            relaxed = [(i, s * 0.5) for i, s in _ranked_ids(db, build_match(q, "any", expand)[0]) if i not in strict_ids]
            ranked = ranked + relaxed
            mode_used = "all_terms+any_term"
            break

    if not ranked:
        return SearchResult([], 0, mode_used, aliases)

    ids = [i for i, _ in ranked]
    rows = {a.id: a for a in base.filter(Article.id.in_(ids)).all()}
    now = datetime.now(timezone.utc)
    scored = [(rows[i], s * _recency(rows[i].published_at, now)) for i, s in ranked if i in rows]
    if sort == "date":
        scored.sort(key=lambda t: t[0].published_at or "", reverse=True)
    else:
        scored.sort(key=lambda t: t[1], reverse=True)
    page = scored[offset:offset + limit]
    return SearchResult([a for a, _ in page], len(scored), mode_used, aliases, {a.id: round(s, 3) for a, s in page})


def diagnose(db: Session, q: str, filters, source: str | None = None) -> dict:
    """Explain a search that 'finds nothing': not collected, not indexed, filtered out, or fine."""
    total_articles = db.query(Article).filter(Article.is_demo.is_(False)).count()
    available = fts_available(db)
    indexed = db.execute(text(f"SELECT count(*) FROM {FTS_TABLE}_docsize")).scalar() if available else 0
    like_all = db.query(Article).filter(Article.is_demo.is_(False), _like_filter(q)).count()

    class _NoFilters:
        @staticmethod
        def apply(x):
            return x
    unfiltered = search(db, q, _NoFilters, limit=1)
    filtered = search(db, q, filters, source=source, limit=1)
    if filtered.total:
        verdict = "ok"
    elif unfiltered.total:
        verdict = "filtered_out"
    elif like_all and available:
        verdict = "not_indexed"
    elif like_all:
        verdict = "fts_unavailable_substring_only"
    else:
        verdict = "not_collected"
    explain = {
        "ok": "Matching stories exist and pass the filters.",
        "filtered_out": "Stories match the words, but none pass the category/country/language/source/date filters.",
        "not_indexed": "Stories contain the text but the search index does not see them. Run POST /api/search/reindex.",
        "fts_unavailable_substring_only": "Full-text search is unavailable in this SQLite build; substring search is in use.",
        "not_collected": "No collected article mentions this. It is likely not in the archive yet (check /api/sources/status).",
    }[verdict]
    return {"query": q, "verdict": verdict, "explanation": explain, "fts_available": available,
            "articles_in_archive": total_articles, "articles_in_index": indexed,
            "substring_matches": like_all, "indexed_matches_without_filters": unfiltered.total,
            "indexed_matches_with_filters": filtered.total, "match_mode": unfiltered.mode,
            "expanded_with": unfiltered.expanded_with}


def reindex(db: Session) -> dict:
    db.execute(text(f"INSERT INTO {FTS_TABLE}({FTS_TABLE}) VALUES ('rebuild')"))
    db.commit()
    return {"indexed": db.execute(text(f"SELECT count(*) FROM {FTS_TABLE}_docsize")).scalar()}
