"""News feed, topics, categories, search, bookmarks, recommendations, sync."""
import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import cache_service, search_service
from ..config import settings
from ..database import SessionLocal, get_db
from ..deps import require_admin
from ..geo import REGIONS, codes_for_region, normalize_country, normalize_language
from ..models import (Article, ArticleEntity, ArticleTopic, ArticleView, Bookmark, FollowedTopic, Preference, TopicMatch)
from ..news_sources import CATEGORIES, FEEDS
from ..recommendation_service import (backfill_topic, diagnostics, ensure_indexed, index_article, profile_for,
                                      recommendation_mode, recommendations, reindex_all, remove_topic_matches,
                                      sync_topic_matches)
from ..retrieval import related_articles
from ..schemas import TopicCreate
from ..serializers import article_dict, attach_event_ids
from ..sync_manager import get_sync_status, scheduler
from ..text_utils import parse_datetime, utc_iso
from ..topic_matching import match_article
from ..topics import detect_entities, entity_label, topic_key

router = APIRouter(prefix="/api", tags=["news"])
EXPOSE = ["X-Total-Count", "X-Has-More", "X-Recommendation-Mode"]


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


# ----------------------------------------------------------------------------- shared filtering

class NewsFilters:
    """Validated filter set shared by /news, /search and /global/news."""

    def __init__(self, category=None, region=None, country=None, language=None, provider=None, since=None, until=None):
        if category and category not in CATEGORIES:
            raise HTTPException(422, f"Unknown category '{category}'. Choose one of: {', '.join(CATEGORIES)}.")
        self.category = category or None
        self.region = None
        if region and region.strip().lower() != "worldwide":
            match = next((r for r in REGIONS if r.lower() == region.strip().lower()), None)
            if not match:
                raise HTTPException(422, f"Unknown region '{region}'. Choose one of: {', '.join(REGIONS)}.")
            self.region = match
        self.country = None
        if country:
            n = normalize_country(country)
            if not n:
                raise HTTPException(422, f"Unknown country '{country}'. Use an ISO code (e.g. IN) or country name.")
            self.country = n[0]
        self.language = None
        if language:
            n = normalize_language(language)
            if not n:
                raise HTTPException(422, f"Unknown language '{language}'. Use an ISO 639-1 code (e.g. en, es, hi).")
            self.language = n[0]
        if provider and provider not in {"rss", "gdelt", "google_news", "newsdata", "legacy"}:
            raise HTTPException(422, "Unknown provider.")
        self.provider = provider or None
        self.since = self._date(since, "since")
        self.until = self._date(until, "until")

    @staticmethod
    def _date(value, name):
        if not value:
            return None
        dt = parse_datetime(value)
        if dt is None:
            raise HTTPException(422, f"'{name}' must be an ISO-8601 date or date-time.")
        return utc_iso(dt)

    def apply(self, q):
        if self.category:
            q = q.filter(Article.category == self.category)
        if self.region == "India":
            q = q.filter(Article.country_code == "IN")
        elif self.region:
            q = q.filter(Article.region == self.region)
        if self.country:
            q = q.filter(Article.country_code == self.country)
        if self.language:
            q = q.filter(Article.language_code == self.language)
        if self.provider:
            q = q.filter(Article.provider == self.provider)
        if self.since:
            q = q.filter(Article.published_at >= self.since)
        if self.until:
            q = q.filter(Article.published_at <= self.until)
        return q

    def as_dict(self):
        return {"category": self.category, "region": self.region or "Worldwide", "country": self.country,
                "language": self.language, "provider": self.provider, "since": self.since, "until": self.until}


