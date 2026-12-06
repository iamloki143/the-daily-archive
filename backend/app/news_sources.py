"""RSS sources used by The Daily Archive.

RSS feed items are stored as publisher-provided headlines and excerpts. The app
links readers to the publisher for the complete article and does not scrape
full copyrighted article bodies.
"""

CATEGORIES = [
    "World Politics",
    "Indian Politics",
    "Technology",
    "Football",
    "Science",
    "Earth & Discovery",
    "Stock Market",
    "Entertainment",
]

FEEDS = [
    {"category": "World Politics", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
    {"category": "World Politics", "publisher": "Al Jazeera", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
    {"category": "World Politics", "publisher": "The Guardian", "url": "https://www.theguardian.com/world/rss"},
    {"category": "Indian Politics", "publisher": "Press Information Bureau", "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"},
    {"category": "Indian Politics", "publisher": "The Hindu", "url": "https://www.thehindu.com/news/national/feeder/default.rss"},
    {"category": "Technology", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml"},
    {"category": "Technology", "publisher": "The Hindu", "url": "https://www.thehindu.com/sci-tech/technology/feeder/default.rss"},
    {"category": "Football", "publisher": "BBC Sport", "url": "https://feeds.bbci.co.uk/sport/football/rss.xml"},
    {"category": "Science", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
    {"category": "Science", "publisher": "The Hindu", "url": "https://www.thehindu.com/sci-tech/science/feeder/default.rss"},
    {"category": "Earth & Discovery", "publisher": "NASA", "url": "https://www.nasa.gov/news-release/feed/"},
    {"category": "Stock Market", "publisher": "Moneycontrol", "url": "https://www.moneycontrol.com/rss/latestnews.xml"},
    {"category": "Stock Market", "publisher": "The Hindu", "url": "https://www.thehindu.com/business/markets/feeder/default.rss"},
]
