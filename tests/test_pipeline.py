from datetime import UTC, datetime, timedelta
from pathlib import Path

from finradar.collectors.base import RawItem
from finradar.config import load_our_product
from finradar.db import Database
from finradar.detect import process_items
from finradar.llm import HeuristicLLM
from finradar.llm.client import strict_json_schema
from finradar.llm.schemas import ChangeAnalysis, Digest, Highlight
from finradar.pipeline import analyze_pending, build_digest, sanitize_digest

NOW = datetime(2026, 11, 23, tzinfo=UTC)
PRODUCT = load_our_product(Path(__file__).parents[1] / "config")


def release(version: str, days_ago: int, notes: str = "Нова функція кешбек") -> RawItem:
    return RawItem(item_key=f"v{version}", kind="release", title=f"App {version}",
                   content=notes, published_at=NOW - timedelta(days=days_ago))


def page(text: str) -> RawItem:
    return RawItem(item_key="page", kind="page", title="Тарифи", content=text, url="https://x")


def test_first_run_old_items_become_baseline():
    db = Database(":memory:")
    stats = process_items(db, "mono", "mono:appstore:1", [release("1.0", 30)], now=NOW)
    assert stats.new_changes == [] and stats.baseline == 1


def test_first_run_recent_items_are_changes_and_dedup_on_rerun():
    db = Database(":memory:")
    s1 = process_items(db, "mono", "k", [release("1.1", 2)], now=NOW)
    s2 = process_items(db, "mono", "k", [release("1.1", 2)], now=NOW)
    assert len(s1.new_changes) == 1
    assert s2.new_changes == []


def test_new_version_after_baseline_is_change_even_if_old_date():
    db = Database(":memory:")
    process_items(db, "mono", "k", [release("1.0", 30)], now=NOW)
    s = process_items(db, "mono", "k", [release("1.2", 10)], now=NOW)
    assert len(s.new_changes) == 1


def test_page_diff_flow():
    db = Database(":memory:")
    base = "Зняття готівки в банкоматах: 1%\nОбслуговування: 0 грн"
    assert process_items(db, "mono", "p", [page(base)]).baseline == 1
    assert process_items(db, "mono", "p", [page(base)]).new_changes == []
    s = process_items(db, "mono", "p", [page(base.replace("1%", "0.5% (знижено з 1 грудня)"))])
    assert len(s.new_changes) == 1
    change = db.unanalyzed_changes()[0]
    assert change.kind == "page_diff" and "+ Зняття готівки" in change.diff


def test_analyze_and_digest_offline_end_to_end():
    db = Database(":memory:")
    notes = "Знизили комісію за перекази до 0%"
    process_items(db, "mono", "k", [release("2.0", 1, notes)], now=NOW)
    process_items(db, "Revolut", "r", [release("3.0", 1, "Bug fixes")], now=NOW)
    report = analyze_pending(db, HeuristicLLM(), PRODUCT)
    assert report.analyzed == 2 and not report.failed
    assert db.unanalyzed_changes() == []
    result = build_digest(db, HeuristicLLM(), PRODUCT)
    assert result is not None and result.items == 2
    assert any(s.competitor == "mono" for s in result.digest.by_competitor)


def test_sanitize_drops_hallucinated_ids():
    d = Digest(headline="h", tldr=["a"], by_competitor=[],
               position_impact=[Highlight(text="x", change_ids=[1, 99])], radar=[])
    d, dropped = sanitize_digest(d, {1})
    assert dropped == 1 and d.position_impact[0].change_ids == [1]


def test_strict_schema_closes_objects():
    schema = strict_json_schema(Digest)
    hl = schema["$defs"]["Highlight"]
    assert hl["additionalProperties"] is False
    assert set(hl["required"]) == {"text", "change_ids"}
    ca = strict_json_schema(ChangeAnalysis)
    assert "radar_feature" in ca["required"]
