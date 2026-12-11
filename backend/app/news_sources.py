"""Source registry for The Daily Archive.

VERIFICATION STATUS
-------------------
The environment this release was built in had no outbound access to news hosts, so none of the
URLs below could be probed there. They are the publishers' documented / widely published feed
addresses, and the application verifies every one at runtime:

* per-feed health (HTTP status, last success, consecutive failures) is persisted and shown at
  GET /api/sources/status,
* repeated 404/410 responses automatically disable a feed (re-probed once a day),
* `python -m app.tools.verify_feeds` probes every configured source and prints a report.

Run it on your server after installing; edit this file to drop or add sources.

Removed: NHK World `https://www3.nhk.or.jp/nhkworld/en/news/feeds/` (HTTP 404 in your tests).
Replaced with NHK's Japanese-language news feeds (also adds genuine non-English coverage).

RSS items are stored as publisher-provided headlines and excerpts; the app links to the publisher
for the full story and does not scrape article bodies.
"""
from __future__ import annotations

import hashlib
from urllib.parse import quote_plus, urlsplit

CATEGORIES = [
    "World Politics",
    "Indian Politics",
    "Business",
    "Technology",
    "Sports",
    "Football",
    "Science",
    "Earth & Discovery",
    "Stock Market",
    "Entertainment",
]

_B = "https://feeds.bbci.co.uk"
_G = "https://www.theguardian.com"


def _f(category, publisher, url, country, language="en", quality=1.0, enabled=True, note=""):
    """country = publisher's ISO-3166 alpha-2; language = ISO 639-1; quality 0.8-1.2 (source weight)."""
    return {"category": category, "publisher": publisher, "url": url, "country": country,
            "language": language, "quality": quality, "enabled": enabled, "note": note}


