"""Explainable, topic-driven recommendations.

How it works (no LLM involved):
  1. Every followed topic becomes a TopicProfile (app.topic_matching): registry aliases / related
     terms / ambiguity rules, or just the typed name for topics the registry has never heard of.
  2. Matches are PERSISTED in `topic_matches`. Following a topic back-fills ALL existing articles;
     new articles are matched on ingestion; unfollowing deletes the topic's matches. A per-topic
     cursor (`matched_through_id`) and profile hash make the engine self-healing after restarts.
  3. Ranking is a transparent sum of components (see SCORING) and every reason shown to the user is
     generated from a component that actually contributed to the score.
"""
from __future__ import annotations
import re
from collections import Counter
from datetime import datetime, timezone
from sqlalchemy import func
from sqlalchemy.orm import Session
import json
import logging
import math
from .models import (Article, ArticleEntity, ArticleTopic, ArticleView, Event, EventArticle, FollowedTopic,
                     Preference, TopicMatch)
from .text_utils import age_hours, headline_similarity, now_iso
from .topic_matching import Match, TopicProfile, build_profile, match_article
from .topics import ENTITIES, detect_entities, entity_label, topic_key

STOPWORDS = set("a an the and or but if then than this that these those is are was were be been being to of in on at by for from with without near into over after before as it its their his her they them he she we you your our will would could should may might can has have had do does did not no nor so very more most less about across against between during through up down out off again further here there when where why how what which who whom i me my mine us we".split())
GENERIC = {"update", "updates", "report", "reports", "says", "said", "new", "latest", "big", "huge", "major", "today", "tomorrow", "yesterday", "morning", "evening", "breaking"}