def _like_escape(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _serialize(db: Session, articles: list[Article]) -> list[dict]:
    ids = [a.id for a in articles]
    saved = {b.article_id for b in db.query(Bookmark).filter(Bookmark.article_id.in_(ids)).all()} if ids else set()
    return attach_event_ids(db, [article_dict(a, a.id in saved) for a in articles])


def topic_articles(db: Session, base, topic_name: str) -> list[Article]:
    """Articles for one topic, newest first. Followed topics use the persisted matches; any other
    name is matched on the fly with the same engine (SQL pre-filter, then verification)."""
    followed = db.query(FollowedTopic).filter(func.lower(FollowedTopic.name) == topic_name.lower()).first()
    if followed:
        sync_topic_matches(db)
        return (base.join(TopicMatch, TopicMatch.article_id == Article.id).filter(TopicMatch.topic_id == followed.id)
                .order_by(Article.published_at.desc()).limit(2000).all())
    profile = profile_for(FollowedTopic(name=topic_name, topic_type="", aliases_json="[]"))
    terms = {t.lstrip("=").lower() for t in (*profile.exact, *profile.related)} | {w for g in profile.keyword_groups for w in g}
    clauses = []
    for term in terms:
        if len(term) >= 2:
            p = _like_escape(term)
            clauses.extend([Article.headline.ilike(p, escape="\\"), Article.subheading.ilike(p, escape="\\"),
                            Article.content.ilike(p, escape="\\")])
    if not clauses:
        return []
    rows = base.filter(or_(*clauses)).order_by(Article.published_at.desc()).limit(3000).all()
    return [a for a in rows if match_article(profile, a.headline, a.subheading, a.content)]


# ----------------------------------------------------------------------------- topics

def _topic_dict(t: FollowedTopic, matched: int | None = None, extra: dict | None = None) -> dict:
    prof = profile_for(t)
    d = {"id": t.id, "name": t.name, "type": t.topic_type, "created_at": t.created_at,
         "aliases": [a.lstrip("=") for a in prof.exact][:10], "resolved_entity": prof.entity_key or None,
         "last_discovery_at": t.last_discovery_at or None, "last_discovery_status": t.last_discovery_status or None}
    if matched is not None:
        d["matching_articles"] = matched
    return {**d, **(extra or {})}


@router.get("/topics")
def get_topics(db: Session = Depends(get_db)):
    counts = dict(db.query(TopicMatch.topic_id, func.count(TopicMatch.id)).group_by(TopicMatch.topic_id).all())
    return [_topic_dict(t, counts.get(t.id, 0)) for t in db.query(FollowedTopic).order_by(FollowedTopic.name.asc()).all()]


@router.post("/topics")
def add_topic(payload: TopicCreate, background: BackgroundTasks, db: Session = Depends(get_db)):
    existing = db.query(FollowedTopic).filter(func.lower(FollowedTopic.name) == payload.name.lower()).first()
    if existing:
        raise HTTPException(409, "You are already following this topic.")
    topic = FollowedTopic(name=payload.name, topic_type=payload.type, created_at=datetime.now(timezone.utc).isoformat(),
                          aliases_json=json.dumps(payload.aliases))
    db.add(topic)
    db.commit()
    db.refresh(topic)
    matched = backfill_topic(db, topic)           # every already-archived article is evaluated immediately
    cache_service.bump_generation()
    discovery = "disabled"
    if settings.TOPIC_DISCOVERY_ENABLED and not settings.DISABLE_SCHEDULER:
        background.add_task(_discover_in_background)
        discovery = "queued"
    topic.last_discovery_status = discovery if discovery != "disabled" else "disabled"
    db.commit()
    return _topic_dict(topic, matched, {"discovery": discovery})


def _discover_in_background() -> None:
    """Collect fresh stories for newly followed topics. Runs through the shared scheduler executor, so it
    is serialised with other sync jobs, respects the same rate limits, and never blocks a request."""
    from ..sync_manager import PROVIDERS, _provider_state, run_providers
    db = SessionLocal()
    try:
        _provider_state(db, "topics").next_due_at = ""      # due now even if another job is running
        db.commit()
    finally:
        db.close()
    if not scheduler.busy():
        scheduler.executor.submit(run_providers, ["topics"], "topic")


@router.delete("/topics/{topic_id}")
def remove_topic(topic_id: int, db: Session = Depends(get_db)):
    topic = db.query(FollowedTopic).filter_by(id=topic_id).first()
    if not topic:
        raise HTTPException(404, "Followed topic not found")
    name = topic.name
    removed = remove_topic_matches(db, topic.id)     # its influence on recommendations ends immediately
    db.delete(topic)
    db.commit()
    cache_service.bump_generation()
    return {"removed": name, "removed_matches": removed}


# ----------------------------------------------------------------------------- news

def _paged(response: Response, total: int, offset: int, limit: int) -> None:
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Has-More"] = "true" if offset + limit < total else "false"


@router.get("/news")
def news(response: Response, category: Optional[str] = None, topic: Optional[str] = None, followed_only: bool = False,
         region: Optional[str] = None, country: Optional[str] = None, language: Optional[str] = None,
         provider: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None,
         sort: str = Query(default="latest", pattern="^(latest|oldest)$"),
         limit: int = Query(default=100, ge=1, le=300), offset: int = Query(default=0, ge=0, le=100000),
         db: Session = Depends(get_db)):
    """List stories (a JSON array, for backward compatibility). Totals are in the X-Total-Count header."""
    f = NewsFilters(category, region, country, language, provider, since, until)
    base = f.apply(db.query(Article).filter(Article.is_demo.is_(False)))
    order = Article.published_at.asc() if sort == "oldest" else Article.published_at.desc()
    if topic:
        matched = topic_articles(db, base, topic.strip())
        if sort == "oldest":
            matched.reverse()
        total, articles = len(matched), matched[offset:offset + limit]
    elif followed_only:
        followed = [p.category for p in db.query(Preference).filter_by(followed=True).all()]
        by_id: dict[int, Article] = {}
        if followed:
            for a in base.filter(Article.category.in_(followed)).order_by(Article.published_at.desc()).limit(offset + limit).all():
                by_id[a.id] = a
        if db.query(FollowedTopic.id).first():
            sync_topic_matches(db)
            for a in base.join(TopicMatch, TopicMatch.article_id == Article.id).order_by(Article.published_at.desc()).limit(offset + limit).all():
                by_id.setdefault(a.id, a)
        ordered = sorted(by_id.values(), key=lambda a: a.published_at or "", reverse=(sort != "oldest"))
        total, articles = len(ordered), ordered[offset:offset + limit]
    else:
        total = base.count()
        articles = base.order_by(order).offset(offset).limit(limit).all()
    _paged(response, total, offset, limit)
    return _serialize(db, articles)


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
def search(response: Response, q: str = Query(min_length=1, max_length=200), category: Optional[str] = None,
           region: Optional[str] = None, country: Optional[str] = None, language: Optional[str] = None,
           source: Optional[str] = Query(default=None, max_length=120), since: Optional[str] = None,
           until: Optional[str] = None, sort: str = Query(default="relevance", pattern="^(relevance|date)$"),
           limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0, le=100000),
           db: Session = Depends(get_db)):
    """Relevance-ranked search (JSON array; totals and mode in headers). See app/search_service.py."""
    f = NewsFilters(category, region, country, language, since=since, until=until)
    result = search_service.search(db, q, f, source=source, sort=sort, limit=limit, offset=offset)
    _paged(response, result.total, offset, limit)
    response.headers["X-Search-Mode"] = result.mode
    response.headers["X-Search-Engine"] = result.engine
    if result.expanded_with:
        response.headers["X-Search-Expanded"] = ", ".join(result.expanded_with)[:300].encode("ascii", "ignore").decode()
    items = _serialize(db, result.articles)
    for item in items:
        if item["id"] in result.scores:
            item["search_score"] = result.scores[item["id"]]
    return items


