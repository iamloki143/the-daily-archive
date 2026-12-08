"""Lightweight per-article topic classification for RSS stories.

The feed's configured category is a fallback only. Article text takes priority,
so a football story syndicated by a general/world news feed is still Football.
"""
import re

RULES = [
    ("Football", [
        r"\bfootball\b", r"\bsoccer\b", r"\bpremier league\b", r"\bchampions league\b",
        r"\bfa cup\b", r"\bworld cup\b", r"\buefa\b", r"\blaliga\b", r"\bla liga\b", r"\bmanchester city\b", r"\breal madrid\b", r"\bmanchester united\b", r"\bman united\b",
        r"\bman utd\b", r"\bliverpool fc\b", r"\barsenal\b", r"\bchelsea\b", r"\bcoventry city\b",
        r"\bgoal(?:s|keeper)?\b", r"\bmatch(?:day)?\b", r"\bfixture\b", r"\bstriker\b",
        r"\bmidfielder\b", r"\bdefender\b", r"\bmanager\b.*\bclub\b", r"\btransfer window\b",
        r"\bpenalty shootout\b", r"\bred card\b", r"\byellow card\b", r"\bmanchester city\b", r"\breal madrid\b", r"\bbarcelona\b", r"\binverurie loco\b", r"\bforres mechanics\b",
    ]),
    ("Sports", [
        r"\bsports?\b", r"\bcricket\b", r"\btennis\b", r"\bbasketball\b", r"\bbaseball\b",
        r"\brugby\b", r"\bformula one\b", r"\bf1\b", r"\bmotorsport\b", r"\bchampionship\b",
        r"\bworld cup\b", r"\bolympics?\b", r"\bmedal\b",
    ]),
    ("Business", [
        r"\bbusiness\b", r"\bcompany\b", r"\bcompanies\b", r"\beconomy\b", r"\binflation\b",
        r"\btrade\b", r"\bcentral bank\b", r"\bearnings\b", r"\bmerger\b", r"\bacquisition\b",
        r"\bstartup\b", r"\bjobs?\b", r"\bemployment\b",
    ]),
    ("Stock Market", [
        r"\bstock market\b", r"\bshare market\b", r"\bnifty\b", r"\bsensex\b", r"\bbse\b",
        r"\bnse\b", r"\bshares?\b", r"\bstocks?\b", r"\bequities\b", r"\bipo\b",
        r"\bmarket indices\b", r"\bmarket index\b", r"\btrading session\b", r"\bcorporate earnings\b",
    ]),
    ("Technology", [
        r"\bartificial intelligence\b", r"\b\bAI\b", r"\bsoftware\b", r"\bsmartphone\b", r"\bchipmaker\b",
        r"\bsemiconductor\b", r"\bcybersecurity\b", r"\bapp update\b", r"\btechnology\b", r"\btech company\b",
        r"\bgoogle\b", r"\bmicrosoft\b", r"\bopenai\b", r"\bopen ai\b", r"\banthropic\b", r"\bclaude\b", r"\bchatgpt\b", r"\bapple\b", r"\bmeta\b", r"\brobotics\b",
    ]),
    ("Entertainment", [
        r"\bhollywood\b", r"\bbox office\b", r"\bfilm industry\b", r"\bmovie(s)?\b",
        r"\bnetflix\b", r"\bmarvel\b", r"\bdc studios\b", r"\bfilm festival\b",
        r"\bactor(s)?\b", r"\bactress(es)?\b", r"\bfilm director\b", r"\btelevision series\b",
    ]),
    ("Earth & Discovery", [
        r"\bclimate change\b", r"\bglobal warming\b", r"\bearthquake\b", r"\bvolcano\b", r"\bglacier\b",
        r"\bdeforestation\b", r"\bbiodiversity\b", r"\bocean discovery\b", r"\bdeep sea\b", r"\bnew species\b",
        r"\bplanetary discovery\b", r"\basteroid\b", r"\bexoplanet\b", r"\bspace telescope\b",
    ]),
    ("Science", [
        r"\bscientists?\b", r"\bresearchers?\b", r"\bstudy finds\b", r"\bstudy shows\b", r"\bresearch paper\b",
        r"\bclinical trial\b", r"\bphysics\b", r"\bchemistry\b", r"\bbiology\b", r"\bgenome\b", r"\bdiscovery\b",
        r"\bnasa\b", r"\bspace mission\b", r"\btelescope\b",
    ]),
    ("Indian Politics", [
        r"\bindia\b", r"\bindian\b", r"\bnew delhi\b", r"\blok sabha\b", r"\brajya sabha\b",
        r"\bparliament of india\b", r"\bprime minister modi\b", r"\bbjp\b", r"\bcongress party\b",
        r"\belection commission of india\b", r"\bunion cabinet\b", r"\bstate assembly\b",
    ]),
    ("World Politics", [
        r"\bpresident\b", r"\bprime minister\b", r"\bgovernment\b", r"\belection\b", r"\bparliament\b",
        r"\bdiplomatic\b", r"\bgeopolitics\b", r"\bsanctions\b", r"\bforeign ministry\b", r"\bceasefire\b",
        r"\bwar\b", r"\bconflict\b", r"\bnato\b", r"\bunited nations\b",
    ]),
]


def classify_article(headline: str, subheading: str = "", content: str = "", fallback: str = "World Politics") -> str:
    """Classify from headline/subheading/content; use feed category if uncertain.

    Headline matches are weighted more heavily than body matches. A specific
    sports/market/technology signal can override a broad publisher feed label.
    """
    title = (headline or "").lower()
    subtitle = (subheading or "").lower()
    body = (content or "").lower()[:5000]
    scores = {}
    for category, patterns in RULES:
        score = 0
        for pattern in patterns:
            if re.search(pattern, title):
                score += 5
            elif re.search(pattern, subtitle):
                score += 3
            elif re.search(pattern, body):
                score += 1
        scores[category] = score
    best = max(scores, key=scores.get)
    # Require a meaningful signal; otherwise retain the publisher feed's topic.
    if scores[best] < 5:
        return fallback
    return best
