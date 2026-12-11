"""Developing stories: group reports of the same real-world event from different publishers.

Method (deterministic, no LLM, nothing fabricated):
  * Each article is a bag of informative headline tokens plus canonical entity tokens (so "Man Utd"
    and "Manchester United" share `ent:manchester united`), weighted by inverse document frequency
    over the recent pool.
  * A new article joins an existing event when its weighted cosine similarity to any member is
    >= EVENT_SIMILARITY_THRESHOLD, they share >= 2 tokens including a "strong" one (entity, number
    or a long word), and the reports fall within EVENT_WINDOW_HOURS of each other.
  * A new event needs two reports from two DIFFERENT publishers. A single article is not a story.
  * The event title is one real member headline (the most representative), never generated text.
  * The timeline is the member reports in publication order, each with publisher, time basis and a
    heuristic type label (report / analysis / opinion / speculative-wording). Labels come only from
    headline/URL cues; they are NOT fact-checking and the API says so.
"""
from __future__ import annotations

import json
import logging
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache

from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import settings
from .geo import countries_mentioned
from .models import Article, Event, EventArticle
from .text_utils import headline_similarity, headline_tokens, now_iso, parse_datetime, utc_iso
from .topics import ENTITIES, detect_entities

logger = logging.getLogger("daily_archive.events")

TYPE_LABELS = {"report": "Reported", "analysis": "Analysis", "opinion": "Opinion",
               "speculative": "Unconfirmed / speculative wording", "": "Reported"}
LABEL_NOTE = ("Labels are automatic heuristics from the headline and URL (e.g. /opinion/, 'could', 'reportedly'). "
              "They are not fact-checking; open the publisher's report to judge the evidence.")
_RELIABLE_BASIS = {"published", "updated", ""}


@lru_cache(maxsize=30000)
def _signature(headline: str) -> frozenset[str]:
    toks = set(headline_tokens(headline))
    keys = detect_entities(headline)
    for k in keys:      # alias words ("man", "utd", "united") are represented by ONE entity token instead
        for alias in ENTITIES[k][0]:
            toks.difference_update(headline_tokens(alias.lstrip("=")))
    toks.update(f"ent:{k}" for k in keys)
    return frozenset(toks)


def _strong(tok: str) -> bool:
    return tok.startswith("ent:") or tok.isdigit() or len(tok) >= 5


@dataclass
class _Doc:
    id: int
    pub: object
    ident: str
    sig: frozenset
    headline: str
    event_id: int = 0
    weight: dict = field(default_factory=dict)


def _ident(a: Article) -> str:
    return a.publisher_domain or f"name:{(a.source_name or '').strip().lower()}"


def _cosine(a: _Doc, b: _Doc) -> tuple[float, int, bool]:
    shared = a.sig & b.sig
    # >= 3 shared tokens, at least 2 of them ordinary words: one shared entity is not "the same event"
    if len(shared) < 3 or sum(1 for t in shared if not t.startswith("ent:")) < 2:
        return 0.0, len(shared), False
    num = sum(a.weight[t] * b.weight[t] for t in shared)
    den = math.sqrt(sum(w * w for w in a.weight.values()) * sum(w * w for w in b.weight.values()))
    return (num / den if den else 0.0), len(shared), any(_strong(t) for t in shared)


