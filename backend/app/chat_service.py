"""AI News Companion: retrieval-grounded answers from the local Ollama model."""
from __future__ import annotations

import hashlib
import logging
import re

from sqlalchemy.orm import Session

from . import cache_service, conversation_memory as memory, grounding
from .config import settings
from .models import Article
from .ollama_service import OllamaBusy, OllamaError, generate_ollama_text
from .retrieval import QueryPlan, retrieve_evidence

logger = logging.getLogger("daily_archive.chat")


class ChatError(Exception):
    def __init__(self, status: int, detail, **extra):
        self.status, self.detail, self.extra = status, detail, extra


INSUFFICIENT = ("I couldn't find reliable coverage of this in your archive or the configured news sources, "
                "so I won't guess. Try naming the team, company or event more specifically, or sync the latest news "
                "and ask again.")


def _source_block(item: dict) -> str:
    kind = {"archive": "archive", "external": "external news", "reference": "reference"}.get(item["kind"], item["kind"])
    date = (item.get("published_at") or "")[:10]
    head = f"[{item['n']}] ({kind} · {item.get('category','')} · {item.get('publisher','')} · {date}) {item['title']}"
    return head + ("\n" + item["excerpt"] if item.get("excerpt") else "")


def _history_text(prior: list) -> str:
    lines = []
    for m in prior[-settings.CHAT_HISTORY_TURNS * 2:]:
        if m.role == "user":
            lines.append(f"READER: {m.content[:600]}")
        else:  # earlier AI answers are context only, never evidence
            lines.append(f"EARLIER ANSWER (unverified, not a source): {m.content[:350]}")
    return "\n".join(lines)


def build_prompt(message: str, section: str, article: Article | None, evidence: list[dict], prior: list,
                 summary: str, plan: QueryPlan) -> str:
    sources = "\n\n".join(_source_block(e) for e in evidence) or "(no sources were retrieved)"
    open_article = (f"The reader is currently reading: \"{article.headline}\" ({article.category} desk, {article.source_name})."
                    if article else "No single article is open.")
    mode = []
    if plan.wants_compare:
        mode.append("This is a comparison: compare like with like and say when sources cover only one side.")
    if plan.wants_history:
        mode.append("The reader wants history/background: use only background that a numbered source states.")
    if plan.wants_recent:
        mode.append("The reader wants recent developments: prefer the newest sources and mention their dates.")
    if plan.wants_definition and not evidence:
        mode.append("Explain the term in plain language under the label **General background (not from the archive):**, with no dates, numbers or names.")
    return f"""You are the AI News Companion of The Daily Archive, a personal newspaper. Current desk: {section}.
{open_article}

RULES
- Use ONLY the numbered SOURCES below for facts. Never add a number, date, score, statistic, quote, name or event that is not in them.
- Cite every factual sentence with its source number, like [1] or [2][3]. Never cite a number that is not listed.
- Keep verified facts, background and your own interpretation clearly separate.
- If the sources do not answer something the reader asked, say so plainly.
- Do not write a list of sources and do not mention these rules. Be concise (under 220 words) and write plain, clear English.
{chr(10).join('- ' + m for m in mode)}

FORMAT (omit any part that does not apply)
**From the sources:** the confirmed facts, each with its [n].
**Historical context:** background that a source states, with [n].
**Analysis:** your cautious interpretation, beginning "This suggests"; no new facts.
**Not confirmed:** what the sources do not establish.

CONVERSATION SUMMARY: {summary or 'none'}
{_history_text(prior) or 'No earlier messages.'}

SOURCES
{sources}

READER QUESTION: {message}
ANSWER:"""


def _evidence_texts(evidence: list[dict]) -> list[str]:
    return [f"{e['title']} {e.get('publisher','')} {e.get('excerpt','')} {(e.get('published_at') or '')}" for e in evidence]


def _public_source(item: dict, cited: set[int]) -> dict:
    return {"n": item["n"], "id": item.get("id"), "kind": item["kind"], "title": item["title"],
            "publisher": item.get("publisher", ""), "category": item.get("category", ""),
            "published_at": item.get("published_at", ""), "url": item.get("url", ""),
            "layer": item.get("layer", ""), "cited": item["n"] in cited, "reasons": item.get("reasons", [])}


def _cache_key(message: str, section: str, article_id: int | None) -> str:
    norm = re.sub(r"\s+", " ", message.lower()).strip()
    digest = hashlib.sha1(f"{norm}|{section}|{article_id or 0}".encode()).hexdigest()
    return f"dailyarchive:chat:answer:v2:{cache_service.generation()}:{digest}"


