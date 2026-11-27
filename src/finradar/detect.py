"""Turn collected RawItems into stored changes (dedup, baseline, page diffs)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from finradar.collectors.base import RawItem
from finradar.db import Database
from finradar.diffing import content_hash, diff_texts

# On the very first run of a source we only surface items from this recent window,
# everything older becomes a silent baseline.
BASELINE_WINDOW = timedelta(days=7)


@dataclass
class DetectStats:
    seen: int = 0
    filtered: int = 0
    new_changes: list[int] = field(default_factory=list)
    baseline: int = 0


def mentions(item: RawItem, aliases: list[str]) -> bool:
    """Whole-word, case-insensitive alias match ("Wise" must not match "otherwise")."""
    text = f"{item.title} {item.content}"
    return any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", text, re.IGNORECASE) for a in aliases)


def _is_recent(item: RawItem, now: datetime) -> bool:
    return item.published_at is not None and now - item.published_at <= BASELINE_WINDOW


def process_items(
    db: Database,
    competitor: str,
    source_key: str,
    items: list[RawItem],
    *,
    now: datetime | None = None,
    min_diff_chars: int = 25,
    aliases: list[str] | None = None,
) -> DetectStats:
    now = now or datetime.now(UTC)
    stats = DetectStats()
    first_run = not db.has_source(source_key)

    for item in items:
        stats.seen += 1
        if item.kind == "news" and aliases and not mentions(item, aliases):
            stats.filtered += 1  # search engine matched loosely; not about this competitor
            continue
        h = content_hash(item.title + "\n" + item.content)
        prev = db.latest_snapshot(source_key, item.item_key)
        if prev is not None and prev["content_hash"] == h:
            continue
        db.add_snapshot(source_key, item.item_key, h, item.content)

        published = item.published_at.isoformat() if item.published_at else None
        change_id: int | None = None

        if item.kind == "page":
            if prev is None:  # first snapshot of a page is the baseline
                stats.baseline += 1
                continue
            diff = diff_texts(prev["content"], item.content)
            if not diff.is_meaningful(min_diff_chars):
                continue
            change_id = db.add_change(
                competitor=competitor, source_key=source_key, item_key=item.item_key,
                kind="page_diff", title=f"Зміни на сторінці: {item.title}",
                content=item.content[:4000], diff=diff.render(), url=item.url,
            )
        else:
            if prev is not None:
                continue  # same version/guid, only notes were edited - not a new event
            if first_run and not _is_recent(item, now):
                stats.baseline += 1
                continue
            if item.kind == "news" and db.has_news_title(item.title):
                continue  # same story already recorded (e.g. under another competitor)
            change_id = db.add_change(
                competitor=competitor, source_key=source_key, item_key=item.item_key,
                kind=item.kind, title=item.title, content=item.content, url=item.url,
                published_at=published,
            )

        if change_id is not None:
            stats.new_changes.append(change_id)
    return stats
