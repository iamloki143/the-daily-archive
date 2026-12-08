"""RSS sources used by The Daily Archive.

RSS feed items are stored as publisher-provided headlines and excerpts. The app
links readers to the publisher for the complete article and does not scrape
full copyrighted article bodies.
"""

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

FEEDS = [
    {"category": "World Politics", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
    {"category": "World Politics", "publisher": "Al Jazeera", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
    {"category": "World Politics", "publisher": "The Guardian", "url": "https://www.theguardian.com/world/rss"},
    {"category": "World Politics", "publisher": "Deutsche Welle", "url": "https://rss.dw.com/rdf/rss-en-all"},
    {"category": "World Politics", "publisher": "France 24", "url": "https://www.france24.com/en/rss"},
    {"category": "World Politics", "publisher": "NPR World", "url": "https://feeds.npr.org/1004/rss.xml"},
    {"category": "World Politics", "publisher": "CBC World", "url": "https://www.cbc.ca/webfeed/rss/rss-world"},
    {"category": "World Politics", "publisher": "NHK World", "url": "https://www3.nhk.or.jp/nhkworld/en/news/feeds/"},
    {"category": "World Politics", "publisher": "ABC Australia", "url": "https://www.abc.net.au/news/feed/51120/rss.xml"},
    {"category": "World Politics", "publisher": "Channel News Asia", "url": "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml"},
    {"category": "Indian Politics", "publisher": "Press Information Bureau", "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"},
    {"category": "Indian Politics", "publisher": "The Hindu", "url": "https://www.thehindu.com/news/national/feeder/default.rss"},
    {"category": "Technology", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/technology/rss.xml"},
    {"category": "Technology", "publisher": "The Hindu", "url": "https://www.thehindu.com/sci-tech/technology/feeder/default.rss"},
    {"category": "Football", "publisher": "BBC Sport", "url": "https://feeds.bbci.co.uk/sport/football/rss.xml"},
    {"category": "Science", "publisher": "BBC News", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
    {"category": "Science", "publisher": "The Hindu", "url": "https://www.thehindu.com/sci-tech/science/feeder/default.rss"},
    {"category": "Science", "publisher": "Nature News", "url": "https://www.nature.com/subjects/scientific-community.rss"},
    {"category": "Earth & Discovery", "publisher": "NASA", "url": "https://www.nasa.gov/news-release/feed/"},
    {"category": "Stock Market", "publisher": "Moneycontrol", "url": "https://www.moneycontrol.com/rss/latestnews.xml"},
    {"category": "Stock Market", "publisher": "The Hindu", "url": "https://www.thehindu.com/business/markets/feeder/default.rss"},
]
