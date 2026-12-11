from fastapi import APIRouter

from .. import cache_service
from ..config import settings
from ..ollama_service import ollama_status

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health():
    return {"status": "ok", "app": "The Daily Archive", "version": settings.APP_VERSION}


@router.get("/health/deep")
def deep_health():
    """Database, scheduler/provider and optional-service status. `degraded` means the app serves requests
    but something needs attention (database unreachable, every provider failing)."""
    from sqlalchemy import text
    from ..database import SessionLocal
    from ..models import Article
    from ..sync_manager import get_sync_status, provider_overview
    db_info: dict = {"ok": False}
    providers: list = []
    sync: dict = {}
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        db_info = {"ok": True, "live_articles": db.query(Article).filter(Article.is_demo.is_(False)).count()}
        providers = provider_overview(db)
        sync = get_sync_status()
    except Exception as exc:       # database unreachable/broken: report degraded, log the detail server-side only
        import logging
        logging.getLogger("daily_archive").warning("deep health: database check failed: %s", exc)
        db_info = {"ok": False, "error": type(exc).__name__}
    finally:
        db.close()
    enabled = [p for p in providers if p["enabled"]]
    all_failing = bool(enabled) and all(p["status"] == "failed" for p in enabled if p["provider"] != "maintenance")
    status = "ok" if db_info["ok"] and not all_failing else "degraded"
    return {"status": status, "version": settings.APP_VERSION, "database": db_info, "redis": cache_service.status(),
            "ollama": ollama_status(), "scheduler": {"enabled": not settings.DISABLE_SCHEDULER, "running": sync.get("running"),
                                                     "last_success_at": sync.get("last_success_at")},
            "providers": {p["provider"]: p["status"] for p in providers}}


@router.get("/cache/status")
def get_cache_status():
    return cache_service.status()


@router.get("/ai/status")
def ai_status():
    return ollama_status()