FEEDS: list[dict] = [
    # ---- world / regional (English) ----
    _f("World Politics", "BBC News", f"{_B}/news/world/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · Asia", f"{_B}/news/world/asia/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · Europe", f"{_B}/news/world/europe/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · Africa", f"{_B}/news/world/africa/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · Latin America", f"{_B}/news/world/latin_america/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · Middle East", f"{_B}/news/world/middle_east/rss.xml", "GB", quality=1.15),
    _f("World Politics", "BBC News · US & Canada", f"{_B}/news/world/us_and_canada/rss.xml", "GB", quality=1.15),
    _f("World Politics", "Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "QA", quality=1.1),
    _f("World Politics", "The Guardian", f"{_G}/world/rss", "GB"),
    _f("World Politics", "Deutsche Welle", "https://rss.dw.com/rdf/rss-en-all", "DE", quality=1.1),
    _f("World Politics", "France 24", "https://www.france24.com/en/rss", "FR", quality=1.1),
    _f("World Politics", "NPR World", "https://feeds.npr.org/1004/rss.xml", "US", quality=1.1),
    _f("World Politics", "PBS NewsHour", "https://www.pbs.org/newshour/feeds/rss/headlines", "US", quality=1.1),
    _f("World Politics", "The New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "US"),
    _f("World Politics", "CBC World", "https://www.cbc.ca/webfeed/rss/rss-world", "CA", quality=1.1),
    _f("World Politics", "ABC Australia", "https://www.abc.net.au/news/feed/51120/rss.xml", "AU", quality=1.1),
    _f("World Politics", "RNZ", "https://www.rnz.co.nz/rss/world.xml", "NZ", quality=1.1),
    _f("World Politics", "Channel News Asia", "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml", "SG"),
    _f("World Politics", "The Straits Times", "https://www.straitstimes.com/news/world/rss.xml", "SG"),
    _f("World Politics", "The Japan Times", "https://www.japantimes.co.jp/feed/", "JP"),
    _f("World Politics", "Yonhap News", "https://en.yna.co.kr/RSS/news.xml", "KR", quality=1.05),
    _f("World Politics", "Dawn", "https://www.dawn.com/feeds/home", "PK"),
    _f("World Politics", "Euronews", "https://www.euronews.com/rss?format=mrss", "FR"),
    _f("World Politics", "RTÉ News", "https://www.rte.ie/news/rss/news-headlines.xml", "IE", quality=1.1),
    _f("World Politics", "The Times of Israel", "https://www.timesofisrael.com/feed/", "IL"),
    _f("World Politics", "Arab News", "https://www.arabnews.com/rss.xml", "SA"),
    _f("World Politics", "Middle East Eye", "https://www.middleeasteye.net/rss", "GB", quality=0.95),
    _f("World Politics", "Mail & Guardian", "https://mg.co.za/feed/", "ZA"),
    _f("World Politics", "Premium Times", "https://www.premiumtimesng.com/feed", "NG", quality=0.95),
    # ---- world (non-English, original language) ----
    _f("World Politics", "BBC Mundo", f"{_B}/mundo/rss.xml", "GB", "es", 1.15),
    _f("World Politics", "BBC Brasil", f"{_B}/portuguese/rss.xml", "GB", "pt", 1.15),
    _f("World Politics", "BBC Hindi", f"{_B}/hindi/rss.xml", "GB", "hi", 1.15),
    _f("World Politics", "BBC Arabic", f"{_B}/arabic/rss.xml", "GB", "ar", 1.15),
    _f("World Politics", "BBC Türkçe", f"{_B}/turkce/rss.xml", "GB", "tr", 1.15),
    _f("World Politics", "BBC Russian", f"{_B}/russian/rss.xml", "GB", "ru", 1.15),
    _f("World Politics", "BBC Ukrainian", f"{_B}/ukrainian/rss.xml", "GB", "uk", 1.15),
    _f("World Politics", "France 24 (Français)", "https://www.france24.com/fr/rss", "FR", "fr", 1.1),
    _f("World Politics", "France 24 (Español)", "https://www.france24.com/es/rss", "FR", "es", 1.1),
    _f("World Politics", "France 24 (العربية)", "https://www.france24.com/ar/rss", "FR", "ar", 1.1),
    _f("World Politics", "Tagesschau", "https://www.tagesschau.de/index~rss2.xml", "DE", "de", 1.1),
    _f("World Politics", "Le Monde", "https://www.lemonde.fr/rss/une.xml", "FR", "fr"),
    _f("World Politics", "EL PAÍS", "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/portada", "ES", "es"),
    _f("World Politics", "ANSA", "https://www.ansa.it/sito/ansait_rss.xml", "IT", "it", 1.05),
    _f("World Politics", "Folha de S.Paulo", "https://feeds.folha.uol.com.br/emcimadahora/rss091.xml", "BR", "pt"),
    _f("World Politics", "NHK News (国際)", "https://www.nhk.or.jp/rss/news/cat6.xml", "JP", "ja", 1.1,
       note="Replaces the 404 NHK World feed. Japanese-language."),
    # ---- India ----
    _f("Indian Politics", "Press Information Bureau", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1", "IN"),
    _f("Indian Politics", "The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss", "IN"),
    _f("Indian Politics", "The Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "IN"),
    _f("Indian Politics", "The Indian Express", "https://indianexpress.com/feed/", "IN"),
    _f("Indian Politics", "Hindustan Times", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", "IN"),
    _f("Indian Politics", "BBC Tamil", f"{_B}/tamil/rss.xml", "GB", "ta", 1.15),
    # ---- business & markets ----
    _f("Business", "BBC News · Business", f"{_B}/news/business/rss.xml", "GB", quality=1.15),
    _f("Business", "The Guardian · Business", f"{_G}/uk/business/rss", "GB"),
    _f("Business", "CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "US"),
    _f("Business", "MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "US"),
    _f("Business", "CBC Business", "https://www.cbc.ca/webfeed/rss/rss-business", "CA", quality=1.1),
    _f("Business", "NHK News (経済)", "https://www.nhk.or.jp/rss/news/cat5.xml", "JP", "ja", 1.1),
    _f("Stock Market", "Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml", "IN"),
    _f("Stock Market", "The Hindu · Markets", "https://www.thehindu.com/business/markets/feeder/default.rss", "IN"),
    _f("Stock Market", "The Economic Times", "https://economictimes.indiatimes.com/rssfeedstopstories.cms", "IN"),
    _f("Stock Market", "Mint", "https://www.livemint.com/rss/news", "IN"),
    _f("Stock Market", "Business Standard", "https://www.business-standard.com/rss/home_page_top_stories.rss", "IN"),
    # ---- technology ----
    _f("Technology", "BBC News · Technology", f"{_B}/news/technology/rss.xml", "GB", quality=1.15),
    _f("Technology", "The Hindu · Technology", "https://www.thehindu.com/sci-tech/technology/feeder/default.rss", "IN"),
    _f("Technology", "The Guardian · Technology", f"{_G}/technology/rss", "GB"),
    _f("Technology", "Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "US"),
    _f("Technology", "The Verge", "https://www.theverge.com/rss/index.xml", "US"),
    _f("Technology", "WIRED", "https://www.wired.com/feed/rss", "US"),
    _f("Technology", "TechCrunch", "https://techcrunch.com/feed/", "US"),
    _f("Technology", "MIT Technology Review", "https://www.technologyreview.com/feed/", "US"),
    _f("Technology", "The Register", "https://www.theregister.com/headlines.atom", "GB", quality=0.95),
    _f("Technology", "BleepingComputer", "https://www.bleepingcomputer.com/feed/", "US", quality=0.95),
    _f("Technology", "Krebs on Security", "https://krebsonsecurity.com/feed/", "US", quality=0.95),
    # ---- science & discovery ----
    _f("Science", "BBC News · Science", f"{_B}/news/science_and_environment/rss.xml", "GB", quality=1.15),
    _f("Science", "The Hindu · Science", "https://www.thehindu.com/sci-tech/science/feeder/default.rss", "IN"),
    _f("Science", "Nature", "https://www.nature.com/nature.rss", "GB", quality=1.1),
    _f("Science", "ScienceDaily", "https://www.sciencedaily.com/rss/top/science.xml", "US", quality=0.95),
    _f("Science", "Phys.org", "https://phys.org/rss-feed/", "GB", quality=0.95),
    _f("Science", "New Scientist", "https://www.newscientist.com/feed/home/", "GB"),
    _f("Science", "The Guardian · Science", f"{_G}/science/rss", "GB"),
    _f("Earth & Discovery", "NASA", "https://www.nasa.gov/news-release/feed/", "US", quality=1.1),
    _f("Earth & Discovery", "Space.com", "https://www.space.com/feeds/all", "US", quality=0.95),
    # ---- sport ----
    _f("Sports", "BBC Sport", f"{_B}/sport/rss.xml", "GB", quality=1.15),
    _f("Sports", "ESPN", "https://www.espn.com/espn/rss/news", "US"),
    _f("Sports", "ESPNcricinfo", "https://www.espncricinfo.com/rss/content/story/feeds/0.xml", "IN"),
    _f("Sports", "The Guardian · Sport", f"{_G}/uk/sport/rss", "GB"),
    _f("Football", "BBC Sport · Football", f"{_B}/sport/football/rss.xml", "GB", quality=1.15),
    _f("Football", "The Guardian · Football", f"{_G}/football/rss", "GB"),
    # ---- entertainment & culture ----
    _f("Entertainment", "BBC News · Entertainment", f"{_B}/news/entertainment_and_arts/rss.xml", "GB", quality=1.15),
    _f("Entertainment", "Variety", "https://variety.com/feed/", "US"),
    _f("Entertainment", "The Hollywood Reporter", "https://www.hollywoodreporter.com/feed/", "US"),
    _f("Entertainment", "Deadline", "https://deadline.com/feed/", "US"),
    _f("Entertainment", "The Guardian · Culture", f"{_G}/uk/culture/rss", "GB"),
    _f("Entertainment", "Eurogamer", "https://www.eurogamer.net/feed", "GB", quality=0.95),
    _f("Entertainment", "Polygon", "https://www.polygon.com/rss/index.xml", "US", quality=0.95),
]


def source_key(kind: str, *parts: str) -> str:
    """Stable identifier for a feed/query: survives renaming a publisher label."""
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]
    return f"{kind}:{digest}"


for _feed in FEEDS:
    _feed["key"] = source_key("rss", _feed["url"])


def enabled_feeds() -> list[dict]:
    return [f for f in FEEDS if f.get("enabled", True)]


# ----------------------------------------------------------------------------------------
# GDELT DOC 2.0 query plan. Run one at a time, a few per cycle, least-recently-successful
# first. `sourcelang:` / `sourcecountry:` are documented GDELT operators. English keywords work
# with sourcelang:* because GDELT machine-translates its index. `sourcecountry:` takes GDELT
# (FIPS) codes (UK not GB, JA not JP). Article metadata always comes from each returned
# record, never from the query, so a wrong code can only affect discovery, not labelling.
# ----------------------------------------------------------------------------------------
_WORLD = "(election OR parliament OR government OR diplomacy OR conflict OR ceasefire OR protest OR sanctions OR summit)"
_BIZ = '(economy OR inflation OR trade OR company OR markets OR "central bank" OR employment OR earnings)'
_TECH = '("artificial intelligence" OR cybersecurity OR semiconductor OR software OR startup OR internet OR smartphone)'
_SCI = "(science OR research OR space OR climate OR health OR medicine OR discovery OR vaccine)"
_SPORT = "(football OR soccer OR cricket OR tennis OR basketball OR olympics OR championship OR tournament)"
_ENT = "(film OR cinema OR music OR television OR streaming OR gaming OR celebrity OR festival)"


def _q(qid, category, query, label):
    return {"id": qid, "category": category, "query": query, "label": label, "key": source_key("gdelt", qid)}


GDELT_QUERIES: list[dict] = [
    _q("world", "World Politics", _WORLD, "World affairs (all languages)"),
    _q("business", "Business", _BIZ, "Business & economy"),
    _q("technology", "Technology", _TECH, "Technology"),
    _q("science", "Science", _SCI, "Science & health"),
    _q("sports", "Sports", _SPORT, "Sports"),
    _q("entertainment", "Entertainment", _ENT, "Entertainment & culture"),
    _q("india", "Indian Politics", f"{_WORLD} sourcecountry:IN", "India"),
    _q("lang-es", "World Politics", f"{_WORLD} sourcelang:spanish", "Spanish-language press"),
    _q("lang-fr", "World Politics", f"{_WORLD} sourcelang:french", "French-language press"),
    _q("lang-ar", "World Politics", f"{_WORLD} sourcelang:arabic", "Arabic-language press"),
    _q("lang-pt", "World Politics", f"{_WORLD} sourcelang:portuguese", "Portuguese-language press"),
    _q("lang-hi", "World Politics", f"{_WORLD} sourcelang:hindi", "Hindi-language press"),
    _q("lang-zh", "World Politics", f"{_WORLD} sourcelang:chinese", "Chinese-language press"),
    _q("lang-ru", "World Politics", f"{_WORLD} sourcelang:russian", "Russian-language press"),
    _q("lang-de", "World Politics", f"{_WORLD} sourcelang:german", "German-language press"),
    _q("lang-ja", "World Politics", f"{_WORLD} sourcelang:japanese", "Japanese-language press"),
    _q("c-uk", "World Politics", f"{_WORLD} sourcecountry:UK", "United Kingdom"),
    _q("c-ca", "World Politics", f"{_WORLD} sourcecountry:CA", "Canada"),
    _q("c-ni", "World Politics", f"{_WORLD} sourcecountry:NI", "Nigeria"),
    _q("c-sf", "World Politics", f"{_WORLD} sourcecountry:SF", "South Africa"),
    _q("c-br", "World Politics", f"{_WORLD} sourcecountry:BR", "Brazil"),
    _q("c-as", "World Politics", f"{_WORLD} sourcecountry:AS", "Australia"),
    _q("c-eg", "World Politics", f"{_WORLD} sourcecountry:EG", "Egypt"),
    _q("c-tu", "World Politics", f"{_WORLD} sourcecountry:TU", "Türkiye"),
]


def gdelt_topic_query(name: str) -> str:
    """Keyword query for a followed topic (phrase-quoted so multi-word names stay together)."""
    return f'"{name.replace(chr(34), "")}"'


# ----------------------------------------------------------------------------------------
# Google News RSS editions (hl / gl / ceid). Google News has no official API or published
# terms; these are its public RSS endpoints. Items link to news.google.com redirect URLs and
# carry the original publisher in <source url="...">. Edition language is feed-level language
# metadata; the edition country is NOT the publisher's country and is never stored as such.
# ----------------------------------------------------------------------------------------
GOOGLE_EDITIONS: list[dict] = [
    {"id": "in-en", "label": "India (English)", "hl": "en-IN", "gl": "IN", "ceid": "IN:en", "language": "en"},
    {"id": "us-en", "label": "United States", "hl": "en-US", "gl": "US", "ceid": "US:en", "language": "en"},
    {"id": "gb-en", "label": "United Kingdom", "hl": "en-GB", "gl": "GB", "ceid": "GB:en", "language": "en"},
    {"id": "in-hi", "label": "India (हिन्दी)", "hl": "hi", "gl": "IN", "ceid": "IN:hi", "language": "hi"},
    {"id": "au-en", "label": "Australia", "hl": "en-AU", "gl": "AU", "ceid": "AU:en", "language": "en"},
    {"id": "ca-en", "label": "Canada", "hl": "en-CA", "gl": "CA", "ceid": "CA:en", "language": "en"},
    {"id": "sg-en", "label": "Singapore", "hl": "en-SG", "gl": "SG", "ceid": "SG:en", "language": "en"},
    {"id": "za-en", "label": "South Africa", "hl": "en-ZA", "gl": "ZA", "ceid": "ZA:en", "language": "en"},
    {"id": "ng-en", "label": "Nigeria", "hl": "en-NG", "gl": "NG", "ceid": "NG:en", "language": "en"},
    {"id": "de-de", "label": "Deutschland", "hl": "de", "gl": "DE", "ceid": "DE:de", "language": "de"},
    {"id": "fr-fr", "label": "France", "hl": "fr", "gl": "FR", "ceid": "FR:fr", "language": "fr"},
    {"id": "es-es", "label": "España", "hl": "es", "gl": "ES", "ceid": "ES:es", "language": "es"},
    {"id": "mx-es", "label": "México", "hl": "es-419", "gl": "MX", "ceid": "MX:es-419", "language": "es"},
    {"id": "br-pt", "label": "Brasil", "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419", "language": "pt"},
    {"id": "jp-ja", "label": "日本", "hl": "ja", "gl": "JP", "ceid": "JP:ja", "language": "ja"},
    {"id": "ae-ar", "label": "الإمارات", "hl": "ar", "gl": "AE", "ceid": "AE:ar", "language": "ar"},
]
GOOGLE_TOPICS = [("top", None, "World Politics"), ("WORLD", "WORLD", "World Politics"), ("BUSINESS", "BUSINESS", "Business"),
                 ("TECHNOLOGY", "TECHNOLOGY", "Technology"), ("SCIENCE", "SCIENCE", "Science"),
                 ("SPORTS", "SPORTS", "Sports"), ("ENTERTAINMENT", "ENTERTAINMENT", "Entertainment")]


def google_edition_feeds() -> list[dict]:
    feeds = []
    for ed in GOOGLE_EDITIONS:
        for topic_id, topic, category in GOOGLE_TOPICS:
            base = "https://news.google.com/rss" + (f"/headlines/section/topic/{topic}" if topic else "")
            url = f"{base}?hl={ed['hl']}&gl={ed['gl']}&ceid={ed['ceid']}"
            feeds.append({"key": source_key("gnews", ed["id"], topic_id), "category": category, "url": url,
                          "publisher": f"Google News · {ed['label']} · {topic_id.title() if topic else 'Top stories'}",
                          "language": ed["language"], "edition": ed["id"]})
    return feeds


def google_search_url(query: str, hl: str = "en-IN", gl: str = "IN", ceid: str = "IN:en", when: str = "7d") -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(query + ' when:' + when)}&hl={hl}&gl={gl}&ceid={ceid}"


# ----------------------------------------------------------------------------------------
# Publisher registry: registered domain -> display name, country, language, quality.
# Built from FEEDS plus common wire/aggregator domains that GDELT or Google News report by
# domain only. This is publisher metadata (who the outlet is), never article-subject guessing.
# ----------------------------------------------------------------------------------------
_EXTRA_PUBLISHERS = [
    ("reuters.com", "Reuters", "GB", "en", 1.2), ("apnews.com", "Associated Press", "US", "en", 1.2),
    ("afp.com", "AFP", "FR", "en", 1.15), ("cnn.com", "CNN", "US", "en", 1.0),
    ("nytimes.com", "The New York Times", "US", "en", 1.05), ("washingtonpost.com", "The Washington Post", "US", "en", 1.05),
    ("wsj.com", "The Wall Street Journal", "US", "en", 1.05), ("bloomberg.com", "Bloomberg", "US", "en", 1.1),
    ("ft.com", "Financial Times", "GB", "en", 1.1), ("economist.com", "The Economist", "GB", "en", 1.1),
    ("foxnews.com", "Fox News", "US", "en", 0.95), ("nbcnews.com", "NBC News", "US", "en", 1.0),
    ("cbsnews.com", "CBS News", "US", "en", 1.0), ("abcnews.go.com", "ABC News (US)", "US", "en", 1.0),
    ("usatoday.com", "USA Today", "US", "en", 0.95), ("politico.com", "Politico", "US", "en", 1.0),
    ("axios.com", "Axios", "US", "en", 1.0), ("theatlantic.com", "The Atlantic", "US", "en", 1.0),
    ("independent.co.uk", "The Independent", "GB", "en", 0.95), ("telegraph.co.uk", "The Telegraph", "GB", "en", 1.0),
    ("thetimes.co.uk", "The Times", "GB", "en", 1.0), ("sky.com", "Sky News", "GB", "en", 1.0),
    ("scmp.com", "South China Morning Post", "HK", "en", 1.0), ("globaltimes.cn", "Global Times", "CN", "en", 0.85),
    ("xinhuanet.com", "Xinhua", "CN", "en", 0.9), ("news.cn", "Xinhua", "CN", "zh", 0.9),
    ("tass.com", "TASS", "RU", "en", 0.85), ("rt.com", "RT", "RU", "en", 0.8),
    ("kyivindependent.com", "The Kyiv Independent", "UA", "en", 1.0), ("haaretz.com", "Haaretz", "IL", "en", 1.0),
    ("jpost.com", "The Jerusalem Post", "IL", "en", 0.95), ("aa.com.tr", "Anadolu Agency", "TR", "en", 0.95),
    ("dailysabah.com", "Daily Sabah", "TR", "en", 0.9), ("ndtv.com", "NDTV", "IN", "en", 1.0),
    ("news18.com", "News18", "IN", "en", 0.95), ("firstpost.com", "Firstpost", "IN", "en", 0.95),
    ("thewire.in", "The Wire", "IN", "en", 0.95), ("scroll.in", "Scroll.in", "IN", "en", 0.95),
    ("theprint.in", "ThePrint", "IN", "en", 0.95), ("deccanherald.com", "Deccan Herald", "IN", "en", 1.0),
    ("thenewsminute.com", "The News Minute", "IN", "en", 0.95), ("dinamalar.com", "Dinamalar", "IN", "ta", 0.9),
    ("dailythanthi.com", "Daily Thanthi", "IN", "ta", 0.9), ("bhaskar.com", "Dainik Bhaskar", "IN", "hi", 0.95),
    ("aajtak.in", "Aaj Tak", "IN", "hi", 0.95), ("jagran.com", "Dainik Jagran", "IN", "hi", 0.95),
    ("thedailystar.net", "The Daily Star", "BD", "en", 1.0), ("bangkokpost.com", "Bangkok Post", "TH", "en", 1.0),
    ("jakartapost.com", "The Jakarta Post", "ID", "en", 1.0), ("koreaherald.com", "The Korea Herald", "KR", "en", 1.0),
    ("koreatimes.co.kr", "The Korea Times", "KR", "en", 0.95), ("asahi.com", "The Asahi Shimbun", "JP", "ja", 1.0),
    ("mainichi.jp", "The Mainichi", "JP", "ja", 1.0), ("nikkei.com", "Nikkei", "JP", "ja", 1.05),
    ("elmundo.es", "El Mundo", "ES", "es", 1.0), ("lanacion.com.ar", "La Nación", "AR", "es", 1.0),
    ("clarin.com", "Clarín", "AR", "es", 0.95), ("infobae.com", "Infobae", "AR", "es", 0.95),
    ("eluniversal.com.mx", "El Universal", "MX", "es", 0.95), ("globo.com", "Globo", "BR", "pt", 0.95),
    ("uol.com.br", "UOL", "BR", "pt", 0.95), ("estadao.com.br", "O Estado de S. Paulo", "BR", "pt", 1.0),
    ("lefigaro.fr", "Le Figaro", "FR", "fr", 1.0), ("liberation.fr", "Libération", "FR", "fr", 0.95),
    ("spiegel.de", "Der Spiegel", "DE", "de", 1.0), ("zeit.de", "Die Zeit", "DE", "de", 1.0),
    ("faz.net", "FAZ", "DE", "de", 1.0), ("bild.de", "Bild", "DE", "de", 0.85),
    ("corriere.it", "Corriere della Sera", "IT", "it", 1.0), ("repubblica.it", "la Repubblica", "IT", "it", 1.0),
    ("aljazeera.net", "Al Jazeera Arabic", "QA", "ar", 1.05), ("alarabiya.net", "Al Arabiya", "SA", "ar", 0.95),
    ("youm7.com", "Youm7", "EG", "ar", 0.9), ("ahram.org.eg", "Al-Ahram", "EG", "ar", 1.0),
    ("rbc.ru", "RBC", "RU", "ru", 0.9), ("kommersant.ru", "Kommersant", "RU", "ru", 0.95),
    ("pravda.com.ua", "Ukrainska Pravda", "UA", "uk", 1.0), ("allafrica.com", "AllAfrica", "ZA", "en", 0.95),
    ("nation.africa", "Nation", "KE", "en", 1.0), ("punchng.com", "Punch", "NG", "en", 0.95),
    ("news24.com", "News24", "ZA", "en", 1.0), ("smh.com.au", "The Sydney Morning Herald", "AU", "en", 1.0),
    ("nzherald.co.nz", "NZ Herald", "NZ", "en", 1.0), ("stuff.co.nz", "Stuff", "NZ", "en", 0.95),
    ("globeandmail.com", "The Globe and Mail", "CA", "en", 1.0), ("thestar.com", "Toronto Star", "CA", "en", 0.95),
    ("skysports.com", "Sky Sports", "GB", "en", 1.0), ("theathletic.com", "The Athletic", "US", "en", 1.0),
    ("goal.com", "Goal", "GB", "en", 0.9), ("transfermarkt.com", "Transfermarkt", "DE", "en", 0.9),
    ("ign.com", "IGN", "US", "en", 0.95), ("gamespot.com", "GameSpot", "US", "en", 0.95), ("kotaku.com", "Kotaku", "US", "en", 0.9),
    ("engadget.com", "Engadget", "US", "en", 0.95), ("cnet.com", "CNET", "US", "en", 0.95), ("zdnet.com", "ZDNET", "US", "en", 0.9),
    ("venturebeat.com", "VentureBeat", "US", "en", 0.95), ("techradar.com", "TechRadar", "GB", "en", 0.9),
    ("scientificamerican.com", "Scientific American", "US", "en", 1.05), ("science.org", "Science", "US", "en", 1.1),
    ("sciencenews.org", "Science News", "US", "en", 1.0),
]

DOMAIN_ALIASES = {"bbc.com": "bbc.co.uk", "bbci.co.uk": "bbc.co.uk", "theguardian.co.uk": "theguardian.com",
                  "guardian.co.uk": "theguardian.com", "news.sky.com": "sky.com", "skynews.com": "sky.com"}


def _domain_of(url: str) -> str:
    from .text_utils import registered_domain
    return registered_domain(urlsplit(url).hostname or "")


PUBLISHERS: dict[str, dict] = {d: {"name": n, "country": c, "language": l, "quality": q}
                               for d, n, c, l, q in _EXTRA_PUBLISHERS}
PUBLISHERS["bbc.co.uk"] = {"name": "BBC News", "country": "GB", "language": "en", "quality": 1.15}
PUBLISHERS["theguardian.com"] = {"name": "The Guardian", "country": "GB", "language": "en", "quality": 1.0}
for _feed in FEEDS:   # a feed teaches the registry its own publisher (name without the section suffix)
    _dom = DOMAIN_ALIASES.get(_domain_of(_feed["url"]), _domain_of(_feed["url"]))
    if _dom and _dom not in PUBLISHERS:
        PUBLISHERS[_dom] = {"name": _feed["publisher"].split(" · ")[0].split(" (")[0], "country": _feed["country"],
                            "language": _feed["language"], "quality": _feed["quality"]}


def canonical_domain(domain_or_url: str) -> str:
    """Registered domain with publisher aliases folded (bbc.com -> bbc.co.uk) so identity checks agree."""
    from .text_utils import registered_domain
    dom = registered_domain(domain_or_url or "")
    return DOMAIN_ALIASES.get(dom, dom)


def publisher_info(domain_or_url: str) -> dict | None:
    from .text_utils import registered_domain
    dom = registered_domain(domain_or_url or "")
    dom = DOMAIN_ALIASES.get(dom, dom)
    info = PUBLISHERS.get(dom)
    return {**info, "domain": dom} if info else None


def publisher_quality(domain_or_url: str, default: float = 0.9) -> float:
    info = publisher_info(domain_or_url)
    return info["quality"] if info else default
