"""Global desk: worldwide news with region/country/language filters, developing stories, provider health."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_admin
from ..events import LABEL_NOTE, backfill_events, event_summary, event_timeline, prune_empty_events
from ..geo import COUNTRIES, LANGUAGES, REGIONS, codes_for_region
from ..models import Article, Event, EventArticle, SyncRun
from ..routers.news import NewsFilters, _serialize
from ..sync_manager import provider_overview, run_summary
from ..text_utils import parse_datetime, utc_iso

router = APIRouter(prefix="/api", tags=["world"])

COVERAGE_NOTE = ("Region, country and language come from the provider, the feed configuration or the publisher registry "
                 "(see country_source / language_source on each story). Stories whose source did not state them are left "
                 "unlabelled rather than guessed, so filtered counts can be lower than the archive total.")


def _live(db: Session):
    return db.query(Article).filter(Article.is_demo.is_(False))


@router.get("/global/news")
def global_news(category: Optional[str] = None, region: Optional[str] = None, country: Optional[str] = None,
                language: Optional[str] = None, provider: Optional[str] = None, since: Optional[str] = None,
                until: Optional[str] = None, sort: str = Query(default="latest", pattern="^(latest|oldest)$"),
                limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0, le=100000),
                db: Session = Depends(get_db)):
    """Paginated worldwide news with an envelope: items, total, has_more and the validated filters."""
    f = NewsFilters(category, region, country, language, provider, since, until)
    base = f.apply(_live(db))
    total = base.count()
    order = Article.published_at.asc() if sort == "oldest" else Article.published_at.desc()
    rows = base.order_by(order).offset(offset).limit(limit).all()
    live_total = _live(db).count()
    return {"items": _serialize(db, rows), "total": total, "limit": limit, "offset": offset,
            "has_more": offset + limit < total, "filters": f.as_dict(),
            "coverage": {"articles_total": live_total,
                         "with_country": _live(db).filter(Article.country_code != "").count(),
                         "with_language": _live(db).filter(Article.language_code != "").count(),
                         "note": COVERAGE_NOTE}}


@router.get("/regions")
def regions(db: Session = Depends(get_db)):
    counts = dict(_live(db).filter(Article.region != "").with_entities(Article.region, func.count(Article.id)).group_by(Article.region).all())
    india = _live(db).filter(Article.country_code == "IN").count()
    total = _live(db).count()
    out = [{"name": "Worldwide", "article_count": total, "countries": []}]
    for r in REGIONS[1:]:
        out.append({"name": r, "article_count": india if r == "India" else counts.get(r, 0), "countries": codes_for_region(r)})
    return {"regions": out, "unlabelled_articles": _live(db).filter(Article.region == "").count(), "note": COVERAGE_NOTE}


@router.get("/countries")
def countries(db: Session = Depends(get_db)):
    rows = _live(db).filter(Article.country_code != "").with_entities(Article.country_code, func.count(Article.id)).group_by(Article.country_code).all()
    items = [{"code": c, "name": COUNTRIES.get(c, (c, ""))[0], "region": COUNTRIES.get(c, ("", ""))[1], "article_count": n}
             for c, n in sorted(rows, key=lambda r: -r[1])]
    return {"countries": items, "unlabelled_articles": _live(db).filter(Article.country_code == "").count(), "note": COVERAGE_NOTE}


@router.get("/languages")
def languages(db: Session = Depends(get_db)):
    rows = _live(db).filter(Article.language_code != "").with_entities(Article.language_code, func.count(Article.id)).group_by(Article.language_code).all()
    items = [{"code": c, "name": LANGUAGES.get(c, c), "article_count": n} for c, n in sorted(rows, key=lambda r: -r[1])]
    return {"languages": items, "unlabelled_articles": _live(db).filter(Article.language_code == "").count(), "note": COVERAGE_NOTE}


# ----------------------------------------------------------------------------- developing stories

@router.get("/events")
def list_events(category: Optional[str] = None, region: Optional[str] = None, since: Optional[str] = None,
                min_publishers: int = Query(default=2, ge=1, le=50),
                sort: str = Query(default="latest", pattern="^(latest|largest)$"),
                limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0, le=10000),
                db: Session = Depends(get_db)):
    """Developing stories: the same event reported by several publishers."""
    f = NewsFilters(category=category, region=region)
    q = db.query(Event).filter(Event.publisher_count >= min_publishers)
    if f.category:
        q = q.filter(Event.category == f.category)
    if f.region:
        sub = (db.query(EventArticle.event_id).join(Article, Article.id == EventArticle.article_id))
        sub = sub.filter(Article.country_code == "IN") if f.region == "India" else sub.filter(Article.region == f.region)
        q = q.filter(Event.id.in_(sub))
    if since:
        dt = parse_datetime(since)
        if dt is None:
            raise HTTPException(422, "'since' must be an ISO-8601 date or date-time.")
        q = q.filter(Event.latest_update_at >= utc_iso(dt))
    total = q.count()
    order = (Event.article_count.desc(), Event.latest_update_at.desc()) if sort == "largest" else (Event.latest_update_at.desc(),)
    rows = q.order_by(*order).offset(offset).limit(limit).all()
    items = []
    for ev in rows:
        s = event_summary(ev)
        lead = db.get(Article, ev.title_article_id) if ev.title_article_id else None
        s["image_url"] = None
        if lead is not None:
            from ..serializers import article_dict
            s["image_url"] = article_dict(lead).get("image_url") or None
        items.append(s)
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + limit < total}


@router.get("/events/{event_id}")
def get_event(event_id: int, db: Session = Depends(get_db)):
    ev = db.get(Event, event_id)
    if ev is None:
        raise HTTPException(404, "Developing story not found")
    timeline = event_timeline(db, event_id)
    publishers = {}
    for t in timeline:
        key = t["publisher_domain"] or t["publisher"]
        publishers.setdefault(key, {"name": t["publisher"], "domain": t["publisher_domain"], "country_code": t["country_code"],
                                    "language_code": t["language_code"], "reports": 0})["reports"] += 1
    return {**event_summary(ev), "timeline": timeline, "publishers": list(publishers.values()), "label_note": LABEL_NOTE,
            "method_note": ("Reports are grouped automatically by headline similarity and shared named entities within a "
                            "time window. The event title is one of the publishers' own headlines. Nothing here is "
                            "summarised or rewritten; open each report at its publisher.")}


@router.post("/events/rebuild", dependencies=[Depends(require_admin)])
def rebuild_events(days: int = Query(default=14, ge=1, le=120), db: Session = Depends(get_db)):
    result = backfill_events(db, days=days)
    result["empty_events_pruned"] = prune_empty_events(db)
    return result


# ----------------------------------------------------------------------------- operations

@router.get("/providers")
def providers(db: Session = Depends(get_db)):
    """Per-provider health: status, schedule, failures, quota (never any API key)."""
    return {"providers": provider_overview(db)}


@router.get("/sync/runs")
def sync_runs(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)):
    rows = db.query(SyncRun).order_by(SyncRun.id.desc()).limit(limit).all()
    return {"runs": [run_summary(r) for r in rows]}
