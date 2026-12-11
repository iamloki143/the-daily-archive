"""Conservative language detection with no third-party dependency.

Used ONLY when neither the provider nor the feed configuration supplied a language. It
returns None (rather than a guess) when the text is short, mixed, or the evidence is not
clearly in favour of one language. Detected values are stored with language_source='detected'.
"""
from __future__ import annotations

import re

MIN_LATIN_LETTERS = 40     # "sufficient text": roughly a long headline plus a short excerpt
MIN_LATIN_WORDS = 7
MIN_DENSE_CHARS = 10       # CJK / Hangul etc. carry more information per character

_SCRIPTS = {
    "latin": r"A-Za-zÀ-ÖØ-öø-ɏḀ-ỿ",
    "cyrillic": r"Ѐ-ӿ",
    "arabic": r"؀-ۿݐ-ݿ",
    "devanagari": r"ऀ-ॿ",
    "han": r"一-鿿㐀-䶿",
    "kana": r"぀-ヿ",
    "hangul": r"가-힣ᄀ-ᇿ",
    "thai": r"฀-๿",
    "greek": r"Ͱ-Ͽ",
    "hebrew": r"֐-׿",
    "tamil": r"஀-௿",
    "telugu": r"ఀ-౿",
    "kannada": r"ಀ-೿",
    "malayalam": r"ഀ-ൿ",
    "bengali": r"ঀ-৿",
    "gujarati": r"઀-૿",
    "gurmukhi": r"਀-੿",
}
_SCRIPT_RE = {name: re.compile(f"[{rng}]") for name, rng in _SCRIPTS.items()}
_UNIQUE_SCRIPT_LANG = {"thai": "th", "greek": "el", "hebrew": "he", "tamil": "ta", "telugu": "te", "kannada": "kn",
                       "malayalam": "ml", "bengali": "bn", "gujarati": "gu", "gurmukhi": "pa", "hangul": "ko"}

_STOP = {
    "en": "the of and to in is that for it as with was on are by this be from at or have an not but they his her their has will were been which more".split(),
    "es": "el la de que y en los del se las por un para con no una su al lo como más pero sus le ya o este sí porque esta entre cuando muy sin sobre también".split(),
    "fr": "le la les de des du et en un une que qui dans pour pas sur au avec ce il elle se son ses est sont par plus mais ou nous vous ont été cette".split(),
    "de": "der die das und in den von zu mit sich des auf für ist im dem nicht ein eine als auch es an werden aus er hat dass sie nach wird bei".split(),
    "pt": "o a os as de do da dos das em um uma que e para com não por mais se na no nas nos ao à como mas foi são seu sua ou ser também".split(),
    "it": "il lo la i gli le di del della dei delle e in un una che per con non si da sono è come più ma al alla anche suo sua nel nella".split(),
    "nl": "de het een van en in is dat op te zijn voor met die niet aan er ook als bij maar om uit door naar worden dit".split(),
    "id": "yang dan di ini itu dengan untuk dari dalam tidak akan pada juga ke karena ada oleh sebagai atau telah mereka saat adalah".split(),
    "tr": "ve bir bu için ile de da çok daha olarak gibi en ama kadar sonra olan ise ya her değil üzerinde".split(),
    "sv": "och i att det som en på är av för med har den till inte om ett men de var från sig så kan".split(),
    "da": "og i at det som en på er af for med har den til ikke om et men de var fra sig så kan".split(),
    "no": "og i at det som en på er av for med har den til ikke om et men de var fra seg så kan".split(),
    "pl": "i w nie na z do to się że jest o jak po ale co tak za od przez dla czy już tylko być był".split(),
    "ro": "și în de la a cu pe că este un o din nu pentru care sunt mai se să dar ca au fost".split(),
    "cs": "a v je se na že s z do to o ale jak by pro po k byl být nebo které už jako".split(),
    "hu": "a az és hogy nem is egy van meg de már csak volt ez el még mint ki fel".split(),
    "fi": "ja on ei että se oli mutta kuin tai myös joka hän ovat sen kun nyt vain".split(),
    "ru": "и в не на что я с он как это по но к из у за от так для же все его она был бы то о".split(),
    "uk": "і в не на що я з він як це по але до із у за від так для же все його вона був би то про".split(),
    "bg": "и в не на че с е за се от да като но по това са към си или при те който".split(),
    "sr": "и у не на да се је са за од као али то су његов она био ће или при".split(),
    "hi": "है के की में और का से को पर यह कि एक ने भी इस था हैं कर तो थे लिए जो नहीं".split(),
    "mr": "आहे आणि या च्या मध्ये व हे की ते त्यांनी होते केली असे करण्यात एक पण".split(),
    "ne": "छ र को मा लाई हो यो पनि ले भएको गर्न एक थियो तर".split(),
    "ar": "في من على إلى أن هذا هذه التي الذي عن مع كان لا ما هو قال بعد كل أو لم قد ذلك".split(),
    "fa": "در از به که این را با است برای آن یک و های می شد شده بر هم خود نیز".split(),
    "ur": "کے کی میں اور سے کا ہے کو پر یہ نے بھی تھا ہیں کہ ایک لیے جو نہیں".split(),
}
_STOP_SETS = {lang: set(words) for lang, words in _STOP.items()}
_LATIN_LANGS = ["en", "es", "fr", "de", "pt", "it", "nl", "id", "tr", "sv", "da", "no", "pl", "ro", "cs", "hu", "fi"]


