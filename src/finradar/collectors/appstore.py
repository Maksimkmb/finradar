"""App Store releases via the public iTunes Lookup API."""

from __future__ import annotations

from datetime import datetime

from finradar.collectors.base import PoliteHttp, RawItem
from finradar.config import SourceConfig

LOOKUP_URL = "https://itunes.apple.com/lookup"


def parse_lookup(payload: dict) -> list[RawItem]:
    results = payload.get("results") or []
    if not results:
        return []
    app = results[0]
    version = app.get("version")
    if not version:
        return []
    released = app.get("currentVersionReleaseDate")
    return [
        RawItem(
            item_key=f"v{version}",
            kind="release",
            title=f"{app.get('trackName', 'App')} {version} (iOS)",
            content=(app.get("releaseNotes") or "").strip(),
            url=app.get("trackViewUrl"),
            published_at=datetime.fromisoformat(released.replace("Z", "+00:00"))
            if released
            else None,
        )
    ]


def collect_appstore(source: SourceConfig, http: PoliteHttp) -> list[RawItem]:
    resp = http.get(LOOKUP_URL, params={"id": source.app_id, "country": source.country})
    return parse_lookup(resp.json())
