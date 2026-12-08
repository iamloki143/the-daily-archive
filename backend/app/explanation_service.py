"""Source-grounded article explanations ("What happened / Why it matters / ...").

Facts may only come from (1) the publisher's own text (full page when it can be
read, otherwise the RSS excerpt) and (2) a few clearly separate related reports
retrieved from the archive. Numbers, quotes and names that are not present in
that material are removed before anything is stored or shown. The Sources list
is built by the server from what was actually used, never by the model.
"""
from __future__ import annotations

import json
import logging
import re

from sqlalchemy.orm import Session

from . import cache_service, grounding
from .article_enrichment import extract_publisher_page
from .config import settings
from .conversation_memory import now_iso
from .models import Article
from .ollama_service import OllamaBusy, OllamaError, generate_ollama_text
from .retrieval import PLACEHOLDER_EXCERPT, related_articles, stems

logger = logging.getLogger("daily_archive.explain")
EXPLANATION_VERSION = 2
FULL_PAGE_MIN_CHARS = 700
HEADINGS = ("What happened?", "Why does it matter?", "Background", "What happens next?")


class ExplainError(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail


def _cache_key(article: Article) -> str:
    return f"dailyarchive:explain:v{EXPLANATION_VERSION}:{article.id}:{article.updated_at or 'x'}"


def _payload(article: Article, provider: str, cached: bool = False) -> dict:
    from .serializers import parse_json
    from .image_service import effective_image_url
    return {"summary": article.detailed_summary, "basis": article.detailed_summary_basis or "basis not recorded",
            "sources": parse_json(article.detailed_summary_sources, []), "provider": provider, "cached": cached,
            "image_url": effective_image_url(article), "generated_at": article.explanation_at,
            "explanation": article.detailed_summary}


def _headline_overlap(headline: str, text: str) -> float:
    a, b = set(stems(headline, True)), set(stems(text, True))
    return len(a & b) / len(a | b) if a and b else 0.0


def _material(article: Article) -> tuple[str, str, bool]:
    """(source_text, basis, is_full_page). Raises ExplainError when only a headline exists."""
    page_text = ""
    try:
        page_text = (extract_publisher_page(article.source_url).get("article_text") or "").strip()
    except Exception as exc:
        logger.info("Publisher page unavailable for %s: %s", article.id, str(exc)[:80])
    if len(page_text) >= FULL_PAGE_MIN_CHARS:
        return page_text, "full publisher page", True
    excerpt = (article.content or "").strip()
    if excerpt == PLACEHOLDER_EXCERPT or len(excerpt) < 40 or _headline_overlap(article.headline, excerpt) >= 0.85:
        raise ExplainError(422, "The publisher feed supplied only a headline for this story, so there is not enough "
                                "source material to explain it without guessing. Open the publisher's report instead.")
    return excerpt, "RSS excerpt only", False


def _related_context(db: Session, article: Article, thin: bool) -> list[dict]:
    """Up to two related archive reports, used only when the main material is thin."""
    if not thin:
        return []
    try:
        return [r for r in related_articles(db, article, limit=2) if len(r.get("excerpt", "")) > 60]
    except Exception:
        logger.exception("Related-context lookup failed")
        return []


def _prompt(article: Article, source_text: str, basis: str, full: bool, related: list[dict], avoid: set[str]) -> str:
    length = ("Write 150-250 words." if full else
              "The material is only a short feed excerpt: write at most 110 words, use at most the sections that the excerpt supports, "
              "and say that the full report is at the publisher.")
    rel = "\n\n".join(f"[R{i}] {r['publisher']} — {r['title']}: {r['excerpt']}" for i, r in enumerate(related, 1))
    rel_block = (f"\nRELATED REPORTS (separate stories from the same newspaper; use only for Background and cite as [R1], [R2]):\n{rel}\n"
                 if rel else "")
    avoid_block = (f"\nYour previous attempt used details that are NOT in the material: {', '.join(sorted(avoid))}. Do not mention them.\n"
                   if avoid else "")
    return f"""You are a careful newspaper explainer. Make the publisher's report easier to understand; do not add reporting.

RULES
1. The PUBLISHER MATERIAL is the only authority for what happened. Never add numbers, dates, scores, statistics, quotes, names, financial figures or historical claims that are not written in it.
2. Copy numbers and names exactly as written. Never calculate or guess.
3. If something is not stated, leave it out. Mark any prediction as "may" or "could" and never present it as confirmed.
4. Keep the publisher's claims unchanged; attribute opinions to the source. Do not repeat the article sentence by sentence.
5. Use plain language. Write Markdown with ## headings, chosen only from: What happened? / Why does it matter? / Background / What happens next? Use only the headings you can support. Do not write a Sources section.
{length}
{avoid_block}
HEADLINE: {article.headline}
PUBLISHER: {article.source_name}
MATERIAL BASIS: {basis}
PUBLISHER MATERIAL:
{source_text[:9000]}
END OF PUBLISHER MATERIAL
{rel_block}
Write the explanation now."""


def _clean_headings(text: str) -> str:
    text = re.sub(r"^```[a-z]*\n|\n```$", "", text.strip())
    text = grounding.strip_model_sources_block(text)
    # normalise heading syntax (#, ###, **Heading**) to "## Heading"
    out = []
    for line in text.splitlines():
        bare = re.sub(r"^[#\s*]+|[*\s:]+$", "", line)
        match = next((h for h in HEADINGS if bare.lower().rstrip("?") == h.lower().rstrip("?")), None)
        out.append(f"## {match}" if match else line)
    return "\n".join(out).strip()


def generate(db: Session, article: Article, regenerate: bool = False) -> dict:
    """Return the explanation payload, generating (and persisting) it if needed."""
    key = _cache_key(article)
    if not regenerate:
        hit = cache_service.get_json(key)
        if hit:
            return {**hit, "provider": "redis_cache", "cached": True}
        if article.explanation_version >= EXPLANATION_VERSION and article.detailed_summary:
            payload = _payload(article, "sqlite_cache", cached=True)
            cache_service.set_json(key, payload, settings.TTL_EXPLANATION)
            return payload
    else:
        cache_service.delete(key)

    source_text, basis, full = _material(article)
    related = _related_context(db, article, thin=not full or len(source_text) < 1200)
    evidence_texts = [article.headline, article.subheading or "", source_text, article.source_name or ""] + \
                     [f"{r['title']} {r['excerpt']}" for r in related]

    avoid: set[str] = set()
    best = None
    for attempt in range(2):
        try:
            raw = generate_ollama_text(_prompt(article, source_text, basis, full, related, avoid),
                                       max_output_tokens=settings.EXPLAIN_MAX_OUTPUT_TOKENS, temperature=0.1)
        except OllamaBusy as exc:
            raise ExplainError(429, str(exc))
        except OllamaError as exc:
            raise ExplainError(503, f"Could not create a source-grounded explanation. {str(exc)[:200]}")
        text = _clean_headings(raw)
        text, cited = grounding.valid_citations(text, 0)  # model may not cite plain numbers
        text = re.sub(r"\[R(\d+)\]", lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(related) else "", text)
        report = grounding.enforce(text, evidence_texts)
        best = report
        if not report.unsupported:
            break
        avoid = set(report.unsupported[:8])  # retry once, telling the model exactly what to omit
    assert best is not None
    body = best.text
    if len(re.sub(r"[#*\s]|\[R\d+\]", "", body)) < 50:
        raise ExplainError(422, "The model could not produce an explanation that stays within the publisher's material. "
                                "Open the original report, or try regenerating.")

    used = sorted({int(n) for n in re.findall(r"\[R(\d+)\]", body)})
    sources = [{"label": "Publisher report", "title": article.headline, "publisher": article.source_name,
                "url": article.source_url, "kind": "publisher", "id": article.id}]
    for n in used:
        r = related[n - 1]
        sources.append({"label": f"Related report {n}", "title": r["title"], "publisher": r["publisher"],
                        "url": r["url"], "kind": "archive", "id": r["id"]})
    body = re.sub(r"\[R(\d+)\]", lambda m: f"[{1 + used.index(int(m.group(1))) + 1}]" if int(m.group(1)) in used else "", body)

    article.detailed_summary = body
    article.detailed_summary_basis = basis
    article.detailed_summary_sources = json.dumps(sources, ensure_ascii=False)
    article.explanation_version = EXPLANATION_VERSION
    article.explanation_at = now_iso()
    article.ai_explanation = body  # keeps the legacy /explain field consistent
    db.commit()
    payload = _payload(article, "ollama")
    payload["grounding_removed"] = best.removed_count
    cache_service.set_json(key, {k: v for k, v in payload.items() if k != "grounding_removed"}, settings.TTL_EXPLANATION)
    return payload