def assign_articles_to_events(db: Session, article_ids: list[int]) -> int:
    """Attach the given (new) articles to developing stories. Returns number of events created/updated."""
    if not article_ids:
        return 0
    new = (db.query(Article).filter(Article.id.in_(article_ids), Article.is_demo.is_(False))
           .order_by(Article.published_at).all())
    if not new:
        return 0
    window = timedelta(hours=settings.EVENT_WINDOW_HOURS)
    thr = settings.EVENT_SIMILARITY_THRESHOLD
    pubs = {a.id: parse_datetime(a.published_at) for a in new}
    valid = [p for p in pubs.values() if p]
    if not valid:
        return 0
    lo = utc_iso(min(valid) - window)
    pool_rows = (db.query(Article).filter(Article.published_at >= lo, Article.is_demo.is_(False))
                 .order_by(Article.published_at.desc()).limit(8000).all())
    members = dict(db.query(EventArticle.article_id, EventArticle.event_id)
                   .filter(EventArticle.article_id.in_([a.id for a in pool_rows])).all())
    docs: dict[int, _Doc] = {}
    for a in pool_rows:
        p = parse_datetime(a.published_at)
        if p is None:
            continue
        docs[a.id] = _Doc(a.id, p, _ident(a), _signature(a.headline), a.headline, members.get(a.id, 0))
    for a in new:
        if a.id not in docs and pubs.get(a.id):
            docs[a.id] = _Doc(a.id, pubs[a.id], _ident(a), _signature(a.headline), a.headline, members.get(a.id, 0))
    # IDF over the pool
    df = Counter(t for d in docs.values() for t in d.sig)
    n = max(1, len(docs))
    for d in docs.values():
        d.weight = {t: (1.0 + math.log(1 + n / df[t])) * (1.5 if _strong(t) and t.startswith("ent:") else 1.0) for t in d.sig}
    index: dict[str, list[int]] = {}
    for d in docs.values():
        for t in d.sig:
            if df[t] <= max(60, n * 0.08):          # ignore near-universal tokens
                index.setdefault(t, []).append(d.id)

    touched: set[int] = set()
    created = 0
    for a in new:
        d = docs.get(a.id)
        if d is None or d.event_id:
            continue
        counts: Counter = Counter()
        for t in d.sig:
            for other in index.get(t, ()):
                if other != d.id:
                    counts[other] += 1
        best_attached: dict[int, float] = {}
        best_free: tuple[float, int] = (0.0, 0)
        for oid, c in counts.items():
            if c < 2:
                continue
            o = docs[oid]
            if abs((o.pub - d.pub).total_seconds()) > window.total_seconds():
                continue
            sim, _shared, strong = _cosine(d, o)
            if sim < thr or not strong:
                continue
            if o.event_id:
                best_attached[o.event_id] = max(best_attached.get(o.event_id, 0.0), sim)
            elif o.ident != d.ident and sim > best_free[0]:
                best_free = (sim, oid)
        if best_attached:
            ranked = sorted(best_attached.items(), key=lambda kv: kv[1], reverse=True)
            target, sim = ranked[0]
            _attach(db, target, d, sim)
            touched.add(target)
            if len(ranked) > 1 and ranked[1][1] >= thr + 0.1:        # same story, two threads: merge
                touched.discard(ranked[1][0])
                _merge(db, ranked[1][0], target, docs)
        elif best_free[1]:
            other = docs[best_free[1]]
            ev = Event(title=d.headline[:300], created_at=now_iso())
            db.add(ev)
            db.flush()
            _attach(db, ev.id, other, best_free[0])
            _attach(db, ev.id, d, best_free[0])
            touched.add(ev.id)
            created += 1
    db.flush()
    for eid in touched:
        refresh_event(db, eid)
    db.commit()
    return len(touched)


def _attach(db: Session, event_id: int, doc: _Doc, sim: float) -> None:
    doc.event_id = event_id
    db.add(EventArticle(event_id=event_id, article_id=doc.id, similarity=round(sim, 3), added_at=now_iso()))
    db.flush()


def _merge(db: Session, src: int, dst: int, docs: dict[int, _Doc]) -> None:
    for ea in db.query(EventArticle).filter(EventArticle.event_id == src).all():
        ea.event_id = dst
        if ea.article_id in docs:
            docs[ea.article_id].event_id = dst
    db.query(Event).filter(Event.id == src).delete(synchronize_session=False)
    db.flush()


