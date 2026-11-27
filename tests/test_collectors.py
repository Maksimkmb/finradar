import json
from pathlib import Path

from finradar.collectors.appstore import parse_lookup
from finradar.collectors.googleplay import parse_app
from finradar.collectors.rss import google_news_url, parse_feed
from finradar.collectors.webpage import extract_text

FIX = Path(__file__).parent / "fixtures"


def test_appstore_lookup():
    items = parse_lookup(json.loads((FIX / "appstore_lookup.json").read_text(encoding="utf-8")))
    assert len(items) == 1
    it = items[0]
    assert it.item_key == "v9.21"
    assert it.kind == "release"
    assert "ОНОВЛЕНИЙ ПРОФІЛЬ" in it.content
    assert it.published_at is not None and it.published_at.year == 2026


def test_appstore_empty_results():
    assert parse_lookup({"resultCount": 0, "results": []}) == []


def test_googleplay_parse_strips_br():
    items = parse_app({"title": "monobank", "version": "9.19.0", "updated": 1763800000,
                       "recentChanges": "Новий віджет<br>Виправлення", "url": "https://x"})
    assert items[0].item_key == "v9.19.0"
    assert items[0].content == "Новий віджет\nВиправлення"


def test_rss_parse():
    items = parse_feed((FIX / "news.xml").read_text(encoding="utf-8"))
    assert len(items) == 2
    assert items[0].title == "monobank запустив новий кешбек"
    assert items[0].content == "Банк додав категорію кешбеку на таксі."
    assert items[0].published_at is not None


def test_google_news_url_encodes_query():
    url = google_news_url("Sense Bank", lang="uk", country="UA")
    assert "q=Sense+Bank+when%3A7d" in url and "ceid=UA:uk" in url


def test_webpage_extract_keeps_tariff_table():
    text = extract_text((FIX / "tariffs.html").read_text(encoding="utf-8"))
    assert "Зняття готівки" in text
    assert "1%" in text
