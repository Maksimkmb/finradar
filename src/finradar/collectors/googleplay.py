"""Google Play releases via google-play-scraper."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime

from finradar.collectors.base import PoliteHttp, RawItem
from finradar.config import SourceConfig

_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def parse_app(app: dict) -> list[RawItem]:
    version = app.get("version")
    if not version or version == "Varies with device":
        # Fall back to the update timestamp as a version marker
        version = str(app.get("updated") or "")
        if not version:
            return []
    notes = html.unescape(_BR.sub("\n", app.get("recentChanges") or "")).strip()
    updated = app.get("updated")
    return [
        RawItem(
            item_key=f"v{version}",
            kind="release",
            title=f"{app.get('title', 'App')} {version} (Android)",
            content=notes,
            url=app.get("url"),
            published_at=datetime.fromtimestamp(updated, tz=UTC) if updated else None,
        )
    ]


def collect_googleplay(source: SourceConfig, http: PoliteHttp) -> list[RawItem]:
    from google_play_scraper import app as gp_app  # lazy: heavy import

    data = gp_app(source.app_id, lang=source.lang, country=source.country)
    return parse_app(data)
