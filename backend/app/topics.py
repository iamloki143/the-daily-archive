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

# --- 0.7.0 additions -------------------------------------------------------------------------
# Concept topics (alias prefix "=" means case-sensitive, e.g. "=AI" must be written as AI).
ENTITIES.update({
    "artificial intelligence": (["artificial intelligence", "=AI", "generative ai", "gen ai", "genai", "machine learning",
                                 "large language model", "large language models", "=LLM", "=LLMs", "chatbot", "chatbots",
                                 "deep learning", "neural network", "neural networks"], "Concept", "Technology"),
    "cybersecurity": (["cybersecurity", "cyber security", "cyber-security", "cyberattack", "cyberattacks", "cyber attack",
                       "cyber attacks", "ransomware", "data breach", "malware", "phishing", "zero-day", "zero day", "infosec",
                       "hackers", "hacking"], "Concept", "Technology"),
    "gaming": (["gaming", "video game", "video games", "videogame", "videogames", "esports", "e-sports", "gamers"],
               "Concept", "Entertainment"),
    "rockstar games": (["rockstar games", "rockstar"], "Company", "Entertainment"),
    "global politics": (["global politics", "world politics", "geopolitics", "geopolitical", "international relations"],
                        "Concept", "World Politics"),
    "space exploration": (["space exploration", "space mission", "space missions", "spaceflight", "space flight", "astronaut",
                           "astronauts", "moon landing", "mars mission", "space station"], "Concept", "Earth & Discovery"),
    "indian economy": (["indian economy", "india's economy", "india’s economy", "economy of india", "india economy",
                        "indian gdp", "india's gdp", "india’s gdp", "india gdp"], "Concept", "Stock Market"),
    "take-two": (["take-two", "take two interactive", "take-two interactive"], "Company", "Entertainment"),
})
ENTITIES["real madrid"] = (["real madrid", "real madrid cf", "los blancos"], "Team", "Football")
ENTITIES["manchester united"] = (["manchester united", "manchester utd", "man united", "man utd", "man u", "mufc", "red devils",
                                  "old trafford"], "Team", "Football")
ENTITIES["anthropic"] = (["anthropic", "claude", "claude code", "claude opus", "claude sonnet", "claude haiku", "dario amodei"],
                         "Company", "Technology")
ENTITIES["openai"] = (["openai", "open ai", "chatgpt", "sam altman", "gpt-4", "gpt-4o", "gpt-5"], "Company", "Technology")