def _title_tokens(headline: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", (headline or "").lower()) if w not in STOPWORDS and w not in GENERIC]


def extract_article_signals(article: Article, db: Session) -> tuple[list[dict], list[dict]]:
    text = " ".join([article.headline or "", article.subheading or "", (article.content or "")[:5000]])
    followed = [t.name for t in db.query(FollowedTopic).all()]
    keys = detect_entities(text, followed)
    entities = []
    for key in keys:
        meta = ENTITIES.get(key, ([], "Other", article.category))
        entities.append({"key": key, "name": entity_label(key), "type": meta[1], "category": meta[2]})
    # Headline-derived topics: keep informative tokens, but don't split known
    # multi-word entities into separate interests.
    known_words = {w for e in entities for w in e["key"].split()}
    counts = Counter(_title_tokens(article.headline))
    topics_by_key = {}
    for w, n in counts.most_common(8):
        if w not in known_words:
            topics_by_key[topic_key(w)] = {"name": w, "type": "Keyword", "weight": min(1.0, 0.45 + 0.15 * (n - 1))}
        if len(topics_by_key) >= 5:
            break
    # Category is a broad contextual topic, not a substitute for entities.
    if article.category:
        topics_by_key.setdefault(topic_key(article.category), {"name": article.category, "type": "Section", "weight": 0.35})
    return entities, list(topics_by_key.values())


def index_article(db: Session, article: Article) -> None:
    entities, topics = extract_article_signals(article, db)
    db.query(ArticleEntity).filter_by(article_id=article.id).delete(synchronize_session=False)
    db.query(ArticleTopic).filter_by(article_id=article.id).delete(synchronize_session=False)
    for e in entities:
        db.add(ArticleEntity(article_id=article.id, entity_key=e["key"], name=e["name"], entity_type=e["type"], category=e["category"]))
    for t in topics:
        db.add(ArticleTopic(article_id=article.id, topic_key=topic_key(t["name"]), name=t["name"], topic_type=t["type"], weight=t["weight"]))


def ensure_indexed(db: Session, limit: int = 5000) -> int:
    rows = db.query(Article).filter(Article.is_demo.is_(False)).order_by(Article.id.desc()).limit(limit).all()
    indexed = {x[0] for x in db.query(ArticleEntity.article_id).distinct().all()} | {x[0] for x in db.query(ArticleTopic.article_id).distinct().all()}
    count = 0
    for article in rows:
        if article.id not in indexed:
            index_article(db, article); count += 1
    if count:
        db.commit()
    return count



logger = logging.getLogger("daily_archive.recommendations")

# ------------------------------------------------------------------------------------------- SCORING
# score = relevance + category + history + freshness + quality - read_penalty - duplicate_penalty
#   relevance   best topic match strength (0.2..1.0+) + 0.3 * sum(other topics' strengths), capped at 1.6
#   category    +0.12 when the article's section is in a *strict subset* of sections the user follows
#   history     +0.05 per entity shared with articles the user read (max +0.10)
#   freshness   0.15 * 0.5 ** (age_hours / 48)
#   quality     (source_quality - 1) * 0.1, clamped to +-0.05
#   read        -0.15 if the user already opened it
#   duplicate   x relevance: 0.3 if another selected item is in the same developing story,
#               0.5 if another selected item has a near-identical headline
# A broad category match (max 0.12) plus freshness (max 0.15) can never outrank even a body-only topic
# match (0.4), and exact headline matches (1.0) outrank everything weaker.
MULTI_TOPIC_WEIGHT, RELEVANCE_CAP = 0.3, 1.6
CATEGORY_BONUS, HISTORY_PER_ENTITY, HISTORY_CAP = 0.12, 0.05, 0.10
FRESH_MAX, FRESH_HALF_LIFE_H = 0.15, 48.0
READ_PENALTY = 0.15
DUP_EVENT, DUP_HEADLINE, DUP_HEADLINE_SIM = 0.3, 0.5, 0.8
MAX_CANDIDATES = 1500
FIELD_LABEL = {"headline": "the headline", "lead": "the opening text", "body": "the article text"}


# ------------------------------------------------------------------------------------------- matching
def topic_aliases(topic: FollowedTopic) -> list[str]:
    try:
        return [a for a in json.loads(topic.aliases_json or "[]") if isinstance(a, str)]
    except (ValueError, TypeError):
        return []


def profile_for(topic: FollowedTopic) -> TopicProfile:
    return build_profile(topic.name, topic.topic_type or "", topic_aliases(topic))


def _article_rows(db: Session, after_id: int = 0, ids: list[int] | None = None, batch: int = 1000):
    q = db.query(Article.id, Article.headline, Article.subheading, Article.content).filter(Article.is_demo.is_(False))
    if ids is not None:
        for i in range(0, len(ids), 500):
            yield from q.filter(Article.id.in_(ids[i:i + 500])).all()
        return
    last = after_id
    while True:
        rows = q.filter(Article.id > last).order_by(Article.id).limit(batch).all()
        if not rows:
            return
        yield from rows
        last = rows[-1].id


def _store_matches(db: Session, topic_id: int, found: list[tuple[int, Match]]) -> None:
    if not found:
        return
    ids = [a for a, _ in found]
    for i in range(0, len(ids), 500):
        db.query(TopicMatch).filter(TopicMatch.topic_id == topic_id, TopicMatch.article_id.in_(ids[i:i + 500])).delete(synchronize_session=False)
    stamp = now_iso()
    db.bulk_insert_mappings(TopicMatch, [{"topic_id": topic_id, "article_id": aid, "strength": m.strength, "match_type": m.match_type,
                                          "field": m.field, "matched_term": m.term[:160], "mentions": m.mentions,
                                          "created_at": stamp} for aid, m in found])


def backfill_topic(db: Session, topic: FollowedTopic) -> int:
    """(Re)match ALL existing articles against one topic. Returns the number of matching articles."""
    profile = profile_for(topic)
    db.query(TopicMatch).filter(TopicMatch.topic_id == topic.id).delete(synchronize_session=False)
    found: list[tuple[int, Match]] = []
    last = 0
    for row in _article_rows(db):
        last = max(last, row.id)
        m = match_article(profile, row.headline, row.subheading, row.content)
        if m:
            found.append((row.id, m))
    _store_matches(db, topic.id, found)
    topic.profile_hash, topic.matched_through_id, topic.last_backfill_at = profile.hash, last, now_iso()
    db.commit()
    return len(found)


def remove_topic_matches(db: Session, topic_id: int) -> int:
    n = db.query(TopicMatch).filter(TopicMatch.topic_id == topic_id).delete(synchronize_session=False)
    db.commit()
    return n


def match_new_articles(db: Session, article_ids: list[int]) -> int:
    """Index + match freshly ingested articles against every followed topic (called on ingestion)."""
    if not article_ids:
        return 0
    topics = db.query(FollowedTopic).all()
    for art in db.query(Article).filter(Article.id.in_(article_ids)).all():
        index_article(db, art)
    total = 0
    rows = list(_article_rows(db, ids=article_ids))
    for topic in topics:
        profile = profile_for(topic)
        if topic.profile_hash != profile.hash:
            continue      # stale profile: sync_topic_matches will do a full backfill first
        found = []
        for row in rows:
            m = match_article(profile, row.headline, row.subheading, row.content)
            if m:
                found.append((row.id, m))
        _store_matches(db, topic.id, found)
        total += len(found)
    db.commit()
    return total


def sync_topic_matches(db: Session) -> dict:
    """Self-healing pass: full backfill for topics whose profile changed / were never matched, and
    incremental matching of articles newer than each topic's cursor. Idempotent and cheap when idle."""
    stats = {"backfilled": 0, "incremental": 0}
    topics = db.query(FollowedTopic).all()
    max_id = db.query(func.max(Article.id)).scalar() or 0
    for topic in topics:
        profile = profile_for(topic)
        if topic.profile_hash != profile.hash:
            backfill_topic(db, topic)
            stats["backfilled"] += 1
        elif topic.matched_through_id < max_id:
            found = []
            for row in _article_rows(db, after_id=topic.matched_through_id):
                m = match_article(profile, row.headline, row.subheading, row.content)
                if m:
                    found.append((row.id, m))
            _store_matches(db, topic.id, found)
            topic.matched_through_id = max_id
            db.commit()
            stats["incremental"] += len(found)
    # matches of topics that no longer exist must not influence anything
    live = [t.id for t in topics]
    q = db.query(TopicMatch)
    (q.filter(~TopicMatch.topic_id.in_(live)) if live else q).delete(synchronize_session=False)
    db.commit()
    return stats


# ------------------------------------------------------------------------------------------- ranking
def _fresh(published_at: str) -> float:
    return FRESH_MAX * math.pow(0.5, age_hours(published_at) / FRESH_HALF_LIFE_H)


def _quality(article: Article) -> float:
    return max(-0.05, min(0.05, ((article.source_quality or 0.9) - 1.0) * 0.1))


def _topic_reason(topic_name: str, m: TopicMatch) -> dict:
    term = (m.matched_term or "").strip()
    shown = f" (as \u201c{term}\u201d)" if term and term.lower().replace("-", " ") != topic_name.lower() and m.match_type == "exact" else ""
    if m.match_type == "exact":
        text = f"Because you follow {topic_name} \u2014 {FIELD_LABEL[m.field]} mentions it{shown}."
        code = "topic_exact"
    elif m.match_type == "related":
        text = f"Related to {topic_name} \u2014 {FIELD_LABEL[m.field]} mentions \u201c{term}\u201d."
        code = "topic_related"
    else:
        text = f"Matches your interest in {topic_name}."
        code = "topic_keyword"
    return {"code": code, "text": text, "topic": topic_name, "strength": m.strength, "field": m.field, "matched_term": term}


def _best_effort(db: Session, fn, label: str):
    """Self-healing maintenance that runs inside read requests. If SQLite is momentarily busy (an ingest is
    committing), serve from what is already stored instead of failing the request; the next call catches up."""
    from sqlalchemy.exc import OperationalError
    for attempt in range(3):
        try:
            return fn(db)
        except OperationalError as exc:
            db.rollback()
            if attempt == 2:
                logger.warning("%s skipped (database busy): %s", label, exc)
                return None
            import time
            time.sleep(0.25 * (attempt + 1))


def recommendations(db: Session, limit: int = 30, offset: int = 0, *, detail: bool = False) -> list[dict]:
    """Ranked recommendations. Each item: article_id, score, reasons, matched_entities (+ matched_topics,
    reason_details, breakdown). `offset` paginates the ranked list."""
    limit = max(1, min(limit, 200))
    _best_effort(db, sync_topic_matches, "topic match sync")
    _best_effort(db, ensure_indexed, "entity indexing")
    topics = {t.id: t for t in db.query(FollowedTopic).all()}
    views = {v.article_id: v for v in db.query(ArticleView).all()}
    followed_sections = {p.category for p in db.query(Preference).filter(Preference.followed.is_(True)).all()}
    all_sections = db.query(func.count(Preference.id)).scalar() or 0
    strict_section_pref = bool(followed_sections) and len(followed_sections) < all_sections
    personalized = bool(topics) or bool(views)

    # ---- candidate set
    cand_ids: dict[int, None] = {}
    matched_rows = (db.query(TopicMatch.article_id).join(Article, Article.id == TopicMatch.article_id)
                    .filter(Article.is_demo.is_(False)).group_by(TopicMatch.article_id, Article.published_at)
                    .order_by(Article.published_at.desc()).limit(MAX_CANDIDATES).all())
    for (aid,) in matched_rows:
        cand_ids[aid] = None
    history_keys: set[str] = set()
    if views:
        history_keys = {k for (k,) in db.query(ArticleEntity.entity_key).filter(ArticleEntity.article_id.in_(list(views))).all()}
    recent_q = db.query(Article.id).filter(Article.is_demo.is_(False))
    if personalized:
        pool = recent_q.order_by(Article.published_at.desc()).limit(600).all() if (history_keys or strict_section_pref) else []
    else:
        pool = recent_q.order_by(Article.published_at.desc()).limit(max(limit + offset, 30) * 2).all()
    for (aid,) in pool:
        cand_ids.setdefault(aid, None)
    ids = list(cand_ids)
    if not ids:
        return []

    articles: dict[int, Article] = {}
    matches_by_article: dict[int, list[TopicMatch]] = {}
    entities_by_article: dict[int, list[ArticleEntity]] = {}
    event_of: dict[int, int] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for a in db.query(Article).filter(Article.id.in_(chunk)).all():
            articles[a.id] = a
        for m in db.query(TopicMatch).filter(TopicMatch.article_id.in_(chunk)).all():
            if m.topic_id in topics:
                matches_by_article.setdefault(m.article_id, []).append(m)
        for e in db.query(ArticleEntity).filter(ArticleEntity.article_id.in_(chunk)).all():
            entities_by_article.setdefault(e.article_id, []).append(e)
        for aid, eid in db.query(EventArticle.article_id, EventArticle.event_id).filter(EventArticle.article_id.in_(chunk)).all():
            event_of[aid] = eid
    events = {e.id: e for e in db.query(Event).filter(Event.id.in_(set(event_of.values()))).all()} if event_of else {}

    # ---- score
    cands = []
    for aid in ids:
        a = articles.get(aid)
        if a is None:
            continue
        ms = sorted(matches_by_article.get(aid, []), key=lambda m: m.strength, reverse=True)
        relevance = 0.0
        if ms:
            relevance = min(RELEVANCE_CAP, ms[0].strength + MULTI_TOPIC_WEIGHT * sum(m.strength for m in ms[1:]))
        category = CATEGORY_BONUS if (strict_section_pref and a.category in followed_sections) else 0.0
        shared = [e for e in entities_by_article.get(aid, []) if e.entity_key in history_keys] if aid not in views else []
        history = min(HISTORY_CAP, HISTORY_PER_ENTITY * len(shared))
        read = READ_PENALTY if aid in views else 0.0
        fresh, quality = _fresh(a.published_at), _quality(a)
        if personalized and relevance == 0 and history == 0 and category == 0:
            continue      # nothing genuinely connects this article to the user: never filler
        base = relevance + category + history + fresh + quality - read
        if personalized and base <= 0:
            continue
        cands.append({"a": a, "ms": ms, "relevance": relevance, "category": category, "history": history, "shared": shared,
                      "fresh": fresh, "quality": quality, "read": read, "base": base, "dup": 0.0, "dup_reason": ""})

    # ---- greedy ranking with duplicate / same-story penalties
    ranked: list[dict] = []
    remaining = cands
    target = limit + offset
    while remaining and len(ranked) < target:
        for c in remaining:
            c["score"] = c["base"] - c["dup"] * max(c["relevance"], 0.3)
        remaining.sort(key=lambda c: (c["score"], c["a"].published_at or ""), reverse=True)
        pick = remaining.pop(0)
        if personalized and pick["score"] <= 0:
            break
        ranked.append(pick)
        for c in remaining:
            if event_of.get(c["a"].id) and event_of.get(c["a"].id) == event_of.get(pick["a"].id):
                if c["dup"] < DUP_EVENT:
                    c["dup"], c["dup_reason"] = DUP_EVENT, "same developing story"
            if c["dup"] < DUP_HEADLINE and headline_similarity(c["a"].headline, pick["a"].headline) >= DUP_HEADLINE_SIM:
                c["dup"], c["dup_reason"] = DUP_HEADLINE, "near-duplicate headline"

    # ---- build output with honest reasons
    out = []
    for c in ranked[offset:offset + limit]:
        a = c["a"]
        details: list[dict] = []
        for m in c["ms"][:3]:
            details.append(_topic_reason(topics[m.topic_id].name, m))
        ev = events.get(event_of.get(a.id, 0))
        if c["ms"] and ev and ev.article_count >= 2 and age_hours(ev.latest_update_at) <= 48 and a.published_at >= (ev.first_reported_at or ""):
            if a.published_at != ev.first_reported_at:
                details.append({"code": "developing", "text": "New development in a topic you follow.", "event_id": ev.id})
        if c["category"]:
            details.append({"code": "section", "text": f"From a section you follow: {a.category}.", "section": a.category})
        if c["history"]:
            names = [e.name for e in c["shared"][:2]]
            details.append({"code": "history", "text": "Similar to stories you've read about " + " and ".join(names) + ".", "entities": names})
        if not personalized:
            details.append({"code": "recent", "text": "Recent story.", })
        if c["read"]:
            details.append({"code": "read", "text": "Already read."})
        item = {
            "article_id": a.id, "score": round(c["score"], 3), "reasons": [d["text"] for d in details],
            "matched_entities": [e.name for e in entities_by_article.get(a.id, [])],
            "matched_topics": [topics[m.topic_id].name for m in c["ms"]],
            "personalized": personalized,
        }
        if True:
            item["reason_details"] = details
            item["breakdown"] = {"relevance": round(c["relevance"], 3), "category": round(c["category"], 3),
                                 "history": round(c["history"], 3), "freshness": round(c["fresh"], 3),
                                 "source_quality": round(c["quality"], 3), "read_penalty": round(-c["read"], 3),
                                 "duplicate_penalty": round(-c["dup"] * max(c["relevance"], 0.3), 3) if c["dup"] else 0.0,
                                 "duplicate_reason": c["dup_reason"]}
        out.append(item)
    return out


def recommendation_mode(db: Session) -> str:
    """personalized | recent (cold start) - and whether followed topics found anything."""
    followed = db.query(func.count(FollowedTopic.id)).scalar() or 0
    views = db.query(func.count(ArticleView.id)).scalar() or 0
    if not followed and not views:
        return "recent"
    if followed and not db.query(func.count(TopicMatch.id)).scalar():
        return "no_matches" if not views else "personalized"
    return "personalized"


def diagnostics(db: Session, limit: int = 10) -> dict:
    """Why the For You feed looks the way it does. No secrets, no user text."""
    _best_effort(db, sync_topic_matches, "topic match sync")
    topics = db.query(FollowedTopic).order_by(FollowedTopic.id).all()
    counts = dict(db.query(TopicMatch.topic_id, func.count(TopicMatch.id)).group_by(TopicMatch.topic_id).all())
    newest = dict(db.query(TopicMatch.topic_id, func.max(Article.published_at)).join(Article, Article.id == TopicMatch.article_id)
                  .group_by(TopicMatch.topic_id).all())
    topic_rows = []
    for t in topics:
        p = profile_for(t)
        n = counts.get(t.id, 0)
        topic_rows.append({
            "id": t.id, "name": t.name, "type": t.topic_type, "resolved_entity": p.entity_key or None,
            "aliases": [x.lstrip("=") for x in p.exact][:12], "related_terms": list(p.related)[:12],
            "ambiguous_aliases_need_context": sorted(p.ambiguous), "profile_hash": p.hash,
            "matching_articles": n, "newest_match_published_at": newest.get(t.id),
            "last_backfill_at": t.last_backfill_at or None, "last_discovery_at": t.last_discovery_at or None,
            "last_discovery_status": t.last_discovery_status or None,
            "note": None if n else "No stored article mentions this topic yet. New articles are matched as they arrive.",
        })
    items = recommendations(db, limit)
    return {
        "mode": recommendation_mode(db), "followed_topics": topic_rows,
        "articles_total": db.query(func.count(Article.id)).filter(Article.is_demo.is_(False)).scalar() or 0,
        "reading_history_articles": db.query(func.count(ArticleView.id)).scalar() or 0,
        "scoring": {"relevance_cap": RELEVANCE_CAP, "multi_topic_weight": MULTI_TOPIC_WEIGHT, "category_bonus": CATEGORY_BONUS,
                    "history_per_entity": HISTORY_PER_ENTITY, "history_cap": HISTORY_CAP, "freshness_max": FRESH_MAX,
                    "freshness_half_life_hours": FRESH_HALF_LIFE_H, "read_penalty": READ_PENALTY,
                    "duplicate_penalty_event": DUP_EVENT, "duplicate_penalty_headline": DUP_HEADLINE},
        "top": [{"article_id": i["article_id"], "score": i["score"], "breakdown": i["breakdown"], "reasons": i["reasons"]} for i in items],
    }


def reindex_all(db: Session) -> dict:
    """Rebuild entity/topic indexes and every topic's matches from scratch (POST /recommendations/reindex)."""
    db.query(ArticleEntity).delete(synchronize_session=False)
    db.query(ArticleTopic).delete(synchronize_session=False)
    db.commit()
    indexed = ensure_indexed(db, limit=200000)
    matched = 0
    for topic in db.query(FollowedTopic).all():
        matched += backfill_topic(db, topic)
    return {"indexed": indexed, "topic_matches": matched}
