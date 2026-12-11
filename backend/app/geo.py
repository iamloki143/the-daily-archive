"""Country / region / language normalisation.

These helpers *normalise values a provider or feed already gave us*. They never infer a
country from what an article is about. A value that cannot be recognised returns None so
the caller can leave the field empty instead of inventing something.
"""
from __future__ import annotations

import re

# ISO-3166 alpha-2 -> (display name, region). One region per country (documented in /api/regions).
_RAW = {
    "Asia": "AF Afghanistan|AM Armenia|AZ Azerbaijan|BD Bangladesh|BT Bhutan|BN Brunei|KH Cambodia|CN China|GE Georgia|HK Hong Kong|"
            "IN India|ID Indonesia|JP Japan|KZ Kazakhstan|KG Kyrgyzstan|LA Laos|MO Macao|MY Malaysia|MV Maldives|MN Mongolia|"
            "MM Myanmar|NP Nepal|KP North Korea|PK Pakistan|PH Philippines|SG Singapore|KR South Korea|LK Sri Lanka|TW Taiwan|"
            "TJ Tajikistan|TH Thailand|TL Timor-Leste|TM Turkmenistan|UZ Uzbekistan|VN Vietnam",
    "Europe": "AL Albania|AD Andorra|AT Austria|BY Belarus|BE Belgium|BA Bosnia and Herzegovina|BG Bulgaria|HR Croatia|CY Cyprus|"
              "CZ Czechia|DK Denmark|EE Estonia|FI Finland|FR France|DE Germany|GR Greece|HU Hungary|IS Iceland|IE Ireland|IT Italy|"
              "XK Kosovo|LV Latvia|LI Liechtenstein|LT Lithuania|LU Luxembourg|MT Malta|MD Moldova|MC Monaco|ME Montenegro|"
              "NL Netherlands|MK North Macedonia|NO Norway|PL Poland|PT Portugal|RO Romania|RU Russia|SM San Marino|RS Serbia|"
              "SK Slovakia|SI Slovenia|ES Spain|SE Sweden|CH Switzerland|UA Ukraine|GB United Kingdom|VA Vatican City",
    "North America": "CA Canada|US United States|MX Mexico|BZ Belize|CR Costa Rica|SV El Salvador|GT Guatemala|HN Honduras|"
                     "NI Nicaragua|PA Panama|AG Antigua and Barbuda|BS Bahamas|BB Barbados|CU Cuba|DM Dominica|"
                     "DO Dominican Republic|GD Grenada|HT Haiti|JM Jamaica|KN Saint Kitts and Nevis|LC Saint Lucia|"
                     "VC Saint Vincent and the Grenadines|TT Trinidad and Tobago|PR Puerto Rico",
    "South America": "AR Argentina|BO Bolivia|BR Brazil|CL Chile|CO Colombia|EC Ecuador|GY Guyana|PY Paraguay|PE Peru|SR Suriname|"
                     "UY Uruguay|VE Venezuela",
    "Africa": "DZ Algeria|AO Angola|BJ Benin|BW Botswana|BF Burkina Faso|BI Burundi|CV Cabo Verde|CM Cameroon|"
              "CF Central African Republic|TD Chad|KM Comoros|CG Republic of the Congo|CD DR Congo|CI Côte d'Ivoire|DJ Djibouti|"
              "EG Egypt|GQ Equatorial Guinea|ER Eritrea|SZ Eswatini|ET Ethiopia|GA Gabon|GM Gambia|GH Ghana|GN Guinea|"
              "GW Guinea-Bissau|KE Kenya|LS Lesotho|LR Liberia|LY Libya|MG Madagascar|MW Malawi|ML Mali|MR Mauritania|"
              "MU Mauritius|MA Morocco|MZ Mozambique|NA Namibia|NE Niger|NG Nigeria|RW Rwanda|ST Sao Tome and Principe|"
              "SN Senegal|SC Seychelles|SL Sierra Leone|SO Somalia|ZA South Africa|SS South Sudan|SD Sudan|TZ Tanzania|"
              "TG Togo|TN Tunisia|UG Uganda|ZM Zambia|ZW Zimbabwe",
    "Middle East": "BH Bahrain|IR Iran|IQ Iraq|IL Israel|JO Jordan|KW Kuwait|LB Lebanon|OM Oman|PS Palestine|QA Qatar|"
                   "SA Saudi Arabia|SY Syria|TR Türkiye|AE United Arab Emirates|YE Yemen",
    "Oceania": "AU Australia|FJ Fiji|KI Kiribati|MH Marshall Islands|FM Micronesia|NR Nauru|NZ New Zealand|PW Palau|"
               "PG Papua New Guinea|WS Samoa|SB Solomon Islands|TO Tonga|TV Tuvalu|VU Vanuatu",
}
COUNTRIES: dict[str, tuple[str, str]] = {}
for _region, _blob in _RAW.items():
    for _item in _blob.split("|"):
        _code, _name = _item.split(" ", 1)
        COUNTRIES[_code] = (_name, _region)

REGIONS = ["Worldwide", "Asia", "Europe", "North America", "South America", "Africa", "Middle East", "Oceania", "India"]