@router.get("/search/diagnostics")
def search_diagnostics(q: str = Query(min_length=1, max_length=200), category: Optional[str] = None,
                       region: Optional[str] = None, country: Optional[str] = None, language: Optional[str] = None,
                       source: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None,
                       db: Session = Depends(get_db)):
    """Why does (or doesn't) a query find something? not_collected / not_indexed / filtered_out / ok."""
    return search_service.diagnose(db, q, NewsFilters(category, region, country, language, since=since, until=until), source)


@router.post("/search/reindex", dependencies=[Depends(require_admin)])
def search_reindex(db: Session = Depends(get_db)):
    return search_service.reindex(db)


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


# ----------------------------------------------------------------------------- recommendations

def _reco_items(db: Session, ranked: list[dict]) -> list[dict]:
    ids = [item["article_id"] for item in ranked]
    rows = {a.id: a for a in db.query(Article).filter(Article.id.in_(ids)).all()} if ids else {}
    saved = {b.article_id for b in db.query(Bookmark).filter(Bookmark.article_id.in_(ids)).all()} if ids else set()
    items = [{**article_dict(rows[i["article_id"]], i["article_id"] in saved),
              "recommendation_score": i["score"], "recommendation_reasons": i["reasons"], "entities": i["matched_entities"],
              "matched_topics": i["matched_topics"], "personalized": i["personalized"],
              "recommendation_reason_details": i["reason_details"], "recommendation_breakdown": i["breakdown"]}
             for i in ranked if i["article_id"] in rows]
    return attach_event_ids(db, items)


@router.get("/recommendations")
def get_recommendations(response: Response, limit: int = Query(default=30, ge=1, le=100),
                        offset: int = Query(default=0, ge=0, le=1000), db: Session = Depends(get_db)):
    """Personalized, explainable feed ranked from follows and reading history (array, backward compatible)."""
    ranked = recommendations(db, limit, offset)
    response.headers["X-Recommendation-Mode"] = recommendation_mode(db)
    return _reco_items(db, ranked)


