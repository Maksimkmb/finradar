"""Tracked web pages (tariffs, pricing, changelog pages): main-text extraction."""

from __future__ import annotations

import trafilatura

from finradar.collectors.base import PoliteHttp, RawItem
from finradar.config import SourceConfig


def extract_text(html: str) -> str:
    text = trafilatura.extract(
        html, include_tables=True, include_comments=False, favor_recall=True
    )
    return (text or "").strip()


def _render_js(url: str, user_agent: str) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("render_js needs: uv sync --extra js && playwright install") from exc
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(user_agent=user_agent)
        page.goto(url, wait_until="networkidle", timeout=45_000)
        html = page.content()
        browser.close()
    return html


def collect_webpage(source: SourceConfig, http: PoliteHttp) -> list[RawItem]:
    assert source.url, "webpage source requires url"
    if source.render_js:
        if not http.allowed(source.url):
            return []
        html = _render_js(source.url, http.settings.user_agent)
    else:
        html = http.get(source.url, check_robots=True).text
    text = extract_text(html)
    if not text:
        return []
    return [
        RawItem(
            item_key="page",
            kind="page",
            title=source.label or source.url,
            content=text,
            url=source.url,
        )
    ]
