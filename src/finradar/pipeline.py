"""Orchestration: collect -> detect -> analyze -> digest."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from finradar.collectors import COLLECTORS, PoliteHttp
from finradar.config import Competitor, OurProduct, Settings
from finradar.db import ChangeRow, Database
from finradar.detect import process_items
from finradar.llm import AnalyzedChange, ChangeAnalysis, ChangeInput, LLMBackend, LLMError
from finradar.llm.schemas import Digest

log = logging.getLogger("finradar")


@dataclass
class CollectReport:
    sources: int = 0
    failed: list[str] = field(default_factory=list)
    new_changes: int = 0
    baseline: int = 0
    filtered: int = 0


def collect_all(
    db: Database, competitors: list[Competitor], settings: Settings, only: str | None = None
) -> CollectReport:
    report = CollectReport()
    http = PoliteHttp(settings)
    try:
        for comp in competitors:
            if only and comp.name.lower() != only.lower():
                continue
            for src in comp.sources:
                key = src.key(comp.name)
                report.sources += 1
                try:
                    items = COLLECTORS[src.type](src, http)
                except Exception as exc:  # one broken source must not kill the run
                    log.warning("source failed %s: %s", key, exc)
                    report.failed.append(f"{key}: {type(exc).__name__}: {exc}"[:200])
                    continue
                stats = process_items(db, comp.name, key, items, aliases=comp.all_aliases())
                report.new_changes += len(stats.new_changes)
                report.baseline += stats.baseline
                report.filtered += stats.filtered
    finally:
        http.close()
    return report


def to_input(row: ChangeRow) -> ChangeInput:
    return ChangeInput(
        id=row.id, competitor=row.competitor, kind=row.kind, title=row.title,
        content=row.content, diff=row.diff, url=row.url,
    )


@dataclass
class AnalyzeReport:
    analyzed: int = 0
    failed: list[str] = field(default_factory=list)


def analyze_pending(db: Database, llm: LLMBackend, product: OurProduct) -> AnalyzeReport:
    import anthropic

    report = AnalyzeReport()
    for row in db.unanalyzed_changes():
        try:
            analysis = llm.analyze(to_input(row), product)
        except anthropic.RateLimitError as exc:
            report.failed.append(f"#{row.id}: rate limited, stopping ({exc})")
            break
        except anthropic.APIConnectionError as exc:
            report.failed.append(f"#{row.id}: connection error, stopping ({exc})")
            break
        except anthropic.APIStatusError as exc:
            report.failed.append(f"#{row.id}: API {exc.status_code}: {exc.message}"[:200])
            continue
        except LLMError as exc:
            report.failed.append(f"#{row.id}: {exc}")
            continue
        db.save_analysis(row.id, analysis.model_dump(), llm.name)
        report.analyzed += 1
    return report


def period_bounds(days: int = 7, now: datetime | None = None) -> tuple[datetime, datetime]:
    end = now or datetime.now(UTC)
    return end - timedelta(days=days), end


def sanitize_digest(digest: Digest, valid_ids: set[int]) -> tuple[Digest, int]:
    """Drop change_ids the model invented; returns (digest, number of dropped ids)."""
    dropped = 0

    def keep(ids: list[int]) -> list[int]:
        nonlocal dropped
        good = [i for i in ids if i in valid_ids]
        dropped += len(ids) - len(good)
        return good

    for section in digest.by_competitor:
        for h in section.highlights:
            h.change_ids = keep(h.change_ids)
    for h in digest.position_impact:
        h.change_ids = keep(h.change_ids)
    for r in digest.radar:
        r.change_ids = keep(r.change_ids)
    return digest, dropped


@dataclass
class DigestResult:
    digest: Digest
    urls: dict[int, str]
    period: str
    items: int
    dropped_ids: int


def build_digest(
    db: Database, llm: LLMBackend, product: OurProduct, days: int = 7
) -> DigestResult | None:
    start, end = period_bounds(days)
    rows = db.analyzed_since(start.isoformat(timespec="seconds"))
    if not rows:
        return None
    items = [
        AnalyzedChange(
            change=to_input(change),
            analysis=ChangeAnalysis(
                category=r["category"], impact=r["impact"], position_effect=r["position_effect"],
                summary=r["summary"], our_position=r["our_position"],
                radar_feature=r["radar_feature"], confidence=r["confidence"],
            ),
        )
        for change, r in rows
    ]
    period = f"{start:%d.%m}–{end:%d.%m.%Y}"
    digest = llm.digest(items, product, period)
    digest, dropped = sanitize_digest(digest, {it.change.id for it in items})
    urls = {it.change.id: it.change.url for it in items if it.change.url}
    return DigestResult(digest=digest, urls=urls, period=period, items=len(items),
                        dropped_ids=dropped)
