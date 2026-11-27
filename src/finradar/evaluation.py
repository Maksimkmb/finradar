"""Classification eval: category accuracy, macro-F1 and impact accuracy on a labeled set."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from rich.console import Console
from rich.table import Table

from finradar.config import OurProduct
from finradar.llm import ChangeInput, LLMBackend, LLMError
from finradar.llm.schemas import CATEGORIES

DATASET = Path("evals/labeled_changes.jsonl")


def load_dataset(path: Path = DATASET) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def metrics(gold: list[str], pred: list[str]) -> dict:
    labels = sorted(set(gold) | set(pred))
    per: dict[str, dict[str, float]] = {}
    for lab in labels:
        tp = sum(g == p == lab for g, p in zip(gold, pred, strict=True))
        fp = sum(p == lab and g != lab for g, p in zip(gold, pred, strict=True))
        fn = sum(g == lab and p != lab for g, p in zip(gold, pred, strict=True))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[lab] = {"precision": prec, "recall": rec, "f1": f1, "support": gold.count(lab)}
    present = [lab for lab in labels if per[lab]["support"]]
    accuracy = sum(g == p for g, p in zip(gold, pred, strict=True)) / len(gold) if gold else 0.0
    macro_f1 = sum(per[lab]["f1"] for lab in present) / len(present) if present else 0.0
    return {"accuracy": accuracy, "macro_f1": macro_f1, "per_label": per}


def run_eval(llm: LLMBackend, product: OurProduct, limit: int, console: Console) -> dict:
    data = load_dataset()
    if limit:
        data = data[:limit]
    gold_cat, pred_cat, gold_imp, pred_imp, errors = [], [], [], [], []
    for i, ex in enumerate(data):
        change = ChangeInput(id=i, **ex["input"])
        try:
            a = llm.analyze(change, product)
        except LLMError as exc:
            errors.append(f"{i}: {exc}")
            continue
        gold_cat.append(ex["label"]["category"])
        pred_cat.append(a.category)
        gold_imp.append(ex["label"]["impact"])
        pred_imp.append(a.impact)

    cat = metrics(gold_cat, pred_cat)
    imp_acc = (sum(g == p for g, p in zip(gold_imp, pred_imp, strict=True)) / len(gold_imp)
               if gold_imp else 0.0)

    table = Table(title=f"Eval · {llm.name} · n={len(gold_cat)}")
    for col in ("category", "precision", "recall", "f1", "support"):
        table.add_column(col)
    for lab in CATEGORIES:
        m = cat["per_label"].get(lab)
        if m and (m["support"] or m["precision"]):
            table.add_row(lab, f"{m['precision']:.2f}", f"{m['recall']:.2f}", f"{m['f1']:.2f}",
                          str(m["support"]))
    console.print(table)
    console.print(f"Category accuracy: [bold]{cat['accuracy']:.1%}[/] · macro-F1: "
                  f"[bold]{cat['macro_f1']:.2f}[/] · impact accuracy: [bold]{imp_acc:.1%}[/]")
    confusions = Counter((g, p) for g, p in zip(gold_cat, pred_cat, strict=True) if g != p)
    if confusions:
        console.print("Найчастіші помилки: " + ", ".join(
            f"{g}→{p}×{n}" for (g, p), n in confusions.most_common(5)))
    for e in errors:
        console.print(f"[red]✗ {e}")
    return {"category": cat, "impact_accuracy": imp_acc, "errors": errors}
