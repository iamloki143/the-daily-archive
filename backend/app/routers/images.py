"""Image enrichment endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..image_service import audit_duplicate_images, enrich_article_image, enrich_batch, effective_image_url, load_blocklist
from ..models import Article

router = APIRouter(prefix="/api", tags=["images"])


@router.post("/news/{article_id}/publisher-image")
def publisher_image(article_id: int, db: Session = Depends(get_db)):
    """Find a validated image for ONE article (used when the browser fails to load its image)."""
    article = db.query(Article).filter_by(id=article_id, is_demo=False).first()
    if not article:
        raise HTTPException(404, "Article not found")
    load_blocklist(db)
    result = enrich_article_image(db, article, force=True)
    if result["found"]:
        return {"image_url": result["image_url"], "found": True, "provider": result["provider"], "credit": result["credit"]}
    return {"image_url": "", "found": False, "provider": "none", "message": "No relevant image was found.",
            "tried": result.get("tried", [])}


@router.post("/images/enrich")
def enrich_images(limit: int = Query(default=24, ge=1, le=100)):
    return enrich_batch(limit)


@router.get("/images/audit")
def image_audit(apply: bool = False, db: Session = Depends(get_db)):
    """Report image health; with ?apply=true also blocklist images shared by unrelated stories."""
    load_blocklist(db)
    applied = audit_duplicate_images(db) if apply else None
    counts = dict(db.query(Article.image_status, func.count(Article.id)).filter(Article.is_demo.is_(False)).group_by(Article.image_status).all())
    visible = sum(1 for a in db.query(Article).filter(Article.is_demo.is_(False)).all() if effective_image_url(a))
    total = db.query(func.count(Article.id)).filter(Article.is_demo.is_(False)).scalar()
    return {"total_articles": total, "with_servable_image": visible, "by_status": counts, "applied": applied}
