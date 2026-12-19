import feedparser
from yarl import URL

from cloudbot import hook
from cloudbot.util import formatting, web


class FeedAlias:
    def __init__(self, url, limit=3) -> None:
        self.url = url
        self.limit = limit


ALIASES: dict[str, FeedAlias] = {
    "xkcd": FeedAlias("http://xkcd.com/rss.xml"),
    "ars": FeedAlias("http://feeds.arstechnica.com/arstechnica/index"),
    "pip": FeedAlias("https://pypi.python.org/pypi?%3Aaction=rss", 6),
    "pypi": FeedAlias("https://pypi.python.org/pypi?%3Aaction=rss", 6),
    "py": FeedAlias("https://pypi.python.org/pypi?%3Aaction=rss", 6),
    "pipnew": FeedAlias(
        "https://pypi.python.org/pypi?%3Aaction=packages_rss", 5
    ),
    "pypinew": FeedAlias(
        "https://pypi.python.org/pypi?%3Aaction=packages_rss", 5
    ),
    "pynew": FeedAlias(
        "https://pypi.python.org/pypi?%3Aaction=packages_rss", 5
    ),
    "world": FeedAlias(
        "https://news.google.com/news?cf=all&ned=us&hl=en&topic=w&output=rss"  # codespell:ignore
    ),
    "us": FeedAlias(
        "https://news.google.com/news?cf=all&ned=us&hl=en&topic=n&output=rss"  # codespell:ignore
    ),
    "usa": FeedAlias(
        "https://news.google.com/news?cf=all&ned=us&hl=en&topic=n&output=rss"  # codespell:ignore
    ),
    "nz": FeedAlias(
        "https://news.google.com/news?pz=1&cf=all&ned=nz&hl=en&topic=n&output=rss"  # codespell:ignore
    ),
    "anand": FeedAlias("http://www.anandtech.com/rss/"),
    "anandtech": FeedAlias("http://www.anandtech.com/rss/"),
}


def format_item(item) -> str:
    url = web.try_shorten(item.link)
    title = formatting.strip_html(item.title)
    return f"{title} ({url})"


@hook.command("feed", "rss", "news")
def rss(text: str) -> str:
    """<feed> - Gets the first three items from the RSS/ATOM feed <feed>."""
    if (t := text.lower().strip()) in ALIASES:
        alias = ALIASES[t]
        addr = alias.url
        limit = alias.limit
    else:
        addr = text
        limit = 3

    try:
        url = URL(addr)
    except ValueError:
        return "Invalid URL."

    if url.scheme not in ("http", "https", "feed"):
        return "Invalid URL scheme."

    feed = feedparser.parse(str(url))
    if not feed.entries:
        return "Feed not found."

    out: list[str] = []
    for item in feed.entries[:limit]:
        out.append(format_item(item))

    if "title" in feed.feed:
        start = f"\x02{feed.feed.title}\x02: "
    else:
        start = ""

    return start + ", ".join(out)