# Aliases that are ordinary words/other things as well. They only count when one of the entity's
# CONTEXT terms also appears in the same article, so "claude monet" or "apple pie" do not match.
AMBIGUOUS: dict[str, set[str]] = {
    "anthropic": {"claude"},
    "google": {"gemini", "alphabet"},
    "microsoft": {"copilot"},
    "apple": {"apple"},
    "tottenham": {"spurs"},
    "manchester united": {"man u", "red devils", "old trafford"},
    "champions league": {"ucl"},
    "premier league": {"epl"},
    "arsenal": {"arsenal"},
    "chelsea": {"chelsea"},
    "liverpool": {"liverpool"},
    "barcelona": {"barcelona"},
    "bayern munich": {"bayern"},
    "marvel": {"marvel", "avengers"},
    "fifa world cup": {"world cup"},
    "rockstar games": {"rockstar"},
    "dc studios": {"dc universe"},
}
CONTEXT: dict[str, set[str]] = {
    "anthropic": {"anthropic", "ai", "chatbot", "model", "models", "llm", "openai", "assistant", "artificial intelligence", "amodei"},
    "google": {"google", "ai", "model", "deepmind", "chatbot", "android", "pixel", "pichai", "chrome", "youtube", "search", "alphabet"},
    "microsoft": {"microsoft", "github", "windows", "azure", "365", "ai", "assistant", "office"},
    "apple": {"iphone", "ipad", "mac", "macbook", "ios", "tim cook", "app store", "cupertino", "siri", "vision pro", "apple inc", "tech", "shares", "stock"},
    "tottenham": {"tottenham", "hotspur", "premier league", "football", "north london", "europa league", "champions league"},
    "manchester united": {"united", "utd", "football", "premier league", "fa cup", "europa league", "champions league", "manager", "striker", "manchester"},
    "champions league": {"football", "uefa", "soccer", "knockout", "final", "champions"},
    "premier league": {"football", "premier", "club", "match", "fixtures", "soccer"},
    "arsenal": {"football", "premier league", "gunners", "emirates", "arteta", "champions league", "striker", "match", "goal"},
    "chelsea": {"football", "premier league", "stamford bridge", "blues", "match", "striker", "goal", "fc"},
    "liverpool": {"fc", "football", "anfield", "premier league", "reds", "match", "striker", "goal", "klopp", "slot"},
    "barcelona": {"fc", "football", "la liga", "camp nou", "match", "goal", "champions league", "copa del rey", "real madrid", "barca"},
    "bayern munich": {"munich", "football", "bundesliga", "champions league", "match", "goal"},
    "marvel": {"studios", "film", "movie", "comics", "mcu", "disney", "superhero", "series", "box office", "trailer", "spider-man", "x-men"},
    "fifa world cup": {"fifa", "football", "soccer", "striker", "goalkeeper", "qualifier", "qualifiers", "penalty", "uefa"},
    "rockstar games": {"games", "gta", "red dead", "take-two", "grand theft auto", "video game"},
    "dc studios": {"dc", "comics", "gunn", "superman", "batman", "film", "movie"},
}
# Weaker "related" evidence: products, subsidiaries, parent companies, competitions, characters.
RELATED: dict[str, list[str]] = {
    "openai": ["dall-e", "sora", "microsoft-backed openai"],
    "anthropic": [],
    "google": ["deepmind", "youtube", "android", "waymo", "pixel", "chrome", "gmail", "sundar pichai"],
    "google deepmind": ["alphabet", "google", "alphafold"],
    "microsoft": ["azure", "windows", "xbox", "github", "linkedin", "satya nadella"],
    "apple": ["tim cook", "app store", "macbook", "ipad", "siri", "ios"],
    "nvidia": ["jensen huang", "geforce", "cuda", "blackwell"],
    "tesla": ["elon musk", "cybertruck", "gigafactory"],
    "meta": ["whatsapp", "mark zuckerberg", "threads", "oculus", "meta quest"],
    "manchester united": ["ruben amorim", "erik ten hag", "united fans", "carrington"],
    "real madrid": ["bernabeu", "santiago bernabeu", "santiago bernabéu", "bernabéu"],
    "barcelona": ["camp nou", "la masia"],
    "champions league": ["uefa", "uefa club competitions"],
    "marvel": ["spider-man", "x-men", "iron man", "captain america", "black panther", "guardians of the galaxy", "deadpool", "fantastic four", "thor"],
    "dc studios": ["james gunn", "superman", "batman", "wonder woman", "justice league"],
    "artificial intelligence": ["chatgpt", "openai", "anthropic", "deepmind", "midjourney", "hugging face", "ai model", "ai models"],
    "cybersecurity": ["cisa", "vulnerability", "vulnerabilities", "exploit", "cyber threat", "threat actor"],
    "gaming": ["playstation", "xbox", "nintendo", "steam", "gta", "esport"],
    "rockstar games": ["gta", "gta vi", "gta 6", "grand theft auto", "red dead redemption", "take-two", "take two interactive"],
    "global politics": ["united nations", "un security council", "g20", "g7", "nato", "sanctions", "summit"],
    "space exploration": ["nasa", "isro", "spacex", "esa", "artemis", "james webb", "chandrayaan", "mars rover", "rocket launch"],
    "indian economy": ["rbi", "reserve bank of india", "sensex", "nifty", "rupee", "union budget", "niti aayog", "india's inflation", "india inflation"],
    "isro": ["chandrayaan", "gaganyaan"],
    "nasa": ["artemis", "james webb"],
    "spacex": ["starship", "starlink", "elon musk"],
}
# Demonym/possessive forms folded onto the place name for unknown multi-word topics ("Indian Economy").
DEMONYMS = {"indian": "india", "chinese": "china", "japanese": "japan", "russian": "russia", "ukrainian": "ukraine",
            "israeli": "israel", "iranian": "iran", "british": "britain", "french": "france", "german": "germany",
            "italian": "italy", "spanish": "spain", "brazilian": "brazil", "australian": "australia", "canadian": "canada",
            "turkish": "turkey", "pakistani": "pakistan", "egyptian": "egypt", "nigerian": "nigeria", "korean": "korea",
            "american": "america", "mexican": "mexico", "saudi": "saudi", "african": "africa", "european": "europe",
            "asian": "asia", "palestinian": "palestine", "syrian": "syria", "afghan": "afghanistan"}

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
def _registry() -> dict[str, tuple[list[re.Pattern], list[re.Pattern], list[re.Pattern], list[re.Pattern]]]:
    """key -> (plain patterns, ambiguous patterns, case-sensitive patterns, context patterns)."""
    out = {}
    for key, (aliases, _t, _c) in ENTITIES.items():
        ambiguous = {a.lower() for a in AMBIGUOUS.get(key, set())}
        plain, amb, case = [], [], []
        for a in aliases:
            if a.startswith("="):
                case.append(re.compile(rf"(?<![A-Za-z0-9]){re.escape(a[1:])}(?![A-Za-z0-9])"))
            elif a.lower() in ambiguous:
                amb.append(_alias_regex(a))
            else:
                plain.append(_alias_regex(a))
        ctx = [_alias_regex(c) for c in CONTEXT.get(key, set())]
        out[key] = (plain, amb, case, ctx)
    return out


def entity_label(key: str) -> str:
    return key.title() if key not in {"openai", "nasa", "isro", "la liga", "dc studios"} else {
        "openai": "OpenAI", "nasa": "NASA", "isro": "ISRO", "la liga": "La Liga", "dc studios": "DC Studios"}[key]


def detect_entities(text: str, extra_topics: list[str] | None = None) -> list[str]:
    """Canonical entity keys mentioned in `text` (word-boundary matches only)."""
    original = (text or "").replace("’", "'")
    lowered = original.lower()
    found = []
    for key, (plain, amb, case, ctx) in _registry().items():
        if any(p.search(lowered) for p in plain) or any(p.search(original) for p in case):
            found.append(key)
        elif amb and any(p.search(lowered) for p in amb) and any(c.search(lowered) for c in ctx):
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
