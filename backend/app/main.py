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
import logging.handlers
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import cache_service
from .category_classifier import classify_article
from .config import settings
from .conversation_memory import now_iso
from .database import SessionLocal
from .sync_manager import scheduler
from .migrations import run_migrations
from .models import Article, Preference
from .news_sources import CATEGORIES
from .routers import chat, explain, images, news, system, world

logger = logging.getLogger("daily_archive")


def configure_logging() -> None:
    """Console logging always; rotating files too when LOG_DIR is set (persist it in production)."""
    level = getattr(logging, settings.LOG_LEVEL, logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(level)
    if not any(getattr(h, "_daily_archive", False) for h in root.handlers):
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        stream._daily_archive = True        # type: ignore[attr-defined]
        root.addHandler(stream)
        if settings.LOG_DIR:
            os.makedirs(settings.LOG_DIR, exist_ok=True)
            fileh = logging.handlers.RotatingFileHandler(os.path.join(settings.LOG_DIR, "daily-archive.log"),
                                                         maxBytes=10_000_000, backupCount=5, encoding="utf-8")
            fileh.setFormatter(fmt)
            fileh._daily_archive = True     # type: ignore[attr-defined]
            root.addHandler(fileh)
    for noisy in ("urllib3", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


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
    configure_logging()
    init_state()
    await scheduler.start()       # one controlled asyncio task; recovers interrupted runs from a previous crash
    try:
        yield
    finally:
        await scheduler.stop()    # interrupts waits, cancels the loop, does not leave threads spinning


app = FastAPI(title="The Daily Archive API", version=settings.APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Has-More", "X-Recommendation-Mode"],
)


@app.exception_handler(RequestValidationError)
async def validation_handler(_request: Request, exc: RequestValidationError):
    """Return a readable string in `detail` (the UI shows it directly)."""
    first = exc.errors()[0] if exc.errors() else {}
    message = str(first.get("msg", "Invalid request")).removeprefix("Value error, ")
    if first.get("type") == "string_too_long":
        message = "Enter a question between 1 and 4000 characters." if "message" in first.get("loc", ()) else message
    return JSONResponse(status_code=422, content={"detail": message, "code": "invalid_request", "errors": [
        {"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()]})


@app.exception_handler(StarletteHTTPException)
async def http_handler(_request: Request, exc: StarletteHTTPException):
    """Every error body has `detail` and a stable `code`. Structured details (e.g. the chat API's
    {conversation_id, message}) are passed through unchanged because the UI depends on them."""
    detail = exc.detail if exc.detail is not None else "Request failed"
    code = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
            409: "conflict", 422: "invalid_request", 429: "rate_limited"}.get(exc.status_code, "error")
    return JSONResponse(status_code=exc.status_code, content={"detail": detail, "code": code}, headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def unhandled_handler(_request: Request, exc: Exception):
    logger.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Check the server log.", "code": "internal_error"})


for module in (system, news, world, chat, explain, images):
    app.include_router(module.router)
