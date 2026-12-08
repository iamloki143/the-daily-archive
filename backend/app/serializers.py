import json

from .models import Article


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
        "source_country": a.source_country or "",
        "language": a.language or "",
        "published_at": a.published_at,
        "event_date": a.event_date,
        "ai_explanation": a.ai_explanation,
        "detailed_summary": a.detailed_summary if (a.explanation_version or 0) >= 2 else "",
        "detailed_summary_basis": a.detailed_summary_basis,
        "detailed_summary_sources": parse_json(a.detailed_summary_sources, []),
        "is_video": a.is_video,
        "is_demo": a.is_demo,
        "bookmarked": bookmarked,
    }
    if views is not None:
        data["view_count"] = views
    return data