_SPLIT = re.compile(r"[\s\.,;:!?\"'()\[\]{}«»“”‘’\-–—/\\|•·…<>=+*&%$#@^~`0-9]+")


def _tokens(text: str) -> list[str]:
    # Split on whitespace/punctuation (NOT \w): Indic combining vowel signs are not word characters.
    return [t for t in _SPLIT.split(text.lower()) if t]


def _rank(tokens: list[str], langs: list[str], min_hits: int = 2) -> tuple[str | None, float]:
    if not tokens:
        return None, 0.0
    scores = sorted(((sum(1 for t in tokens if t in _STOP_SETS[l]) / len(tokens), l) for l in langs), reverse=True)
    best, runner = scores[0], scores[1] if len(scores) > 1 else (0.0, "")
    hits = best[0] * len(tokens)
    if hits < min_hits or best[0] < 0.12:
        return None, 0.0
    if runner[0] > 0 and best[0] < runner[0] * 1.35:       # not clearly ahead
        return None, 0.0
    # da/no (and es/pt, hr/sr) are close relatives: refuse to pick when they tie closely.
    return best[1], round(min(1.0, best[0] * 3), 2)


def detect_language(text: str) -> tuple[str, float] | None:
    """(ISO 639-1 code, confidence 0..1) or None when the text is insufficient/ambiguous."""
    text = re.sub(r"https?://\S+", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    counts = {name: len(rx.findall(text)) for name, rx in _SCRIPT_RE.items()}
    total = sum(counts.values())
    if total == 0:
        return None
    dominant = max(counts, key=counts.get)
    if counts[dominant] / total < 0.6:
        # Japanese mixes Han and kana: allow that single combination.
        if not (counts["kana"] and counts["han"] and (counts["kana"] + counts["han"]) / total >= 0.6):
            return None
        dominant = "kana"
    letters = counts[dominant]
    if dominant == "han" and counts["kana"] == 0:
        return ("zh", 0.9) if letters >= MIN_DENSE_CHARS else None
    if dominant == "kana":
        return ("ja", 0.95) if letters + counts["han"] >= MIN_DENSE_CHARS else None
    if dominant in _UNIQUE_SCRIPT_LANG:
        return (_UNIQUE_SCRIPT_LANG[dominant], 0.9) if letters >= MIN_DENSE_CHARS else None
    tokens = _tokens(text)
    if dominant == "latin":
        if letters < MIN_LATIN_LETTERS or len(tokens) < MIN_LATIN_WORDS:
            return None
        # Single-letter tokens ("S26", "a") are noise for Latin-script languages; need >= 3 real hits.
        lang, conf = _rank([t for t in tokens if len(t) > 1], _LATIN_LANGS, min_hits=3)
    elif dominant == "cyrillic":
        if letters < MIN_LATIN_LETTERS or len(tokens) < 6:
            return None
        if re.search(r"[іїєґ]", text.lower()):
            return "uk", 0.9
        if re.search(r"[ыэё]", text.lower()):
            return "ru", 0.9
        lang, conf = _rank(tokens, ["ru", "uk", "bg", "sr"])
    elif dominant == "arabic":
        if letters < MIN_LATIN_LETTERS or len(tokens) < 6:
            return None
        if re.search(r"[ٹڈڑںےھ]", text):
            return "ur", 0.85
        if re.search(r"[پچژگ]", text):
            return "fa", 0.85
        lang, conf = _rank(tokens, ["ar", "fa", "ur"])
    elif dominant == "devanagari":
        if letters < MIN_LATIN_LETTERS or len(tokens) < 6:
            return None
        lang, conf = _rank(tokens, ["hi", "mr", "ne"])
    else:  # pragma: no cover
        return None
    return (lang, conf) if lang else None
