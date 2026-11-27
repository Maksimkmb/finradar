"""SQLite storage: snapshots of sources, detected changes, LLM analyses, digests."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL,
    item_key TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    content TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_snapshots_item ON snapshots(source_key, item_key, id);

CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    competitor TEXT NOT NULL,
    source_key TEXT NOT NULL,
    item_key TEXT NOT NULL,
    kind TEXT NOT NULL,             -- release | news | page_diff
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    diff TEXT,
    url TEXT,
    published_at TEXT,
    detected_at TEXT NOT NULL,
    UNIQUE(source_key, item_key, kind, title)
);

CREATE TABLE IF NOT EXISTS analyses (
    change_id INTEGER PRIMARY KEY REFERENCES changes(id),
    category TEXT NOT NULL,
    impact TEXT NOT NULL,
    position_effect TEXT NOT NULL,
    summary TEXT NOT NULL,
    our_position TEXT NOT NULL,
    radar_feature TEXT,
    confidence REAL NOT NULL,
    model TEXT NOT NULL,
    analyzed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS digests (
    id INTEGER PRIMARY KEY,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    payload TEXT NOT NULL,          -- Digest JSON
    markdown TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class ChangeRow:
    id: int
    competitor: str
    source_key: str
    kind: str
    title: str
    content: str
    diff: str | None
    url: str | None
    published_at: str | None
    detected_at: str


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn:
            yield self.conn

    # ---- snapshots -------------------------------------------------------
    def has_source(self, source_key: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM snapshots WHERE source_key = ? LIMIT 1", (source_key,)
        ).fetchone()
        return row is not None

    def latest_snapshot(self, source_key: str, item_key: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM snapshots WHERE source_key = ? AND item_key = ?"
            " ORDER BY id DESC LIMIT 1",
            (source_key, item_key),
        ).fetchone()

    def add_snapshot(self, source_key: str, item_key: str, content_hash: str, content: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO snapshots(source_key, item_key, content_hash, content, fetched_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (source_key, item_key, content_hash, content, now_iso()),
            )

    # ---- changes ---------------------------------------------------------
    def add_change(
        self,
        *,
        competitor: str,
        source_key: str,
        item_key: str,
        kind: str,
        title: str,
        content: str,
        diff: str | None = None,
        url: str | None = None,
        published_at: str | None = None,
    ) -> int | None:
        """Insert a change; returns its id, or None if it was already recorded."""
        with self.tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO changes(competitor, source_key, item_key, kind, title,"
                " content, diff, url, published_at, detected_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (competitor, source_key, item_key, kind, title, content, diff, url,
                 published_at, now_iso()),
            )
            return cur.lastrowid if cur.rowcount else None

    def has_news_title(self, title: str) -> bool:
        key = " ".join(title.lower().split())[:80]
        row = self.conn.execute(
            "SELECT 1 FROM changes WHERE kind = 'news' AND substr(lower(title), 1, 80) = ?"
            " LIMIT 1",
            (key,),
        ).fetchone()
        return row is not None

    def _rows_to_changes(self, rows: list[sqlite3.Row]) -> list[ChangeRow]:
        return [
            ChangeRow(**{k: r[k] for k in ChangeRow.__dataclass_fields__}) for r in rows
        ]

    def unanalyzed_changes(self) -> list[ChangeRow]:
        rows = self.conn.execute(
            "SELECT c.* FROM changes c LEFT JOIN analyses a ON a.change_id = c.id"
            " WHERE a.change_id IS NULL ORDER BY c.id"
        ).fetchall()
        return self._rows_to_changes(rows)

    def changes_since(self, since_iso: str, competitor: str | None = None) -> list[ChangeRow]:
        sql = "SELECT * FROM changes WHERE detected_at >= ?"
        params: list[str] = [since_iso]
        if competitor:
            sql += " AND lower(competitor) = lower(?)"
            params.append(competitor)
        rows = self.conn.execute(sql + " ORDER BY id", params).fetchall()
        return self._rows_to_changes(rows)

    # ---- analyses --------------------------------------------------------
    def save_analysis(self, change_id: int, analysis: dict, model: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO analyses(change_id, category, impact, position_effect,"
                " summary, our_position, radar_feature, confidence, model, analyzed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    change_id,
                    analysis["category"],
                    analysis["impact"],
                    analysis["position_effect"],
                    analysis["summary"],
                    analysis["our_position"],
                    analysis.get("radar_feature"),
                    float(analysis["confidence"]),
                    model,
                    now_iso(),
                ),
            )

    def analyzed_since(self, since_iso: str) -> list[tuple[ChangeRow, sqlite3.Row]]:
        rows = self.conn.execute(
            "SELECT c.*, a.category, a.impact, a.position_effect, a.summary, a.our_position,"
            " a.radar_feature, a.confidence FROM changes c JOIN analyses a ON a.change_id = c.id"
            " WHERE c.detected_at >= ? ORDER BY c.id",
            (since_iso,),
        ).fetchall()
        return list(zip(self._rows_to_changes(rows), rows, strict=True))

    # ---- digests ---------------------------------------------------------
    def save_digest(self, period_start: str, period_end: str, payload: dict, markdown: str) -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO digests(period_start, period_end, payload, markdown, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (period_start, period_end, json.dumps(payload, ensure_ascii=False), markdown,
                 now_iso()),
            )
            return int(cur.lastrowid)

    def latest_digest(self) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM digests ORDER BY id DESC LIMIT 1").fetchone()
