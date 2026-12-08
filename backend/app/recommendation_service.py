"""Lightweight, explainable recommendations using canonical entities and topics.

No LLM is called for each article. Known multi-word names are matched with
word boundaries; remaining useful headline terms become lightweight topics.
"""
from __future__ import annotations
import re
from collections import Counter
from datetime import datetime, timezone
from sqlalchemy import func
from sqlalchemy.orm import Session
from .models import Article, ArticleView, FollowedTopic, ArticleEntity, ArticleTopic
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


def recommendations(db: Session, limit: int = 30) -> list[dict]:
    ensure_indexed(db)
    followed = db.query(FollowedTopic).all()
    followed_keys = {topic_key(t.name): t for t in followed}
    followed_entities = {k for k in followed_keys if k in ENTITIES}
    followed_sections = {t.name for t in followed if t.topic_type.lower() in {"section", "category"}}
    views = db.query(ArticleView).all()
    view_counts = {v.article_id: v.view_count or 1 for v in views}
    viewed_ids = set(view_counts)
    candidates = db.query(Article).filter(Article.is_demo.is_(False)).order_by(Article.published_at.desc()).limit(1000).all()
    candidate_ids = [a.id for a in candidates]
    entity_rows = db.query(ArticleEntity).filter(ArticleEntity.article_id.in_(candidate_ids)).all() if candidate_ids else []
    topic_rows = db.query(ArticleTopic).filter(ArticleTopic.article_id.in_(candidate_ids)).all() if candidate_ids else []
    entities_by_article: dict[int, list[ArticleEntity]] = {}
    topics_by_article: dict[int, list[ArticleTopic]] = {}
    for entity in entity_rows:
        entities_by_article.setdefault(entity.article_id, []).append(entity)
    for topic in topic_rows:
        topics_by_article.setdefault(topic.article_id, []).append(topic)
    history_entity_keys = {e.entity_key for e in db.query(ArticleEntity.entity_key).filter(ArticleEntity.article_id.in_(viewed_ids)).all()} if viewed_ids else set()

    scored = []
    for a in candidates:
        ents = entities_by_article.get(a.id, [])
        tops = topics_by_article.get(a.id, [])
        matched_entities = [e.name for e in ents if e.entity_key in followed_entities or e.entity_key in followed_keys]
        matched_topics = [t.name for t in tops if t.topic_key in followed_keys]
        section_match = a.category in followed_sections or any(t.name.lower() == a.category.lower() for t in followed)
        score = min(0.72, 0.38 * len(matched_entities)) + min(0.35, 0.22 * len(matched_topics)) + (0.12 if section_match else 0)
        if viewed_ids and a.id not in viewed_ids and any(e.entity_key in history_entity_keys for e in ents):
            score += 0.08
        if a.id in viewed_ids:
            score -= 0.12
        if not followed and not views:
            score = 0.01  # cold start: recent stories, no fake personalization
        if score > 0 or (not followed and not views):
            reasons = []
            if matched_entities: reasons.append("Follows " + ", ".join(matched_entities[:3]))
            if matched_topics: reasons.append("Matches " + ", ".join(matched_topics[:3]))
            if section_match: reasons.append("From a followed section")
            if a.id in viewed_ids: reasons.append("Already read")
            scored.append((score, a, reasons, [e.name for e in ents]))
    scored.sort(key=lambda x: (x[0], x[1].published_at or ""), reverse=True)
    output, section_counts = [], {}
    for score, a, reasons, entity_names in scored:
        if section_counts.get(a.category, 0) >= max(4, limit // 4):
            continue
        section_counts[a.category] = section_counts.get(a.category, 0) + 1
        output.append({"article_id": a.id, "score": round(score, 3), "reasons": reasons or ["Recent story"], "matched_entities": entity_names})
        if len(output) >= limit:
            break
    return output
