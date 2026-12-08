"""Central, environment-driven configuration.

Every tunable lives here so nothing is hard-coded elsewhere. Values come from
backend/.env (never shipped in the project archive) or the process environment.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    APP_VERSION = "0.5.0"

    # --- storage -----------------------------------------------------------
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./newspaper.db")
    REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    REDIS_RETRY_SECONDS = _int("REDIS_RETRY_SECONDS", 20)

    # --- web ---------------------------------------------------------------
    CORS_ORIGINS = [
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
        if o.strip()
    ]

    # --- Ollama ------------------------------------------------------------
    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:1b")
    OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
    OLLAMA_TIMEOUT = _int("OLLAMA_TIMEOUT", 180)
    OLLAMA_NUM_CTX = _int("OLLAMA_NUM_CTX", 4096)
    # One generation at a time by default: a 1B model on a laptop gains nothing
    # from parallel requests and may run out of memory.
    OLLAMA_MAX_CONCURRENCY = max(1, _int("OLLAMA_MAX_CONCURRENCY", 1))
    OLLAMA_QUEUE_TIMEOUT = _int("OLLAMA_QUEUE_TIMEOUT", 90)
    CHAT_MAX_OUTPUT_TOKENS = _int("CHAT_MAX_OUTPUT_TOKENS", 700)
    EXPLAIN_MAX_OUTPUT_TOKENS = _int("EXPLAIN_MAX_OUTPUT_TOKENS", 700)

    # --- retrieval ---------------------------------------------------------
    RETRIEVAL_LIMIT = _int("RETRIEVAL_LIMIT", 8)            # evidence items given to the model
    RETRIEVAL_EXCERPT_CHARS = _int("RETRIEVAL_EXCERPT_CHARS", 800)
    RETRIEVAL_MIN_RELATIVE_SCORE = _float("RETRIEVAL_MIN_RELATIVE_SCORE", 0.30)
    RETRIEVAL_STRONG_HITS = _int("RETRIEVAL_STRONG_HITS", 3)  # below this, go external
    CHAT_HISTORY_TURNS = _int("CHAT_HISTORY_TURNS", 6)
    EXTERNAL_NEWS_ENABLED = _bool("EXTERNAL_NEWS_ENABLED", True)
    WIKIPEDIA_ENABLED = _bool("WIKIPEDIA_ENABLED", True)
    EXTERNAL_TIMEOUT = _int("EXTERNAL_TIMEOUT", 8)

    # --- cache TTLs (seconds) ---------------------------------------------
    TTL_ARTICLE = _int("TTL_ARTICLE", 7 * 86400)
    TTL_EXPLANATION = _int("TTL_EXPLANATION", 30 * 86400)
    TTL_RETRIEVAL = _int("TTL_RETRIEVAL", 15 * 60)
    TTL_CHAT_ANSWER = _int("TTL_CHAT_ANSWER", 60 * 60)
    TTL_EXTERNAL_NEWS = _int("TTL_EXTERNAL_NEWS", 15 * 60)
    TTL_REFERENCE = _int("TTL_REFERENCE", 24 * 3600)

    # --- images ------------------------------------------------------------
    IMAGE_MIN_WIDTH = _int("IMAGE_MIN_WIDTH", 300)
    IMAGE_MAX_REUSE = _int("IMAGE_MAX_REUSE", 2)
    IMAGE_ENRICH_BATCH = _int("IMAGE_ENRICH_BATCH", 24)
    IMAGE_RETRY_HOURS = _int("IMAGE_RETRY_HOURS", 24)
    IMAGE_COMMONS_FALLBACK = _bool("IMAGE_COMMONS_FALLBACK", True)

    # --- global news providers ---------------------------------------------
    # Optional key: GDELT + publisher RSS work without any credentials.
    NEWSDATA_API_KEY = os.getenv("NEWSDATA_API_KEY", "").strip()

    # --- background jobs ---------------------------------------------------
    DISABLE_SCHEDULER = _bool("DISABLE_SCHEDULER", False)


settings = Settings()
