"""RSS/Atom feeds (blogs, changelogs) and Google News search feeds."""

from __future__ import annotations

import calendar
import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import quote_plus

import feedparser

from finradar.collectors.base import PoliteHttp, RawItem
from finradar.config import SourceConfig

_TAGS = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    return " ".join(unescape(_TAGS.sub(" ", text or "")).split())


def google_news_url(query: str, lang: str = "uk", country: str = "UA") -> str:
    q = quote_plus(f"{query} when:7d")
    return f"https://news.google.com/rss/search?q={q}&hl={lang}&gl={country}&ceid={country}:{lang}"


def parse_feed(text: str, limit: int = 30) -> list[RawItem]:
    feed = feedparser.parse(text)
    items: list[RawItem] = []
    for entry in feed.entries[:limit]:
        key = entry.get("id") or entry.get("link") or entry.get("title")
        if not key:
            continue
        ts = entry.get("published_parsed") or entry.get("updated_parsed")
        published = datetime.fromtimestamp(calendar.timegm(ts), tz=UTC) if ts else None
        items.append(
            RawItem(
                item_key=str(key),
                kind="news",
                title=_clean(entry.get("title", "")),
                content=_clean(entry.get("summary", ""))[:2000],
                url=entry.get("link"),
                published_at=published,
            )
        )
    return items


def collect_rss(source: SourceConfig, http: PoliteHttp) -> list[RawItem]:
    assert source.url, "rss source requires url"
    return parse_feed(http.get(source.url, check_robots=True).text)


def collect_news(source: SourceConfig, http: PoliteHttp) -> list[RawItem]:
    assert source.query, "news source requires query"
    country = source.country.upper()
    url = google_news_url(source.query, lang=source.lang, country=country)
    return parse_feed(http.get(url).text, limit=10)