def _squash(value: str) -> str:
    value = (value or "").lower().replace("&", " and ").replace("’", "'")
    value = re.sub(r"\(.*?\)", " ", value)          # "Myanmar (Burma)" -> "myanmar"
    value = re.sub(r"[^a-z0-9ô' ]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


_NAME_TO_CODE: dict[str, str] = {_squash(name): code for code, (name, _r) in COUNTRIES.items()}
_ALIASES = {
    "usa": "US", "us": "US", "u s": "US", "united states of america": "US", "america": "US",
    "uk": "GB", "u k": "GB", "great britain": "GB", "britain": "GB", "gb": "GB",
    "russian federation": "RU", "korea south": "KR", "republic of korea": "KR", "korea republic of": "KR",
    "korea north": "KP", "democratic peoples republic of korea": "KP", "czech republic": "CZ",
    "turkey": "TR", "turkiye": "TR", "ivory coast": "CI", "cote d'ivoire": "CI", "côte d'ivoire": "CI",
    "burma": "MM", "palestinian territories": "PS", "palestinian territory": "PS", "west bank": "PS", "gaza": "PS",
    "state of palestine": "PS", "uae": "AE", "emirates": "AE", "macau": "MO", "swaziland": "SZ", "cape verde": "CV",
    "east timor": "TL", "timor leste": "TL", "congo kinshasa": "CD", "democratic republic of the congo": "CD",
    "dr congo": "CD", "drc": "CD", "congo brazzaville": "CG", "congo": "CG", "republic of the congo": "CG",
    "the gambia": "GM", "gambia the": "GM", "the bahamas": "BS", "bahamas the": "BS", "laos": "LA",
    "lao peoples democratic republic": "LA", "syrian arab republic": "SY", "iran islamic republic of": "IR",
    "islamic republic of iran": "IR", "viet nam": "VN", "vietnam": "VN", "bolivia plurinational state of": "BO",
    "venezuela bolivarian republic of": "VE", "tanzania united republic of": "TZ", "moldova republic of": "MD",
    "brunei darussalam": "BN", "holy see": "VA", "vatican": "VA", "north macedonia": "MK", "macedonia": "MK",
    "hong kong sar": "HK", "taiwan province of china": "TW", "peoples republic of china": "CN", "prc": "CN",
    "micronesia federated states of": "FM", "sao tome": "ST", "st lucia": "LC", "st kitts and nevis": "KN",
    "st vincent": "VC", "czechia": "CZ", "netherlands the": "NL", "holland": "NL", "eswatini": "SZ",
    "south korea": "KR", "north korea": "KP", "singapore": "SG",
}


def normalize_country(value) -> tuple[str, str, str] | None:
    """(ISO2, display name, region) for an ISO code or a country name; None if unrecognised.

    A list/tuple with more than one distinct country is ambiguous -> None (never pick one).
    """
    if isinstance(value, (list, tuple, set)):
        found = {normalize_country(v) for v in value if v}
        found.discard(None)
        return next(iter(found)) if len(found) == 1 else None
    raw = str(value or "").strip()
    if not raw:
        return None
    code = None
    if len(raw) == 2 and raw.upper() in COUNTRIES:
        code = raw.upper()
    else:
        key = _squash(raw)
        code = _NAME_TO_CODE.get(key) or _ALIASES.get(key)
        if code is None and len(raw) == 2 and raw.upper() in _ALIASES:
            code = _ALIASES[raw.upper()]
    if not code or code not in COUNTRIES:
        return None
    name, region = COUNTRIES[code]
    return code, name, region


def region_for_code(code: str) -> str:
    return COUNTRIES.get((code or "").upper(), ("", ""))[1]


def codes_for_region(region: str) -> list[str]:
    region = (region or "").strip()
    if region.lower() == "india":
        return ["IN"]
    return [c for c, (_n, r) in COUNTRIES.items() if r.lower() == region.lower()]


def is_valid_region(region: str) -> bool:
    return (region or "").strip().lower() in {r.lower() for r in REGIONS}


# --- languages ---------------------------------------------------------------------------

LANGUAGES: dict[str, str] = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese", "it": "Italian", "nl": "Dutch",
    "ru": "Russian", "uk": "Ukrainian", "pl": "Polish", "cs": "Czech", "sv": "Swedish", "no": "Norwegian", "da": "Danish",
    "fi": "Finnish", "el": "Greek", "tr": "Turkish", "ro": "Romanian", "hu": "Hungarian", "bg": "Bulgarian", "sr": "Serbian",
    "hr": "Croatian", "sk": "Slovak", "sl": "Slovenian", "lt": "Lithuanian", "lv": "Latvian", "et": "Estonian",
    "ar": "Arabic", "he": "Hebrew", "fa": "Persian", "ur": "Urdu", "hi": "Hindi", "bn": "Bengali", "ta": "Tamil",
    "te": "Telugu", "mr": "Marathi", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ne": "Nepali",
    "si": "Sinhala", "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "th": "Thai", "vi": "Vietnamese", "id": "Indonesian",
    "ms": "Malay", "tl": "Filipino", "sw": "Swahili", "af": "Afrikaans", "am": "Amharic", "ha": "Hausa", "so": "Somali",
    "kk": "Kazakh", "uz": "Uzbek", "az": "Azerbaijani", "ka": "Georgian", "hy": "Armenian", "mn": "Mongolian", "my": "Burmese",
    "km": "Khmer", "lo": "Lao", "is": "Icelandic", "ga": "Irish", "ca": "Catalan", "eu": "Basque", "gl": "Galician",
    "sq": "Albanian", "mk": "Macedonian", "bs": "Bosnian", "be": "Belarusian", "ps": "Pashto", "ku": "Kurdish",
}
_LANG_BY_NAME = {name.lower(): code for code, name in LANGUAGES.items()}
_LANG_ALIASES = {
    "eng": "en", "spa": "es", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "por": "pt", "ita": "it", "nld": "nl",
    "dut": "nl", "rus": "ru", "ukr": "uk", "pol": "pl", "ces": "cs", "cze": "cs", "swe": "sv", "nor": "no", "nob": "no",
    "nb": "no", "nn": "no", "dan": "da", "fin": "fi", "ell": "el", "gre": "el", "tur": "tr", "ron": "ro", "rum": "ro",
    "hun": "hu", "bul": "bg", "srp": "sr", "hrv": "hr", "slk": "sk", "slo": "sk", "slv": "sl", "lit": "lt", "lav": "lv",
    "est": "et", "ara": "ar", "heb": "he", "iw": "he", "fas": "fa", "per": "fa", "urd": "ur", "hin": "hi", "ben": "bn",
    "tam": "ta", "tel": "te", "mar": "mr", "guj": "gu", "kan": "kn", "mal": "ml", "pan": "pa", "nep": "ne", "sin": "si",
    "zho": "zh", "chi": "zh", "cmn": "zh", "jpn": "ja", "kor": "ko", "tha": "th", "vie": "vi", "ind": "id", "msa": "ms",
    "may": "ms", "fil": "tl", "tgl": "tl", "swa": "sw", "afr": "af", "amh": "am", "hau": "ha", "som": "so", "in": "id",
    "chinese simplified": "zh", "chinese traditional": "zh", "simplified chinese": "zh", "traditional chinese": "zh",
    "mandarin": "zh", "cantonese": "zh", "farsi": "fa", "filipino tagalog": "tl", "tagalog": "tl", "norwegian bokmal": "no",
    "brazilian portuguese": "pt", "flemish": "nl", "castilian": "es",
}