def refresh_event(db: Session, event_id: int) -> None:
    """Recompute an event's aggregates from its member articles."""
    ev = db.get(Event, event_id)
    if ev is None:
        return
    arts = (db.query(Article).join(EventArticle, EventArticle.article_id == Article.id)
            .filter(EventArticle.event_id == event_id).order_by(Article.published_at).all())
    if not arts:
        db.delete(ev)
        return
    reliable = [a for a in arts if (a.date_basis or "") in _RELIABLE_BASIS] or arts
    ev.first_reported_at = min(a.published_at for a in reliable)
    ev.latest_update_at = max(max(a.published_at, a.latest_update_at or "") for a in reliable)
    ev.article_count = len(arts)
    ev.publisher_count = len({_ident(a) for a in arts})
    # representative headline: the member most similar to all others (ties: better source, earlier)
    best = max(arts, key=lambda a: (sum(headline_similarity(a.headline, b.headline) for b in arts if b is not a),
                                    a.source_quality or 0, -arts.index(a)))
    ev.title, ev.title_article_id = best.headline[:300], best.id
    ev.category = Counter(a.category for a in arts).most_common(1)[0][0]
    ev.reporting_countries_json = json.dumps(sorted({a.country_code for a in arts if a.country_code}))
    ev.languages_json = json.dumps(sorted({a.language_code for a in arts if a.language_code}))
    mentioned = Counter(c for a in arts for c in set(countries_mentioned(a.headline)))
    ev.mentioned_countries_json = json.dumps([c for c, _ in mentioned.most_common(8)])


def backfill_events(db: Session, days: int = 14, limit: int = 20000) -> dict:
    """Group the existing archive (idempotent: only articles not yet in an event are considered)."""
    from .text_utils import hours_ago_iso
    ids = [i for (i,) in db.query(Article.id).outerjoin(EventArticle, EventArticle.article_id == Article.id)
           .filter(EventArticle.id.is_(None), Article.is_demo.is_(False), Article.published_at >= hours_ago_iso(days * 24))
           .order_by(Article.published_at).limit(limit).all()]
    touched = 0
    for i in range(0, len(ids), 400):
        touched += assign_articles_to_events(db, ids[i:i + 400])
    return {"considered": len(ids), "events_touched": touched,
            "events_total": db.query(func.count(Event.id)).scalar() or 0}


def prune_empty_events(db: Session) -> int:
    orphans = [e.id for e in db.query(Event).outerjoin(EventArticle, EventArticle.event_id == Event.id)
               .filter(EventArticle.id.is_(None)).all()]
    if orphans:
        db.query(Event).filter(Event.id.in_(orphans)).delete(synchronize_session=False)
        db.commit()
    return len(orphans)


# ----------------------------------------------------------------------------- presentation

def _loads(raw: str) -> list:
    try:
        return json.loads(raw or "[]")
    except ValueError:
        return []


def event_summary(ev: Event) -> dict:
    return {
        "id": ev.id, "title": ev.title, "category": ev.category,
        "first_reported_at": ev.first_reported_at, "latest_update_at": ev.latest_update_at,
        "article_count": ev.article_count, "publisher_count": ev.publisher_count,
        "reporting_countries": _loads(ev.reporting_countries_json),
        "mentioned_countries": _loads(ev.mentioned_countries_json),
        "languages": _loads(ev.languages_json),
        "title_article_id": ev.title_article_id,
    }


def event_timeline(db: Session, event_id: int) -> list[dict]:
    rows = (db.query(Article).join(EventArticle, EventArticle.article_id == Article.id)
            .filter(EventArticle.event_id == event_id).order_by(Article.published_at).all())
    timeline = []
    for a in rows:
        basis = a.date_basis or "published"
        timeline.append({
            "article_id": a.id, "headline": a.headline, "published_at": a.published_at,
            "time_basis": basis,
            "time_note": {"provider_seen": "First seen by the news index (publisher time unknown)",
                          "ingested": "Publisher gave no date; time shown is when this archive collected it",
                          "updated": "Publisher's last-updated time"}.get(basis, ""),
            "latest_update_at": a.latest_update_at or None,
            "publisher": a.source_name, "publisher_domain": a.publisher_domain or None,
            "country_code": a.country_code or None, "language_code": a.language_code or None,
            "source_url": a.source_url, "via": a.via or None,
            "type": a.article_type or "report", "type_label": TYPE_LABELS.get(a.article_type or "", "Reported"),
        })
    return timeline
