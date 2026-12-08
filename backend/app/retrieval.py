"""Relevance-ranked, layered retrieval over the local newspaper (+ external sources).

Pipeline
    1. analyse the question (entities, facets/desks, intent, follow-up context)
    2. Layer 1  current context  : open article, current section, conversation
    3. Layer 2  newspaper memory : whole archive, view counts, bookmarks, earlier citations
    4. Layer 3  new information  : Google News RSS / Wikipedia, only when useful
    5. deduplicate, gate by relevance, cap at RETRIEVAL_LIMIT

Ranking is IDF-weighted field scoring plus entity/phrase signals. Entities in the
question are *hard anchors*: a Manchester United question only returns articles
that actually mention Manchester United, never "generic football" or politics.
Memory signals (views, bookmarks) are small multipliers that can never promote an
article that has no textual relevance.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import cache_service
from .config import settings
from .models import Article, ArticleView, Bookmark, ConversationArticle, FollowedTopic
from .topics import CATEGORY_HINTS, detect_entities, entity_label

logger = logging.getLogger("daily_archive.retrieval")

PLACEHOLDER_EXCERPT = "Open the publisher's original report for the full story."

STOPWORDS = set("""
a about above after again against all also am an and any are aren't as at be because been before being below between both
but by can could did do does doing down during each few for from further had has have having he her here hers him his how
i if in into is it its itself just me more most my no nor not now of off on once only or other our out over own same she
should so some such than that the their theirs them then there these they this those through to too under until up very
was we were what when where which while who whom why will with would you your yours
tell explain please give show find let know want like need get got make made say said says think thing things
compare comparison versus vs difference differences related article articles story stories news latest recent recently
today currently current happening happen happened happens going go goes change changing changed changes work works
way ways much many really actually still ever even yet one two new old
""".split())
_TOKEN = re.compile(r"[a-z0-9]+")
_FOLLOWUP_PRONOUNS = {"it", "he", "she", "they", "them", "his", "her", "their", "its", "that", "this", "those", "these", "there", "him"}

RE_HISTORY = re.compile(r"\b(histor\w*|origin(?:s)?|evol\w+|timeline|background|over the years|founded|founding|takeover|era|legacy|first ever|began|started|led to|lead up|previous(?:ly)?|used to|when did|how did .* (?:start|begin))\b|\b(?:19|20)\d{2}\b", re.I)
RE_COMPARE = re.compile(r"\b(compar\w*|versus|vs\.?|difference(?:s)? between|differ|better than|similar(?:ities)?)\b", re.I)
RE_RECENT = re.compile(r"\b(latest|today|recent(?:ly)?|current(?:ly)?|right now|this week|this month|breaking|update|updates|now)\b", re.I)
RE_DEFINE = re.compile(r"\b(what(?:'s| is| are| does)\b.*\b(?:mean|stand for)|meaning of|define|definition|terminology|jargon|explain (?:the )?(?:term|word|phrase)|what is an? |stands? for)\b", re.I)
RE_RELATED = re.compile(r"\b(related (?:articles|stories|news)|other (?:articles|stories)|find (?:me )?(?:articles|stories)|more (?:on|about) )\b", re.I)


def stem(token: str) -> str:
    t = token
    if len(t) > 4 and t.endswith("ies"):
        t = t[:-3] + "y"
    elif len(t) > 5 and t.endswith("ing"):
        t = t[:-3]
    elif len(t) > 4 and t.endswith("ed"):
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        t = t[:-1]
    if len(t) > 4 and t.endswith("e"):
        t = t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    lowered = (text or "").lower().replace("’", "'")
    lowered = re.sub(r"'s\b", "", lowered)
    return _TOKEN.findall(lowered)


def stems(text: str, drop_stop: bool = False) -> list[str]:
    out = []
    for tok in tokenize(text):
        if drop_stop and (tok in STOPWORDS or (len(tok) < 3 and tok not in CATEGORY_HINTS)):
            continue
        out.append(stem(tok))
    return out


def _age_days(published_at: str) -> float:
    try:
        dt = datetime.fromisoformat((published_at or "").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except Exception:
        return 365.0


def usable_excerpt(article_content: str) -> str:
    text = (article_content or "").strip()
    return "" if text == PLACEHOLDER_EXCERPT else text


# ---------------------------------------------------------------------------
# Index (in-memory, rebuilt only when the archive changes)
# ---------------------------------------------------------------------------
@dataclass
class Doc:
    id: int
    category: str
    headline: str
    subheading: str
    source_name: str
    source_url: str
    published_at: str
    content: str
    title_set: frozenset
    sub_set: frozenset
    body_set: frozenset
    title_seq: str
    body_seq: str
    entities: frozenset
    title_entities: frozenset
    updated_at: str = ""


class ArticleIndex:
    def __init__(self, docs: list[Doc], signature):
        self.docs = {d.id: d for d in docs}
        self.signature = signature
        self.n = max(1, len(docs))
        df: Counter = Counter()
        for d in docs:
            df.update(d.title_set | d.sub_set | d.body_set)
        self.df = df

    def idf(self, term: str) -> float:
        d = self.df.get(term, 0)
        return math.log(1 + (self.n - d + 0.5) / (d + 0.5))


_index: ArticleIndex | None = None
_index_lock = threading.Lock()


def _signature(db: Session, topic_names: list[str]):
    count, max_id, max_updated = db.query(func.count(Article.id), func.max(Article.id), func.max(Article.updated_at)).filter(Article.is_demo.is_(False)).one()
    return (count, max_id, max_updated, cache_service.generation(), tuple(sorted(topic_names)))


def get_index(db: Session) -> ArticleIndex:
    global _index
    topic_names = [t.name for t in db.query(FollowedTopic.name).all()]
    sig = _signature(db, topic_names)
    with _index_lock:
        if _index is not None and _index.signature == sig:
            return _index
        rows = db.query(Article).filter(Article.is_demo.is_(False)).all()
        docs = []
        for a in rows:
            body = usable_excerpt(a.content)[:3000]
            title_ents = frozenset(detect_entities(a.headline, topic_names))
            docs.append(Doc(
                id=a.id, category=a.category, headline=a.headline or "", subheading=a.subheading or "",
                source_name=a.source_name or "", source_url=a.source_url or "", published_at=a.published_at or "",
                content=body,
                title_set=frozenset(stems(a.headline, True)), sub_set=frozenset(stems(a.subheading, True)),
                body_set=frozenset(stems(body, True)),
                title_seq=" " + " ".join(stems(a.headline)) + " ", body_seq=" " + " ".join(stems(body)) + " ",
                entities=frozenset(detect_entities(f"{a.headline} {a.subheading} {body}", topic_names)) | title_ents,
                title_entities=title_ents, updated_at=a.updated_at or "",
            ))
        _index = ArticleIndex(docs, sig)
        return _index


def reset_index() -> None:
    global _index
    with _index_lock:
        _index = None


# ---------------------------------------------------------------------------
# Query analysis
# ---------------------------------------------------------------------------
@dataclass
class QueryPlan:
    raw: str
    terms: list[str] = field(default_factory=list)          # distinctive stems
    raw_words: list[str] = field(default_factory=list)      # unstemmed distinctive words (for external queries)
    phrases: list[str] = field(default_factory=list)        # adjacent stem bigrams as " a b "
    entities: list[str] = field(default_factory=list)       # hard anchors from the question itself
    inherited_entities: list[str] = field(default_factory=list)  # from history / open article
    facets: dict[str, set] = field(default_factory=dict)    # desk -> terms that point to that desk
    is_followup: bool = False
    wants_history: bool = False
    wants_compare: bool = False
    wants_recent: bool = False
    wants_definition: bool = False
    wants_related: bool = False
    refers_to_article: bool = False

    def cache_signature(self) -> str:
        parts = [",".join(sorted(self.terms)), ",".join(sorted(self.entities)), ",".join(sorted(self.inherited_entities)),
                 str(self.wants_recent), str(self.wants_history)]
        return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def analyze_query(message: str, *, history_user_messages: list[str] | None = None, article: Article | None = None,
                  summary: str = "", topic_names: list[str] | None = None) -> QueryPlan:
    history_user_messages = history_user_messages or []
    topic_names = topic_names or []
    plan = QueryPlan(raw=message)
    words = tokenize(message)
    distinct = [w for w in words if w not in STOPWORDS and (len(w) >= 3 or w in CATEGORY_HINTS)]
    plan.raw_words = list(dict.fromkeys(distinct))
    plan.terms = list(dict.fromkeys(stem(w) for w in distinct))
    plan.entities = detect_entities(message, topic_names)
    pronouns = sum(1 for w in words if w in _FOLLOWUP_PRONOUNS)
    plan.refers_to_article = bool(re.search(r"\b(this|the) (article|story|report|piece|news)\b|\bthis (?:one|news)\b", message, re.I))
    plan.is_followup = bool(history_user_messages) and (len(plan.terms) <= 2 or pronouns > 0 and len(plan.terms) <= 4 or re.match(r"\s*(and|but|so|what about|how about|why|how so)\b", message, re.I) is not None) and not plan.entities
    plan.wants_history = bool(RE_HISTORY.search(message))
    plan.wants_compare = bool(RE_COMPARE.search(message)) or len(plan.entities) >= 2
    plan.wants_recent = bool(RE_RECENT.search(message))
    plan.wants_definition = bool(RE_DEFINE.search(message))
    plan.wants_related = bool(RE_RELATED.search(message))

    if plan.is_followup or (not plan.entities and not plan.terms):
        # Layer-1 context: resolve the follow-up against recent turns, summary and open article.
        context = " ".join(history_user_messages[-2:]) + " " + summary
        inherited = detect_entities(context, topic_names)
        if not inherited and article is not None:
            inherited = detect_entities(article.headline, topic_names)
        plan.inherited_entities = inherited
        carry = [w for w in tokenize(" ".join(history_user_messages[-1:])) if w not in STOPWORDS and len(w) >= 3]
        for w in carry[:6]:
            s = stem(w)
            if s not in plan.terms:
                plan.terms.append(s)
                plan.raw_words.append(w)
        if article is not None and not plan.entities and not inherited:
            for w in [w for w in tokenize(article.headline) if w not in STOPWORDS and len(w) >= 4][:5]:
                s = stem(w)
                if s not in plan.terms:
                    plan.terms.append(s)
                    plan.raw_words.append(w)
    elif plan.refers_to_article and article is not None:
        plan.inherited_entities = detect_entities(article.headline, topic_names)
        for w in [w for w in tokenize(article.headline) if w not in STOPWORDS and len(w) >= 4][:6]:
            s = stem(w)
            if s not in plan.terms:
                plan.terms.append(s)
                plan.raw_words.append(w)

    # Facets: which desks do the question's words point at?
    for w in distinct:
        cat = CATEGORY_HINTS.get(w)
        if cat:
            plan.facets.setdefault(cat, set()).add(stem(w))
    for key in plan.entities:
        from .topics import category_hint_for
        cat = category_hint_for(key)
        if cat:
            plan.facets.setdefault(cat, set())
    # Phrases (adjacent distinctive words) strengthen exact-topic matches.
    sig = [stem(w) for w in words if w not in STOPWORDS]
    plan.phrases = list(dict.fromkeys(f" {a} {b} " for a, b in zip(sig, sig[1:]) if a != b))[:6]
    return plan


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
@dataclass
class Scored:
    doc: Doc
    score: float
    matched: int
    entity_hits: int
    reasons: list[str] = field(default_factory=list)


def _score_doc(doc: Doc, idx: ArticleIndex, terms: list[str], phrases: list[str], entities: list[str],
               soft_entities: list[str]) -> Scored | None:
    s, matched = 0.0, 0
    for t in terms:
        w = 3.0 if t in doc.title_set else 2.0 if t in doc.sub_set else 1.0 if t in doc.body_set else 0.0
        if w:
            matched += 1
            s += idx.idf(t) * w
    for p in phrases:
        if p in doc.title_seq:
            s += 4.0
        elif p in doc.body_seq:
            s += 2.0
    ent_hits = 0
    for e in entities:
        if e in doc.title_entities:
            s += 10.0; ent_hits += 1
        elif e in doc.entities:
            s += 5.0; ent_hits += 1
    for e in soft_entities:
        if e in doc.title_entities:
            s += 4.0; ent_hits += 1
        elif e in doc.entities:
            s += 2.0; ent_hits += 1
    # Hard anchors -----------------------------------------------------------
    if entities and ent_hits == 0:
        return None
    if not entities and soft_entities and not terms and ent_hits == 0:
        return None
    if not entities:
        needed = 1 if len(terms) <= 2 else max(2, math.ceil(len(terms) * 0.5))
        if matched < min(needed, len(terms) or 1) and ent_hits == 0:
            return None
    if s <= 0:
        return None
    return Scored(doc, s, matched, ent_hits)


@dataclass
class Memory:
    views: dict[int, int] = field(default_factory=dict)
    bookmarks: set[int] = field(default_factory=set)
    conversation_refs: set[int] = field(default_factory=set)


def load_memory(db: Session, conversation_id: int | None) -> Memory:
    views = {v.article_id: v.view_count for v in db.query(ArticleView).order_by(ArticleView.view_count.desc()).limit(300).all()}
    marks = {b.article_id for b in db.query(Bookmark).all()}
    refs: set[int] = set()
    if conversation_id:
        refs = {r.article_id for r in db.query(ConversationArticle).filter_by(conversation_id=conversation_id).all()}
    return Memory(views, marks, refs)


def _boost(item: Scored, plan: QueryPlan, section: str, article: Article | None, memory: Memory,
           article_entities: frozenset) -> float:
    d, s = item.doc, item.score
    if section and d.category.lower() == section.lower():
        s *= 1.15
        item.reasons.append("current section")
    if article is not None and d.id != article.id and (article_entities & d.entities):
        s *= 1.10
        item.reasons.append("related to open article")
    age = _age_days(d.published_at)
    if plan.wants_recent:
        s *= 0.7 + 0.3 * math.exp(-age / 10)
    elif not (plan.wants_history or plan.wants_definition):
        s *= 0.9 + 0.1 * math.exp(-age / 45)
    views = memory.views.get(d.id, 0)
    if views:
        s *= 1 + min(0.15, 0.04 * math.log2(1 + views))
        item.reasons.append("frequently read")
    if d.id in memory.bookmarks:
        s *= 1.08
        item.reasons.append("bookmarked")
    if d.id in memory.conversation_refs and plan.is_followup:
        s *= 1.10
        item.reasons.append("earlier in this conversation")
    return s


def _rank(idx: ArticleIndex, terms, phrases, entities, soft, plan, section, article, memory, *, categories=None,
          exclude: set[int] | None = None, article_entities=frozenset(), tag="") -> list[Scored]:
    out = []
    for doc in idx.docs.values():
        if exclude and doc.id in exclude:
            continue
        if categories and doc.category not in categories:
            continue
        scored = _score_doc(doc, idx, terms, phrases, entities, soft)
        if not scored:
            continue
        if tag:
            scored.reasons.append(tag)
        scored.score = _boost(scored, plan, section, article, memory, article_entities)
        out.append(scored)
    out.sort(key=lambda x: (x.score, x.doc.published_at), reverse=True)
    if not out:
        return out
    floor = max(2.5, out[0].score * settings.RETRIEVAL_MIN_RELATIVE_SCORE)
    return [o for o in out if o.score >= floor]


# ---------------------------------------------------------------------------
# Evidence objects
# ---------------------------------------------------------------------------
def _doc_to_evidence(item: Scored, layer: str) -> dict:
    d = item.doc
    return {
        "id": d.id, "kind": "archive", "layer": layer, "title": d.headline, "publisher": d.source_name,
        "category": d.category, "published_at": d.published_at, "url": d.source_url,
        "excerpt": (d.subheading + " " + d.content).strip()[:settings.RETRIEVAL_EXCERPT_CHARS],
        "score": round(item.score, 2), "reasons": item.reasons,
    }


def _title_key(title: str) -> frozenset:
    return frozenset(stems(re.sub(r"\s[-–|]\s[^-–|]{2,40}$", "", title or ""), True))


def _similar(a: frozenset, b: frozenset, threshold=0.8) -> bool:
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= threshold


def dedupe(items: list[dict]) -> list[dict]:
    seen_urls, seen_titles, out = set(), [], []
    for it in items:
        url = re.sub(r"[?#].*$", "", it.get("url") or "").rstrip("/").lower()
        key = _title_key(it.get("title", ""))
        if (url and url in seen_urls) or any(_similar(key, k) for k in seen_titles):
            continue
        if url:
            seen_urls.add(url)
        seen_titles.append(key)
        out.append(it)
    return out


def _external_relevant(item: dict, plan: QueryPlan, topic_names: list[str]) -> bool:
    blob = f"{item.get('title','')} {item.get('excerpt','')}"
    if plan.entities or plan.inherited_entities:
        wanted = set(plan.entities or plan.inherited_entities)
        return bool(wanted & set(detect_entities(blob, topic_names)))
    blob_stems = set(stems(blob, True))
    terms = [t for t in plan.terms if t]
    if not terms:
        return False
    hits = sum(1 for t in terms if t in blob_stems)
    return hits >= max(1, math.ceil(len(terms) * 0.5))


@dataclass
class RetrievalResult:
    items: list[dict]
    plan: QueryPlan
    stats: dict


def retrieve_evidence(db: Session, message: str, *, section: str = "", article: Article | None = None,
                      history_user_messages: list[str] | None = None, conversation_id: int | None = None,
                      conversation_summary: str = "", allow_external: bool = True) -> RetrievalResult:
    topic_names = [t.name for t in db.query(FollowedTopic.name).all()]
    plan = analyze_query(message, history_user_messages=history_user_messages, article=article,
                         summary=conversation_summary, topic_names=topic_names)

    cache_key = (f"dailyarchive:ret:{cache_service.generation()}:"
                 f"{hashlib.sha1(f'{plan.cache_signature()}|{section}|{article.id if article else 0}|{conversation_id if plan.is_followup else 0}|{allow_external}'.encode()).hexdigest()}")
    cached = cache_service.get_json(cache_key)
    if cached:
        cached["stats"]["cache"] = "redis"
        return RetrievalResult(cached["items"], plan, cached["stats"])

    idx = get_index(db)
    memory = load_memory(db, conversation_id)
    soft = plan.inherited_entities
    article_entities = frozenset(detect_entities(article.headline, topic_names)) if article else frozenset()
    pool: dict[int, tuple[Scored, str]] = {}
    stats = {"layers": {}, "plan": {"entities": plan.entities, "inherited": plan.inherited_entities,
                                     "terms": plan.terms[:10], "desks": sorted(plan.facets),
                                     "followup": plan.is_followup}}

    def add(scored: list[Scored], layer: str, limit: int):
        n = 0
        for s in scored[:limit]:
            if s.doc.id not in pool or s.score > pool[s.doc.id][0].score:
                pool[s.doc.id] = (s, layer)
            n += 1
        return n

    # Layer 1 — current context -------------------------------------------------
    current_included = False
    if article is not None and article.id in idx.docs:
        cur = _score_doc(idx.docs[article.id], idx, plan.terms, plan.phrases, plan.entities, soft)
        if cur or plan.refers_to_article or plan.is_followup:
            doc = idx.docs[article.id]
            item = cur or Scored(doc, 6.0, 0, 0)
            item.reasons.append("open article")
            item.score = max(item.score, 1.0) * 1.2
            pool[doc.id] = (item, "current")
            current_included = True
    section_hits = _rank(idx, plan.terms, plan.phrases, plan.entities, soft, plan, section, article, memory,
                         categories={section} if section else None, exclude={article.id} if article else None,
                         article_entities=article_entities, tag="section")
    stats["layers"]["section"] = add(section_hits, "section", 6)

    # Layer 2 — newspaper memory / whole paper -----------------------------------
    paper_hits = _rank(idx, plan.terms, plan.phrases, plan.entities, soft, plan, section, article, memory,
                       exclude={article.id} if article else None, article_entities=article_entities, tag="paper")
    stats["layers"]["paper"] = add(paper_hits, "paper", settings.RETRIEVAL_LIMIT)
    cross = 0
    if len(plan.facets) >= 2 or (plan.facets and section not in plan.facets and plan.terms):
        for desk, facet_terms in plan.facets.items():
            if not facet_terms or desk == section:   # the current desk was already searched first
                continue
            hits = _rank(idx, sorted(facet_terms), [], [], [], plan, section, article, memory, categories={desk},
                         exclude={article.id} if article else None, article_entities=article_entities,
                         tag=f"cross-section: {desk}")
            cross += add(hits, "cross", 3)
    stats["layers"]["cross_section"] = cross
    stats["layers"]["memory_signals"] = sum(1 for s, _ in pool.values() if {"frequently read", "bookmarked", "earlier in this conversation"} & set(s.reasons))

    local_items = [(s, layer) for s, layer in pool.values()]
    local_items.sort(key=lambda x: (x[1] == "current", x[0].score), reverse=True)
    selected = _select(local_items, plan, settings.RETRIEVAL_LIMIT, section)
    evidence = [_doc_to_evidence(s, layer) for s, layer in selected]
    strong = sum(1 for e in evidence if e["score"] >= 6.0)

    # Layer 3 — new information ------------------------------------------------
    external: list[dict] = []
    if allow_external and (plan.terms or plan.entities or plan.inherited_entities):
        from . import external_sources
        entity_names = [entity_label(e) for e in (plan.entities or plan.inherited_entities)]
        query_words = entity_names + [w for w in plan.raw_words if not any(w in n.lower() for n in entity_names)]
        ext_query = " ".join(dict.fromkeys(query_words[:8])).strip()
        if ext_query:
            if settings.EXTERNAL_NEWS_ENABLED and (strong < settings.RETRIEVAL_STRONG_HITS or plan.wants_recent):
                external += [e for e in external_sources.search_google_news(ext_query, limit=6) if _external_relevant(e, plan, topic_names)][:4]
            ref_targets = entity_names[:2] if (plan.entities and len(plan.entities) >= 2) else [ext_query]
            if settings.WIKIPEDIA_ENABLED and (plan.wants_history or plan.wants_definition or plan.wants_compare or strong < 2):
                for target in ref_targets:
                    external += [e for e in external_sources.search_wikipedia(target, limit=2) if _external_relevant(e, plan, topic_names)][:1]
    stats["layers"]["external"] = len(external)
    combined = dedupe(evidence + external)
    # keep archive evidence first, then external, within the overall cap
    combined = combined[: settings.RETRIEVAL_LIMIT + (2 if external else 0)]
    for n, item in enumerate(combined, 1):
        item["n"] = n
    stats["archive_strong"] = strong
    result = {"items": combined, "stats": stats}
    cache_service.set_json(cache_key, result, settings.TTL_RETRIEVAL)
    return RetrievalResult(combined, plan, stats)


def _select(items: list[tuple[Scored, str]], plan: QueryPlan, limit: int, section: str = "") -> list[tuple[Scored, str]]:
    """Greedy top-N with coverage guarantees per entity and per desk facet."""
    chosen: list[tuple[Scored, str]] = []
    ids: set[int] = set()
    for it in items:
        if len(chosen) >= limit:
            break
        chosen.append(it)
        ids.add(it[0].doc.id)
    def ensure(predicate, minimum=2):
        have = sum(1 for s, _ in chosen if predicate(s.doc))
        if have >= minimum:
            return
        for it in items:
            if it[0].doc.id in ids or not predicate(it[0].doc):
                continue
            # replace the lowest-ranked item that is not protected
            for victim in range(len(chosen) - 1, -1, -1):
                if not predicate(chosen[victim][0].doc) and chosen[victim][1] != "current":
                    ids.discard(chosen[victim][0].doc.id)
                    chosen[victim] = it
                    ids.add(it[0].doc.id)
                    break
            have += 1
            if have >= minimum:
                return
    if plan.wants_compare and len(plan.entities) >= 2:
        for e in plan.entities:
            ensure(lambda d, e=e: e in d.entities)
    if len(plan.facets) >= 2:
        for desk, facet_terms in plan.facets.items():
            if desk != section and facet_terms:
                ensure(lambda d, desk=desk: d.category == desk, 2)
    return sorted(chosen, key=lambda x: (x[1] == "current", x[0].score), reverse=True)


def related_articles(db: Session, article: Article, limit: int = 5) -> list[dict]:
    """Stories related to `article`, anchored on shared entities, then rare shared terms."""
    plan = analyze_query(article.headline, article=None, topic_names=[t.name for t in db.query(FollowedTopic.name).all()])
    idx = get_index(db)
    memory = load_memory(db, None)
    ents = frozenset(plan.entities)
    ranked = _rank(idx, plan.terms, plan.phrases, plan.entities, [], plan, article.category, article, memory,
                   exclude={article.id}, article_entities=ents, tag="related")
    ev = dedupe([_doc_to_evidence(s, "related") for s in ranked[: limit * 3]])
    return ev[:limit]