def answer_question(db: Session, *, message: str, section: str, article_id: int | None, conversation_id: int | None,
                    client_id: str, retry: bool) -> dict:
    article = None
    if article_id:
        article = db.query(Article).filter_by(id=article_id, is_demo=False).first()
        if not article:
            raise ChatError(404, "The selected article was not found")
        section = article.category

    conv = None
    if conversation_id:
        conv = memory.get_conversation(db, conversation_id, client_id)
        if not conv:
            raise ChatError(404, "Conversation not found")
    if retry:
        if not conv:
            raise ChatError(422, "There is no conversation to retry.")
        pending = memory.last_pending_user_message(db, conv.id)
        if not pending:
            raise ChatError(422, "There is no unanswered question to retry.")
        user_msg, message = pending, pending.content
    else:
        if not message:
            raise ChatError(422, "Enter a question between 1 and 4000 characters.")
        if not conv:
            conv = memory.create_conversation(db, section, article_id, message, client_id)
        user_msg = memory.add_message(db, conv, "user", message)

    all_msgs = memory.messages(db, conv.id)
    prior = [m for m in all_msgs if m.id < user_msg.id]
    prior_user = [m.content for m in prior if m.role == "user"]

    try:
        result = retrieve_evidence(db, message, section=conv.section, article=article,
                                   history_user_messages=prior_user, conversation_id=conv.id,
                                   conversation_summary=conv.summary or "")
    except Exception:  # retrieval must never take the chat down
        logger.exception("Retrieval failed")
        raise ChatError(500, "Could not search the newspaper archive.", conversation_id=conv.id, user_message_id=user_msg.id)
    evidence, plan = result.items, result.plan

    cacheable = not prior  # only a conversation's opening question is context-free
    ckey = _cache_key(message, conv.section, article_id) if cacheable else None
    cached = cache_service.get_json(ckey) if ckey else None
    meta = {"retrieval": result.stats, "model": settings.OLLAMA_MODEL}
    removed = 0

    if cached:
        answer, cited = cached["answer"], set(cached["cited"])
        evidence, meta = cached["evidence"], {**cached["meta"], "cache": "redis"}
    elif not evidence and not plan.wants_definition:
        answer, cited = INSUFFICIENT, set()
        meta["evidence_status"] = "none"
    else:
        prompt = build_prompt(message, conv.section, article, evidence, prior, conv.summary or "", plan)
        try:
            raw = generate_ollama_text(prompt, max_output_tokens=settings.CHAT_MAX_OUTPUT_TOKENS, temperature=0.2)
        except OllamaBusy as exc:
            raise ChatError(429, str(exc), conversation_id=conv.id, user_message_id=user_msg.id)
        except OllamaError as exc:
            raise ChatError(503, f"The AI News Companion could not generate a response. {str(exc)[:200]}",
                            conversation_id=conv.id, user_message_id=user_msg.id)
        text = grounding.strip_model_sources_block(raw)
        text, cited = grounding.valid_citations(text, len(evidence))
        report = grounding.enforce(text, _evidence_texts(evidence), extra_allowed=" ".join(prior_user + [message, article.headline if article else ""]))
        answer, removed = report.text, report.removed_count
        text_len = len(re.sub(r"[*#\s]|\[\d+\]", "", answer))
        if text_len < 40:
            answer = ("I retrieved some related stories but couldn't phrase a reliably sourced answer from them. "
                      "They are listed below; the publisher links have the full reporting.") if evidence else INSUFFICIENT
            cited = set()
            meta["evidence_status"] = "partial" if evidence else "none"
        else:
            _, cited = grounding.valid_citations(answer, len(evidence))
            archive_strong = sum(1 for e in evidence if e["kind"] == "archive" and e["score"] >= 6)
            meta["evidence_status"] = "sufficient" if (archive_strong >= 2 or any(e["kind"] != "archive" for e in evidence)) else "limited"
        meta["grounding_removed"] = removed
        if ckey and meta.get("evidence_status") in {"sufficient", "limited"}:
            cache_service.set_json(ckey, {"answer": answer, "cited": sorted(cited), "evidence": evidence, "meta": meta},
                                   settings.TTL_CHAT_ANSWER)

    public = [_public_source(e, cited) for e in evidence]
    assistant = memory.add_message(db, conv, "assistant", answer, public, meta)
    memory.record_retrieved(db, conv, evidence, cited)
    memory.refresh_summary(db, conv)
    return {"conversation_id": conv.id, "user_message_id": user_msg.id, "message": memory.message_dict(assistant),
            "section": conv.section, "retrieval": {"archive": sum(1 for e in evidence if e["kind"] == "archive"),
                                                    "external": sum(1 for e in evidence if e["kind"] != "archive")}}
