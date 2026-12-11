import json

from .models import Article


def _country_name(code: str) -> str:
    from .geo import COUNTRIES
    return COUNTRIES.get((code or "").upper(), ("", ""))[0]


def _language_name(code: str) -> str:
    from .geo import LANGUAGES
    return LANGUAGES.get((code or "").lower(), "")


def attach_event_ids(db, items: list[dict]) -> list[dict]:
    """One batched query: fill `event_id` for a list of serialized articles."""
    from .models import EventArticle
    ids = [i["id"] for i in items if i.get("id") is not None]
    if not ids:
        return items
    mapping = dict(db.query(EventArticle.article_id, EventArticle.event_id).filter(EventArticle.article_id.in_(ids)).all())
    for i in items:
        i["event_id"] = mapping.get(i["id"])
    return items


def parse_json(value: str, default):
    try:
        return json.loads(value) if value else default
    except (TypeError, ValueError):
        return default


def article_dict(a: Article, bookmarked: bool = False, views: int | None = None) -> dict:
    from .image_service import effective_image_url  # local import: image_service imports models
    data = {
        "id": a.id,
        "category": a.category,
        "headline": a.headline,
        "subheading": a.subheading,
        "content": a.content,
        "image_url": effective_image_url(a),
        "image_credit": a.image_credit or "",
        "image_source": a.image_source or "",
        "image_status": a.image_status or "unchecked",
        "source_name": a.source_name,
        "source_url": a.source_url,
        "source_country": a.source_country or _country_name(a.country_code),
        "language": a.language or _language_name(a.language_code),
        "published_at": a.published_at,
        "event_date": a.event_date,
        "ai_explanation": a.ai_explanation,
        "detailed_summary": a.detailed_summary if (a.explanation_version or 0) >= 2 else "",
        "detailed_summary_basis": a.detailed_summary_basis,
        "detailed_summary_sources": parse_json(a.detailed_summary_sources, []),
        "is_video": a.is_video,
        "is_demo": a.is_demo,
        "bookmarked": bookmarked,
        # --- 0.7.0 additive fields (legacy rows return empty/null for what was never recorded) ---
        "publisher_domain": a.publisher_domain or None,
        "provider": a.provider or None,
        "via": a.via or None,
        "country_code": a.country_code or None,
        "region": a.region or None,
        "language_code": a.language_code or None,
        "country_source": a.country_source or None,
        "language_source": a.language_source or None,
        "date_basis": a.date_basis or None,
        "article_type": a.article_type or "report",
        "first_ingested_at": a.first_ingested_at or None,
        "last_ingested_at": a.last_ingested_at or None,
        "latest_update_at": a.latest_update_at or None,
        "event_id": None,
    }
    if views is not None:
        data["view_count"] = views
    return data
