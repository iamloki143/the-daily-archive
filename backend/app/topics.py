"""Followed-topic aliases and the entity registry used by retrieval.

Matching is always on word boundaries: the original substring (`ILIKE %ucl%`)
approach made "Champions League" match "nuclear" and "epl" match "people".
"""
from __future__ import annotations

import re
from functools import lru_cache

# canonical key -> (aliases, type, category hint)
ENTITIES: dict[str, tuple[list[str], str, str]] = {
    # Football clubs & competitions
    "manchester united": (["manchester united", "man united", "man utd", "man u", "mufc", "red devils", "old trafford"], "Team", "Football"),
    "manchester city": (["manchester city", "man city", "mcfc"], "Team", "Football"),
    "real madrid": (["real madrid"], "Team", "Football"),
    "barcelona": (["fc barcelona", "barcelona", "barca"], "Team", "Football"),
    "liverpool": (["liverpool fc", "liverpool"], "Team", "Football"),
    "arsenal": (["arsenal"], "Team", "Football"),
    "chelsea": (["chelsea"], "Team", "Football"),
    "tottenham": (["tottenham", "spurs"], "Team", "Football"),
    "bayern munich": (["bayern munich", "bayern"], "Team", "Football"),
    "champions league": (["champions league", "uefa champions league", "ucl"], "Competition", "Football"),
    "la liga": (["la liga", "laliga", "spanish league"], "Competition", "Football"),
    "premier league": (["premier league", "english premier league", "epl"], "Competition", "Football"),
    "womens world cup": (["women's world cup", "womens world cup", "women world cup", "fifa women's world cup", "fifa womens world cup"], "Competition", "Football"),
    "fifa world cup": (["fifa world cup", "men's world cup", "world cup"], "Competition", "Football"),
    "glazer": (["glazer", "glazers", "glazer family"], "Person", "Football"),
    # Indian public figures / historical people (canonical multi-word entities)
    "a p j abdul kalam": (["a.p.j. abdul kalam", "apj abdul kalam", "abdul kalam"], "Person", "India"),
    "narendra modi": (["narendra modi", "pm modi"], "Person", "Indian Politics"),
    "mahatma gandhi": (["mahatma gandhi", "mohandas karamchand gandhi"], "Person", "India"),
    "jawaharlal nehru": (["jawaharlal nehru", "pandit nehru"], "Person", "India"),
    # Technology
    "openai": (["openai", "open ai", "chatgpt", "sam altman"], "Company", "Technology"),
    "anthropic": (["anthropic", "claude"], "Company", "Technology"),
    "google deepmind": (["google deepmind", "deepmind"], "Company", "Technology"),
    "google": (["google", "alphabet", "gemini"], "Company", "Technology"),
    "microsoft": (["microsoft", "copilot"], "Company", "Technology"),
    "nvidia": (["nvidia"], "Company", "Technology"),
    "apple": (["apple", "iphone"], "Company", "Technology"),
    "meta": (["meta platforms", "facebook", "instagram"], "Company", "Technology"),
    "tesla": (["tesla"], "Company", "Technology"),
    # Entertainment
    "marvel": (["marvel", "marvel studios", "mcu", "avengers"], "Entertainment", "Entertainment"),
    "dc studios": (["dc studios", "dceu", "dc universe", "dc comics"], "Entertainment", "Entertainment"),
    "hollywood": (["hollywood", "film industry", "box office"], "Entertainment", "Entertainment"),
    "netflix": (["netflix"], "Company", "Entertainment"),
    "disney": (["disney"], "Company", "Entertainment"),
    # Space & science
    "nasa": (["nasa"], "Organisation", "Earth & Discovery"),
    "isro": (["isro"], "Organisation", "Earth & Discovery"),
    "spacex": (["spacex"], "Company", "Earth & Discovery"),
}

# Followed-topic names the original app already accepted as aliases.
LEGACY_TOPIC_ALIASES = {
    "man united": "manchester united", "open ai": "openai",
}

# Words that point to another newspaper desk (used for cross-section retrieval).
CATEGORY_HINTS: dict[str, str] = {}
for _cat, _words in {
    "Technology": "ai artificial intelligence algorithm algorithms machine learning chatbot llm software tech technology robot robotics data cloud chip chips semiconductor cybersecurity app digital computer automation model models var",
    "Football": "football soccer club clubs striker goalkeeper midfielder transfer transfers manager fixture league premiership",
    "Stock Market": "stock stocks share shares market markets sensex nifty investor investors earnings ipo equities economy",
    "Entertainment": "movie movies film films actor actress cinema streaming series",
    "Earth & Discovery": "space rocket planet asteroid climate earthquake volcano ocean species",
    "Science": "scientist scientists research study vaccine physics biology genome",
    "Indian Politics": "india indian delhi modi bjp parliament lok sabha",
    "World Politics": "election government sanctions war ceasefire diplomat diplomacy president minister treaty nato",
}.items():
    for _w in _words.split():
        CATEGORY_HINTS.setdefault(_w, _cat)


def _alias_regex(alias: str) -> re.Pattern:
    escaped = re.escape(alias.lower()).replace(r"\ ", r"[\s\-]+").replace("'", "['’]?")
    return re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])")


@lru_cache(maxsize=1)
def _registry() -> dict[str, list[re.Pattern]]:
    return {key: [_alias_regex(a) for a in aliases] for key, (aliases, _t, _c) in ENTITIES.items()}


def entity_label(key: str) -> str:
    return key.title() if key not in {"openai", "nasa", "isro", "la liga", "dc studios"} else {
        "openai": "OpenAI", "nasa": "NASA", "isro": "ISRO", "la liga": "La Liga", "dc studios": "DC Studios"}[key]


def detect_entities(text: str, extra_topics: list[str] | None = None) -> list[str]:
    """Canonical entity keys mentioned in `text` (word-boundary matches only)."""
    lowered = (text or "").lower().replace("’", "'")
    found = []
    for key, patterns in _registry().items():
        if any(p.search(lowered) for p in patterns):
            found.append(key)
    # Followed topics that are not in the registry become ad-hoc entities.
    for name in extra_topics or []:
        key = topic_key(name)
        if key not in ENTITIES and key not in found and _alias_regex(key).search(lowered):
            found.append(key)
    # "world cup" alone must not also claim the Women's World Cup (and vice versa).
    if "womens world cup" in found and "fifa world cup" in found:
        if not re.search(r"(?<![a-z])(?<!women's )(?<!womens )(?<!women )world cup", lowered.replace("women's world cup", "").replace("womens world cup", "").replace("women world cup", "")):
            found.remove("fifa world cup")
    return found


def topic_key(name: str) -> str:
    key = re.sub(r"\s+", " ", (name or "").strip().lower().replace("’", "'"))
    return LEGACY_TOPIC_ALIASES.get(key, key)


def topic_terms(name: str) -> list[str]:
    """Aliases for a followed topic (superset of the original TOPIC_ALIASES)."""
    key = topic_key(name)
    if key in ENTITIES:
        terms = ENTITIES[key][0]
    else:
        terms = [key]
    return list(dict.fromkeys(t for t in terms if len(t) >= 2))


def topic_regexes(name: str) -> list[re.Pattern]:
    return [_alias_regex(t) for t in topic_terms(name)]


def text_matches_topic(name: str, *texts: str) -> bool:
    haystack = " ".join(t or "" for t in texts).lower().replace("’", "'")
    return any(p.search(haystack) for p in topic_regexes(name))


def category_hint_for(entity_key: str) -> str | None:
    return ENTITIES[entity_key][2] if entity_key in ENTITIES else None
