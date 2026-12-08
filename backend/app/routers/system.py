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
    return {"status": "ok", "version": settings.APP_VERSION, "redis": cache_service.status(), "ollama": ollama_status()}


@router.get("/cache/status")
def get_cache_status():
    return cache_service.status()


@router.get("/ai/status")
def ai_status():
    return ollama_status()