def normalize_language(value) -> tuple[str, str] | None:
    """(ISO 639-1 code, English name) for a code/name; None if unrecognised."""
    if isinstance(value, (list, tuple, set)):
        found = {normalize_language(v) for v in value if v}
        found.discard(None)
        return next(iter(found)) if len(found) == 1 else None
    raw = str(value or "").strip().lower().replace("_", "-")
    if not raw:
        return None
    base = raw.split("-")[0] if re.fullmatch(r"[a-z]{2,3}-[a-z0-9]{2,8}", raw) else raw
    code = None
    if base in LANGUAGES:
        code = base
    elif base in _LANG_ALIASES:
        code = _LANG_ALIASES[base]
    elif raw in _LANG_BY_NAME:
        code = _LANG_BY_NAME[raw]
    elif raw in _LANG_ALIASES:
        code = _LANG_ALIASES[raw]
    return (code, LANGUAGES[code]) if code in LANGUAGES else None


# --- country mentions in text (for events: "countries mentioned", NOT source country) -------

_MENTION_NAMES = {code: name for code, (name, _r) in COUNTRIES.items()}
_MENTION_EXTRA = {"US": ["U.S.", "US", "America"], "GB": ["UK", "U.K.", "Britain", "British"],
                  "RU": ["Russian", "Moscow", "Kremlin"], "CN": ["Chinese", "Beijing"], "IN": ["Indian", "New Delhi"],
                  "UA": ["Ukrainian", "Kyiv"], "IL": ["Israeli"], "PS": ["Gaza", "Palestinian", "West Bank"],
                  "IR": ["Iranian", "Tehran"], "FR": ["French"], "DE": ["German", "Berlin"], "JP": ["Japanese", "Tokyo"],
                  "TR": ["Turkey", "Turkish", "Ankara"], "AE": ["UAE", "Emirati"], "KR": ["Seoul"], "KP": ["Pyongyang"]}
_MENTION_RE: list[tuple[str, re.Pattern]] = []
for _code, _name in _MENTION_NAMES.items():
    forms = {_name, *(_MENTION_EXTRA.get(_code, []))}
    # Case-sensitive on purpose: "US" must not match "us", "Georgia" is a proper noun, etc.
    pattern = r"(?<![A-Za-z])(?:" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?![A-Za-z])"
    _MENTION_RE.append((_code, re.compile(pattern)))


def countries_mentioned(text: str) -> list[str]:
    """ISO codes of countries *named* in `text` (a mention, not a source or involvement claim)."""
    text = text or ""
    return [code for code, rx in _MENTION_RE if rx.search(text)]
