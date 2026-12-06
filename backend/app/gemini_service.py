import os
import requests
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/"
    f"models/{GEMINI_MODEL}:generateContent"
)


def generate_gemini_text(
    prompt: str,
    max_output_tokens: int = 1000,
    temperature: float = 0.2,
) -> str:
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key or api_key == "YOUR_NEW_API_KEY":
        raise RuntimeError("GEMINI_API_KEY is missing from backend/.env")

    response = requests.post(
        GEMINI_URL,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        json={
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt}],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        },
        timeout=120,
    )

    response.raise_for_status()
    data = response.json()

    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini returned no response candidates")

    parts = candidates[0].get("content", {}).get("parts", [])
    result = "".join(
        part.get("text", "") for part in parts
    ).strip()

    if not result:
        raise RuntimeError("Gemini returned an empty response")

    return result


def generate_gemini_grounded(prompt: str, max_output_tokens: int = 5000) -> dict:
    """Generate text with Google Search grounding and return cited web sources."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "YOUR_NEW_API_KEY":
        raise RuntimeError("GEMINI_API_KEY is missing from backend/.env")

    response = requests.post(
        GEMINI_URL,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        json={
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": max_output_tokens,
            },
        },
        timeout=180,
    )
    response.raise_for_status()
    data = response.json()
    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini Search returned no response candidates")
    candidate = candidates[0]
    parts = candidate.get("content", {}).get("parts", [])
    result = "".join(part.get("text", "") for part in parts).strip()
    if not result:
        raise RuntimeError("Gemini Search returned an empty response")

    metadata = candidate.get("groundingMetadata", {})
    sources = []
    seen = set()
    for chunk in metadata.get("groundingChunks", []):
        web = chunk.get("web", {})
        uri = web.get("uri", "")
        title = web.get("title", uri)
        if uri.startswith("http") and uri not in seen:
            seen.add(uri)
            sources.append({"title": title or uri, "url": uri})
    return {"text": result, "sources": sources}
