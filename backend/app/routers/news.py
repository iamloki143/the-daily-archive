"""News feed, topics, categories, search, bookmarks, sync."""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from .. import cache_service
from ..database import SessionLocal, get_db
from ..feed_service import get_sync_status, sync_all_feeds
from ..models import Article, ArticleView, Bookmark, FollowedTopic, Preference
from ..news_sources import CATEGORIES, FEEDS
from ..retrieval import related_articles
from ..schemas import TopicCreate
from ..serializers import article_dict
from ..topics import detect_entities, entity_label, text_matches_topic, topic_terms, topic_key
from ..models import ArticleEntity, ArticleTopic
from ..recommendation_service import ensure_indexed, index_article, recommendations

router = APIRouter(prefix="/api", tags=["news"])


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    prefs = {p.category: p.followed for p in db.query(Preference).all()}
    return [{"name": c, "followed": prefs.get(c, False)} for c in CATEGORIES]


@router.post("/categories/{category}/follow")
def follow(category: str, db: Session = Depends(get_db)):
    if category not in CATEGORIES:
        raise HTTPException(404, "Category not found")
    pref = db.query(Preference).filter_by(category=category).first()
    if not pref:
        pref = Preference(category=category, followed=True)
        db.add(pref)
    else:
        pref.followed = not pref.followed
    db.commit()
    return {"category": category, "followed": pref.followed}


def _topic_candidates(db: Session, query, names: list[str]) -> list[Article]:
    """SQL pre-filter on aliases, then exact word-boundary verification in Python.

    (A pure `LIKE %ucl%` also matched "nuclear"; `%epl%` matched "people".)
    """
    clauses = []
    for name in names:
        for term in topic_terms(name):
            pattern = f"%{term}%"
            clauses.extend([Article.headline.ilike(pattern), Article.subheading.ilike(pattern), Article.content.ilike(pattern)])
    if not clauses:
        return []
    rows = query.filter(or_(*clauses)).order_by(Article.published_at.desc()).limit(2000).all()
    return [a for a in rows if any(text_matches_topic(n, a.headline, a.subheading, a.content) for n in names)]


@router.get("/topics")
def get_topics(db: Session = Depends(get_db)):
    return [{"id": t.id, "name": t.name, "type": t.topic_type, "created_at": t.created_at}
            for t in db.query(FollowedTopic).order_by(FollowedTopic.name.asc()).all()]


@router.post("/topics")
def add_topic(payload: TopicCreate, db: Session = Depends(get_db)):
    existing = db.query(FollowedTopic).filter(func.lower(FollowedTopic.name) == payload.name.lower()).first()
    if existing:
        raise HTTPException(409, "You are already following this topic.")
    topic = FollowedTopic(name=payload.name, topic_type=payload.type, created_at=datetime.now(timezone.utc).isoformat())
    db.add(topic)
    db.commit()
    db.refresh(topic)
    cache_service.bump_generation()
    return {"id": topic.id, "name": topic.name, "type": topic.topic_type, "created_at": topic.created_at}


@router.delete("/topics/{topic_id}")
def remove_topic(topic_id: int, db: Session = Depends(get_db)):
    topic = db.query(FollowedTopic).filter_by(id=topic_id).first()
    if not topic:
        raise HTTPException(404, "Followed topic not found")
    db.delete(topic)
    db.commit()
    cache_service.bump_generation()
    return {"removed": topic.name}


@router.get("/news")
def news(category: Optional[str] = None, topic: Optional[str] = None, followed_only: bool = False,
         limit: int = Query(default=100, ge=1, le=300), db: Session = Depends(get_db)):
    base = db.query(Article).filter(Article.is_demo.is_(False))
    if category:
        base = base.filter(Article.category == category)
    if topic:
        articles = _topic_candidates(db, base, [topic])[:limit]
    elif followed_only:
        followed = [p.category for p in db.query(Preference).filter_by(followed=True).all()]
        names = [t.name for t in db.query(FollowedTopic).all()]
        by_id: dict[int, Article] = {}
        if followed:
            for a in base.filter(Article.category.in_(followed)).order_by(Article.published_at.desc()).limit(limit).all():
                by_id[a.id] = a
        for a in _topic_candidates(db, base, names):
            by_id.setdefault(a.id, a)
        articles = sorted(by_id.values(), key=lambda a: a.published_at or "", reverse=True)[:limit]
    else:
        articles = base.order_by(Article.published_at.desc()).limit(limit).all()
    saved = {b.article_id for b in db.query(Bookmark).all()}
    return [article_dict(a, a.id in saved) for a in articles]


@router.get("/news/{article_id}")
def get_news(article_id: int, track: bool = True, db: Session = Depends(get_db)):
    a = db.query(Article).filter_by(id=article_id, is_demo=False).first()
    if not a:
        raise HTTPException(404, "Article not found")
    saved = db.query(Bookmark).filter_by(article_id=article_id).first() is not None
    view = db.query(ArticleView).filter_by(article_id=article_id).first()
    if track:
        now = datetime.now(timezone.utc).isoformat()
        topics = [entity_label(k) for k in detect_entities(f"{a.headline} {a.content}", [t.name for t in db.query(FollowedTopic.name).all()])]
        if view:
            view.view_count = (view.view_count or 0) + 1
            view.viewed_at, view.section, view.topics_json = now, a.category, json.dumps(topics)
        else:
            view = ArticleView(article_id=article_id, viewed_at=now, view_count=1, section=a.category, topics_json=json.dumps(topics))
            db.add(view)
        db.commit()
    data = article_dict(a, saved, views=view.view_count if view else 0)
    cache_service.set_json(f"dailyarchive:article:{article_id}", data, 7 * 86400)
    return data


