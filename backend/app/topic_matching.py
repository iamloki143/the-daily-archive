"""Topic profiles and article matching for the recommendation engine.

Any string a user follows becomes a TopicProfile at run time - no per-topic code:

* If the name (or an alias) belongs to the entity registry (app.topics), the registry's aliases,
  related terms (products / parent / subsidiaries / competitions) and ambiguity rules are used.
* Otherwise the profile is built from the name itself, plus any aliases the user supplied.

Evidence tiers (strongest first):
  exact    a name/alias appears (headline 1.0, lead 0.7, body 0.4 + 0.05 per extra mention up to 0.55)
  related  a product/parent/competition term appears (headline 0.5, lead 0.35, body 0.2)
  keyword  every significant word of an unknown multi-word topic appears in the headline (0.55) or lead (0.35)

Ambiguous aliases (e.g. "claude", "apple", "spurs") only count when a context term from the same
article also appears. Short all-caps names ("AI", "UN") are matched case-sensitively.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache

from . import topics as T

LEAD_CHARS = 300
STRENGTH = {
    ("exact", "headline"): 1.0, ("exact", "lead"): 0.7, ("exact", "body"): 0.4,
    ("related", "headline"): 0.5, ("related", "lead"): 0.35, ("related", "body"): 0.2,
    ("keyword", "headline"): 0.55, ("keyword", "lead"): 0.35,
}
BODY_MENTION_BONUS, BODY_MENTION_CAP = 0.05, 0.15
_STOPWORDS = set("a an the of and or in on for to with at by from news latest update updates about vs".split())
PLACEHOLDER = "Open the publisher's original report for the full story."


@dataclass(frozen=True)
class TopicProfile:
    name: str
    key: str
    entity_key: str
    topic_type: str
    exact: tuple[str, ...]
    ambiguous: frozenset[str]
    context: frozenset[str]
    related: tuple[str, ...]
    keyword_groups: tuple[tuple[str, ...], ...]
    hash: str


@dataclass
class Match:
    strength: float
    match_type: str       # exact | related | keyword
    field: str            # headline | lead | body
    term: str
    mentions: int = 1


def _norm_apostrophes(text: str) -> str:
    return (text or "").replace("\u2019", "'")


def _stem(tok: str) -> str:
    tok = T.DEMONYMS.get(tok, tok)
    if tok.endswith("'s"):
        tok = tok[:-2]
    if len(tok) > 5:
        tok = re.sub(r"(ing|ers|er|ed|es|s)$", "", tok)
    elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        tok = tok[:-1]
    return tok


def significant_tokens(name: str) -> list[str]:
    words = re.findall(r"[\w']+", _norm_apostrophes(name).lower())
    return [_stem(w) for w in words if w not in _STOPWORDS and len(w) > 1]


def _variants(name: str) -> list[str]:
    n = re.sub(r"\s+", " ", _norm_apostrophes(name).strip())
    out = [n]
    low = n.lower()
    if low.startswith("the ") and len(low) > 6:
        out.append(n[4:])
    if "&" in n:
        out.append(n.replace("&", "and"))
    if " and " in low:
        out.append(re.sub(r"\band\b", "&", n, flags=re.I))
    if "." in n:
        out.append(n.replace(".", ""))
    return list(dict.fromkeys(v for v in out if len(v) >= 2))


def _alias_in_registry(name_lower: str):
    """[(entity_key, alias, is_ambiguous)] for entities having `name_lower` as an alias."""
    hits = []
    for key, (aliases, _t, _c) in T.ENTITIES.items():
        for a in aliases:
            if a.lstrip("=").lower() == name_lower:
                hits.append((key, a, a.lower() in {x.lower() for x in T.AMBIGUOUS.get(key, set())}))
    return hits


def _related_terms(entity_key: str) -> list[str]:
    terms: list[str] = []
    for item in T.RELATED.get(entity_key, []):
        if item in T.ENTITIES and item != entity_key:
            amb = {x.lower() for x in T.AMBIGUOUS.get(item, set())}
            terms.extend(a for a in T.ENTITIES[item][0] if not a.startswith("=") and a.lower() not in amb)
        else:
            terms.append(item)
    return list(dict.fromkeys(t for t in terms if len(t) >= 2))


@lru_cache(maxsize=512)
def _build(name: str, topic_type: str, user_aliases: tuple[str, ...]) -> TopicProfile:
    key = T.topic_key(name)
    entity_key = key if key in T.ENTITIES else ""
    exact: list[str] = []
    ambiguous: set[str] = set()
    context: set[str] = set()
    related: list[str] = []
    ttype = topic_type
    if not entity_key:
        hits = _alias_in_registry(key)
        if len(hits) == 1:
            ek, alias, is_amb = hits[0]
            if is_amb:      # the user typed an ambiguous alias itself ("Gemini"): keep it ambiguous
                exact, ambiguous, context = [alias], {alias.lower()}, set(T.CONTEXT.get(ek, set()))
            else:
                entity_key = ek
    if entity_key:
        aliases = T.ENTITIES[entity_key][0]
        exact = list(aliases)
        ambiguous = {a.lower() for a in T.AMBIGUOUS.get(entity_key, set())}
        context = set(T.CONTEXT.get(entity_key, set()))
        related = _related_terms(entity_key)
        ttype = ttype or T.ENTITIES[entity_key][1]
    elif not exact:
        for v in _variants(name):
            exact.append(("=" + v) if (v.isupper() and 2 <= len(v) <= 4 and v.isalpha()) else v)
    for a in user_aliases:
        a = (a or "").strip()
        if len(a) >= 2:
            exact.append(a)
    exact = list(dict.fromkeys(exact))
    groups: tuple[tuple[str, ...], ...] = ()
    if not entity_key:
        toks = significant_tokens(name)
        if len(toks) >= 2:
            groups = (tuple(dict.fromkeys(toks)),)
    payload = json.dumps([exact, sorted(ambiguous), sorted(context), related, groups], sort_keys=True)
    return TopicProfile(name=name, key=key, entity_key=entity_key, topic_type=ttype or "Other", exact=tuple(exact),
                        ambiguous=frozenset(ambiguous), context=frozenset(context), related=tuple(related),
                        keyword_groups=groups, hash=hashlib.sha1(payload.encode()).hexdigest()[:16])


def build_profile(name: str, topic_type: str = "", user_aliases: list[str] | None = None) -> TopicProfile:
    return _build((name or "").strip(), topic_type or "", tuple(user_aliases or ()))


# ----------------------------------------------------------------------------- matching

@lru_cache(maxsize=2048)
def _compile(terms: tuple[str, ...]) -> re.Pattern | None:
    parts = []
    for t in sorted(set(terms), key=len, reverse=True):
        t = _norm_apostrophes(t)
        parts.append(re.escape(t.lower()).replace(r"\ ", r"[\s\-]+").replace("'", "'?"))
    if not parts:
        return None
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])")


@lru_cache(maxsize=2048)
def _compile_case(terms: tuple[str, ...]) -> re.Pattern | None:
    if not terms:
        return None
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(t) for t in sorted(set(terms), key=len, reverse=True)) + r")(?![A-Za-z0-9])")


def _find(profile_terms: tuple[str, ...], text: str, original: str) -> tuple[str, int]:
    """(first matched term, number of matches) over plain (lowercase) and '='-prefixed (case-sensitive) terms."""
    plain = tuple(t for t in profile_terms if not t.startswith("="))
    case = tuple(t[1:] for t in profile_terms if t.startswith("="))
    best, count = "", 0
    rx = _compile(plain)
    if rx:
        ms = list(rx.finditer(text))
        if ms:
            first = ms[0]
            # show the publisher's own casing when the lowercase copy is index-aligned with the original
            best = original[first.start():first.end()] if len(original) == len(text) else first.group(0)
            count = len(ms)
    rc = _compile_case(case)
    if rc:
        ms = list(rc.finditer(original))
        if ms:
            best = best or ms[0].group(0)
            count += len(ms)
    return best, count


def split_fields(headline: str, subheading: str, content: str) -> tuple[str, str, str]:
    content = "" if (content or "").strip() == PLACEHOLDER else (content or "")
    lead = f"{subheading or ''} {content[:LEAD_CHARS]}".strip()
    return headline or "", lead, content[LEAD_CHARS:]


def match_article(profile: TopicProfile, headline: str, subheading: str = "", content: str = "") -> Match | None:
    """Strongest evidence that this article is about the topic, or None."""
    fields = dict(zip(("headline", "lead", "body"), split_fields(headline, subheading, content)))
    originals = {k: _norm_apostrophes(v) for k, v in fields.items()}
    lowered = {k: v.lower() for k, v in originals.items()}
    whole = " ".join(lowered.values())

    best: Match | None = None

    def consider(m: Match) -> None:
        nonlocal best
        if best is None or m.strength > best.strength:
            best = m

    # --- exact aliases (ambiguous ones need context from the same article)
    plain_exact = tuple(a for a in profile.exact if a.lower() not in profile.ambiguous)
    amb_exact = tuple(a for a in profile.exact if a.lower() in profile.ambiguous)
    ctx_ok = False
    if amb_exact and profile.context:
        ctx_rx = _compile(tuple(profile.context))
        ctx_ok = bool(ctx_rx and ctx_rx.search(whole))
    usable = plain_exact + (amb_exact if ctx_ok else ())
    total_mentions, first_hit = 0, None
    for fname in ("headline", "lead", "body"):
        term, n = _find(usable, lowered[fname], originals[fname])
        if n:
            total_mentions += n
            if first_hit is None:
                first_hit = (fname, term)
    if first_hit:
        fname, term = first_hit
        strength = STRENGTH[("exact", fname)]
        if fname == "body":
            strength += min(BODY_MENTION_CAP, BODY_MENTION_BONUS * (total_mentions - 1))
        consider(Match(round(strength, 3), "exact", fname, term, total_mentions))

    # --- related (products / parent / competitions)
    if profile.related and (best is None or best.strength < STRENGTH[("related", "headline")]):
        for fname in ("headline", "lead", "body"):
            term, n = _find(profile.related, lowered[fname], originals[fname])
            if n:
                consider(Match(STRENGTH[("related", fname)], "related", fname, term, n))
                break

    # --- keyword groups for unknown multi-word topics (headline/lead only)
    if profile.keyword_groups and (best is None or best.strength < STRENGTH[("keyword", "headline")]):
        for fname in ("headline", "lead"):
            stems = {_stem(w) for w in re.findall(r"[\w']+", lowered[fname])}
            for group in profile.keyword_groups:
                if all(g in stems for g in group):
                    consider(Match(STRENGTH[("keyword", fname)], "keyword", fname, " ".join(group), 1))
                    break
            if best is not None and best.match_type == "keyword":
                break
    return best
