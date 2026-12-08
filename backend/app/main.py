"""The Daily Archive API (FastAPI).

Routes live in `app/routers`, business logic in the service modules:
    retrieval.py          layered, relevance-ranked retrieval
    chat_service.py       AI News Companion
    explanation_service.py  source-grounded article explanations
    conversation_memory.py  durable conversations (SQLite)
    image_service.py      per-article image validation / assignment
    cache_service.py      optional Redis cache
    ollama_service.py     local LLM client
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import cache_service
from .category_classifier import classify_article
from .config import settings
from .conversation_memory import now_iso
from .database import SessionLocal
from .feed_service import start_scheduler, stop_scheduler
from .migrations import run_migrations
from .models import Article, Preference
from .news_sources import CATEGORIES
from .routers import chat, explain, images, news, system

logger = logging.getLogger("daily_archive")


def reclassify_existing_articles() -> int:
    """Re-run the classifier on live stories (fixes older feed-level mislabels)."""
    db = SessionLocal()
    try:
        changed = 0
        for article in db.query(Article).filter(Article.is_demo.is_(False)).all():
            category = classify_article(headline=article.headline, subheading=article.subheading,
                                        content=article.content, fallback=article.category)
            if category != article.category:
                article.category = category
                article.updated_at = now_iso()
                changed += 1
        if changed:
            db.commit()
            cache_service.bump_generation()
        return changed
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_state() -> None:
    from .image_service import audit_duplicate_images, load_blocklist
    run_migrations()  # additive only: never drops or rewrites user data
    db = SessionLocal()
    try:
        for category in CATEGORIES:
            if not db.query(Preference).filter_by(category=category).first():
                db.add(Preference(category=category, followed=True))
        db.commit()
    finally:
        db.close()
    reclassify_existing_articles()
    db = SessionLocal()
    try:
        load_blocklist(db)
        audit_duplicate_images(db)  # DB-only: stop serving one image shared by unrelated stories
    except Exception:
        db.rollback()
        logger.exception("Image audit failed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_state()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="The Daily Archive API", version=settings.APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_handler(_request: Request, exc: RequestValidationError):
    """Return a readable string in `detail` (the UI shows it directly)."""
    first = exc.errors()[0] if exc.errors() else {}
    message = str(first.get("msg", "Invalid request")).removeprefix("Value error, ")
    if first.get("type") == "string_too_long":
        message = "Enter a question between 1 and 4000 characters." if "message" in first.get("loc", ()) else message
    return JSONResponse(status_code=422, content={"detail": message, "errors": [
        {"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()]})


for module in (system, news, chat, explain, images):
    app.include_router(module.router)
