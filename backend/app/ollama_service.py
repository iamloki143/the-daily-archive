"""Configurable local Ollama client with bounded concurrency.

Generation is serialised through a semaphore so a low-memory laptop is never
asked to run several model calls at once. Callers get clear exception types.
"""
import threading

import requests

from .config import settings

# Backwards-compatible module constants (older code imported these names).
OLLAMA_URL = settings.OLLAMA_URL
OLLAMA_MODEL = settings.OLLAMA_MODEL
OLLAMA_KEEP_ALIVE = settings.OLLAMA_KEEP_ALIVE

_slots = threading.BoundedSemaphore(settings.OLLAMA_MAX_CONCURRENCY)


class OllamaError(RuntimeError):
    """Generation failed (unreachable, bad status, empty reply)."""


class OllamaBusy(OllamaError):
    """Another generation is running and the queue wait timed out."""


def generate_ollama_text(prompt: str, max_output_tokens: int = 1200, temperature: float = 0.2,
                         timeout: int | None = None) -> str:
    timeout = timeout or settings.OLLAMA_TIMEOUT
    if not _slots.acquire(timeout=settings.OLLAMA_QUEUE_TIMEOUT):
        raise OllamaBusy("The local model is busy with another request. Please try again in a moment.")
    try:
        response = requests.post(
            settings.OLLAMA_URL,
            json={
                "model": settings.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "keep_alive": settings.OLLAMA_KEEP_ALIVE,
                "options": {
                    "temperature": temperature,
                    "top_p": 0.85,
                    "num_predict": max_output_tokens,
                    "num_ctx": settings.OLLAMA_NUM_CTX,
                },
            },
            timeout=timeout,
        )
        response.raise_for_status()
        result = (response.json().get("response") or "").strip()
    except requests.Timeout as exc:
        raise OllamaError(f"The local model did not answer within {timeout}s.") from exc
    except requests.ConnectionError as exc:
        raise OllamaError("Could not reach Ollama. Is `ollama serve` running?") from exc
    except requests.RequestException as exc:
        raise OllamaError(f"Ollama returned an error: {str(exc)[:160]}") from exc
    except ValueError as exc:
        raise OllamaError("Ollama returned an unreadable response.") from exc
    finally:
        _slots.release()
    if not result:
        raise OllamaError("Ollama returned an empty response")
    return result


def ollama_status() -> dict:
    """Cheap reachability probe used by /api/ai/status (never raises)."""
    base = settings.OLLAMA_URL.split("/api/")[0]
    try:
        tags = requests.get(base + "/api/tags", timeout=2)
        tags.raise_for_status()
        names = [m.get("name", "") for m in tags.json().get("models", [])]
        wanted = settings.OLLAMA_MODEL
        return {"reachable": True, "model": wanted,
                "model_installed": any(n == wanted or n.split(":")[0] == wanted.split(":")[0] and wanted in n or n == wanted + ":latest" for n in names)}
    except Exception as exc:
        return {"reachable": False, "model": settings.OLLAMA_MODEL, "model_installed": False, "error": str(exc)[:120]}
