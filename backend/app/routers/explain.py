"""AI explanation endpoints (`/detail` is what the UI uses; `/explain` is kept for compatibility)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..explanation_service import ExplainError, generate
from ..models import Article
from ..schemas import ExplainRequest

router = APIRouter(prefix="/api/news", tags=["explain"])


def _run(article_id: int, regenerate: bool, db: Session) -> dict:
    article = db.query(Article).filter_by(id=article_id, is_demo=False).first()
    if not article:
        raise HTTPException(404, "Article not found")
    try:
        return generate(db, article, regenerate=regenerate)
    except ExplainError as exc:
        raise HTTPException(exc.status, exc.detail)


@router.post("/{article_id}/detail")
def detailed_article_summary(article_id: int, payload: Optional[ExplainRequest] = None, regenerate: bool = False,
                             db: Session = Depends(get_db)):
    return _run(article_id, regenerate or bool(payload and payload.regenerate), db)


@router.post("/{article_id}/explain")
def explain(article_id: int, payload: Optional[ExplainRequest] = None, regenerate: bool = False,
            db: Session = Depends(get_db)):
    return _run(article_id, regenerate or bool(payload and payload.regenerate), db)