@router.get("/news/{article_id}/related")
def related(article_id: int, limit: int = Query(default=5, ge=1, le=12), db: Session = Depends(get_db)):
    a = db.query(Article).filter_by(id=article_id, is_demo=False).first()
    if not a:
        raise HTTPException(404, "Article not found")
    items = related_articles(db, a, limit)
    rows = {r.id: r for r in db.query(Article).filter(Article.id.in_([i["id"] for i in items])).all()} if items else {}
    return [article_dict(rows[i["id"]]) for i in items if i["id"] in rows]


@router.get("/search")
def search(q: str = Query(min_length=1, max_length=200), db: Session = Depends(get_db)):
    term = f"%{q}%"
    results = db.query(Article).filter(
        Article.is_demo.is_(False),
        or_(Article.headline.ilike(term), Article.subheading.ilike(term), Article.content.ilike(term), Article.category.ilike(term)),
    ).order_by(Article.published_at.desc()).limit(100).all()
    saved = {b.article_id for b in db.query(Bookmark).all()}
    return [article_dict(a, a.id in saved) for a in results]


@router.post("/bookmarks/{article_id}")
def toggle_bookmark(article_id: int, db: Session = Depends(get_db)):
    if not db.query(Article).filter_by(id=article_id, is_demo=False).first():
        raise HTTPException(404, "Article not found")
    bookmark = db.query(Bookmark).filter_by(article_id=article_id).first()
    if bookmark:
        db.delete(bookmark)
        saved = False
    else:
        db.add(Bookmark(article_id=article_id))
        saved = True
    db.commit()
    return {"article_id": article_id, "bookmarked": saved}


@router.get("/bookmarks")
def bookmarks(db: Session = Depends(get_db)):
    ids = [b.article_id for b in db.query(Bookmark).all()]
    articles = db.query(Article).filter(Article.id.in_(ids), Article.is_demo.is_(False)).order_by(Article.published_at.desc()).all() if ids else []
    return [article_dict(a, True) for a in articles]




@router.get("/recommendations")
def get_recommendations(limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db)):
    """Personalized, explainable feed ranked from follows and reading history."""
    ranked = recommendations(db, limit)
    ids = [item["article_id"] for item in ranked]
    rows = {a.id: a for a in db.query(Article).filter(Article.id.in_(ids)).all()} if ids else {}
    saved = {b.article_id for b in db.query(Bookmark).filter(Bookmark.article_id.in_(ids)).all()} if ids else set()
    return [{**article_dict(rows[item["article_id"]], item["article_id"] in saved),
             "recommendation_score": item["score"], "recommendation_reasons": item["reasons"],
             "entities": item["matched_entities"]}
            for item in ranked if item["article_id"] in rows]


@router.post("/recommendations/reindex")
def reindex_recommendations(db: Session = Depends(get_db)):
    count = ensure_indexed(db)
    return {"indexed_articles": count, "message": "Article topics and entities are up to date."}


@router.get("/news/{article_id}/signals")
def article_signals(article_id: int, db: Session = Depends(get_db)):
    article = db.query(Article).filter_by(id=article_id, is_demo=False).first()
    if not article:
        raise HTTPException(404, "Article not found")
    if not db.query(ArticleEntity).filter_by(article_id=article_id).first() and not db.query(ArticleTopic).filter_by(article_id=article_id).first():
        index_article(db, article); db.commit()
    entities = db.query(ArticleEntity).filter_by(article_id=article_id).all()
    topics = db.query(ArticleTopic).filter_by(article_id=article_id).all()
    followed = {topic_key(t.name) for t in db.query(FollowedTopic).all()}
    return {"entities": [{"name": e.name, "type": e.entity_type, "followed": e.entity_key in followed} for e in entities],
            "topics": [{"name": t.name, "type": t.topic_type, "weight": t.weight} for t in topics]}


@router.post("/sync")
def sync_news():
    return sync_all_feeds()


@router.get("/sync/status")
def sync_status():
    db = SessionLocal()
    try:
        live_count = db.query(Article).filter(Article.is_demo.is_(False)).count()
        demo_count = db.query(Article).filter(Article.is_demo.is_(True)).count()
    finally:
        db.close()
    return {**get_sync_status(), "live_articles": live_count, "legacy_demo_articles_hidden": demo_count}


@router.get("/sources")
def sources():
    from ..global_news_service import provider_status
    return {
        "publisher_feeds": [{"category": f["category"], "publisher": f["publisher"], "feed_url": f["url"]} for f in FEEDS],
        "global_providers": provider_status(),
        "coverage_note": "Global discovery is broad, not exhaustive. Coverage depends on monitored publishers, provider indexing, language availability and free-tier limits.",
    }


@router.get("/sources/status")
def source_status():
    from ..global_news_service import provider_status
    from ..feed_service import get_sync_status
    return {"sync": get_sync_status(), "providers": provider_status(), "publisher_feed_count": len(FEEDS)}