@router.get("/recommendations/feed")
def recommendation_feed(limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0, le=1000),
                        db: Session = Depends(get_db)):
    ranked = recommendations(db, limit, offset)
    mode = recommendation_mode(db)
    items = _reco_items(db, ranked)
    counts = dict(db.query(TopicMatch.topic_id, func.count(TopicMatch.id)).group_by(TopicMatch.topic_id).all())
    topics = [{"id": t.id, "name": t.name, "matching_articles": counts.get(t.id, 0),
               "last_discovery_status": t.last_discovery_status or None}
              for t in db.query(FollowedTopic).order_by(FollowedTopic.name).all()]
    message = None
    if not items:
        message = {"no_matches": "No stored stories mention your followed topics yet. New stories are searched for and matched automatically.",
                   "recent": "Follow a few topics to personalize this feed.",
                   "personalized": "Nothing in the archive matches your topics and reading history right now."}.get(mode)
    return {"mode": mode, "personalized": mode != "recent", "items": items, "followed_topics": topics,
            "limit": limit, "offset": offset, "message": message}


@router.get("/recommendations/diagnostics")
def recommendation_diagnostics(limit: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db)):
    """Why the feed looks the way it does: resolved topic profiles, match counts, score components."""
    return diagnostics(db, limit)


@router.post("/recommendations/reindex", dependencies=[Depends(require_admin)])
def reindex_recommendations(full: bool = False, db: Session = Depends(get_db)):
    if full:
        result = reindex_all(db)
        return {"indexed_articles": result["indexed"], "topic_matches": result["topic_matches"],
                "message": "Rebuilt entity, topic and followed-topic indexes from scratch."}
    count = ensure_indexed(db)
    stats = sync_topic_matches(db)
    return {"indexed_articles": count, "topic_sync": stats, "message": "Article topics and entities are up to date."}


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
    sync_topic_matches(db)
    rows = (db.query(TopicMatch, FollowedTopic).join(FollowedTopic, FollowedTopic.id == TopicMatch.topic_id)
            .filter(TopicMatch.article_id == article_id).order_by(TopicMatch.strength.desc()).all())
    return {"entities": [{"name": e.name, "type": e.entity_type, "followed": e.entity_key in followed} for e in entities],
            "topics": [{"name": t.name, "type": t.topic_type, "weight": t.weight} for t in topics],
            "followed_topic_matches": [{"topic": t.name, "match_type": m.match_type, "field": m.field,
                                        "matched_term": m.matched_term, "strength": m.strength} for m, t in rows]}


# ----------------------------------------------------------------------------- sync & sources

@router.post("/sync", dependencies=[Depends(require_admin)])
def sync_news(provider: Optional[str] = Query(default=None, description="Comma-separated provider names; default all"),
              wait: bool = Query(default=False, description="Wait for completion (max 120 s). Default: return immediately"),
              db: Session = Depends(get_db)):
    """Start a synchronisation in the background and return immediately. Poll GET /api/sync/status."""
    from ..sync_manager import PROVIDERS
    names = None
    if provider:
        names = [p.strip() for p in provider.split(",") if p.strip()]
        bad = [p for p in names if p not in PROVIDERS]
        if bad:
            raise HTTPException(422, f"Unknown provider(s): {', '.join(bad)}. Choose from: {', '.join(PROVIDERS)}.")
    result = scheduler.trigger(names, wait=wait, timeout=120)
    status = get_sync_status()
    status.pop("provider_status", None)
    message = {"started": "Sync started in the background.", "already_running": "A sync is already running.",
               "completed": status["message"], "error": result.get("message", "Sync failed.")}.get(result["status"], status["message"])
    return {**status, "status": result["status"], "message": message}


@router.get("/sync/status")
def sync_status():
    db = SessionLocal()
    try:
        demo_count = db.query(Article).filter(Article.is_demo.is_(True)).count()
    finally:
        db.close()
    return {**get_sync_status(), "legacy_demo_articles_hidden": demo_count}


@router.get("/sources")
def sources():
    from ..global_news_service import provider_status
    return {
        "publisher_feeds": [{"category": f["category"], "publisher": f["publisher"], "feed_url": f["url"],
                             "country": f["country"], "language": f["language"], "enabled": f.get("enabled", True)} for f in FEEDS],
        "global_providers": provider_status(),
        "coverage_note": "Global discovery is broad, not exhaustive. Coverage depends on monitored publishers, provider indexing, language availability and free-tier limits. GDELT exposes a rolling ~3-month window, so this archive's history starts when it first collected each story.",
    }


@router.get("/sources/status")
def source_status(db: Session = Depends(get_db)):
    from ..global_news_service import provider_status
    from ..sync_manager import provider_overview, source_overview
    return {"sync": get_sync_status(), "providers": provider_status(), "publisher_feed_count": len(FEEDS),
            "provider_health": provider_overview(db), "feeds": source_overview(db)}
