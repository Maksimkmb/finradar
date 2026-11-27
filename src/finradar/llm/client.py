"""LLM backends: Claude (structured outputs) and an offline keyword heuristic.

The heuristic backend lets the whole pipeline run without an API key (demo, CI) and doubles
as the baseline the eval compares Claude against.
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from finradar.config import OurProduct
from finradar.llm.prompts import ANALYZE_SYSTEM, DIGEST_SYSTEM
from finradar.llm.schemas import (
    ChangeAnalysis,
    CompetitorSection,
    Digest,
    Highlight,
    RadarItem,
)

M = TypeVar("M", bound=BaseModel)


class ChangeInput(BaseModel):
    """What the analyzer sees about a single change."""

    id: int = 0
    competitor: str
    kind: str
    title: str
    content: str = ""
    diff: str | None = None
    url: str | None = None


class AnalyzedChange(BaseModel):
    change: ChangeInput
    analysis: ChangeAnalysis


class LLMError(Exception):
    pass


class LLMBackend(Protocol):
    name: str

    def analyze(self, change: ChangeInput, product: OurProduct) -> ChangeAnalysis: ...

    def digest(
        self, items: list[AnalyzedChange], product: OurProduct, period: str
    ) -> Digest: ...


# --------------------------------------------------------------------------- Claude

def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic JSON schema -> shape accepted by structured outputs
    (every object closed with additionalProperties=false, all properties required)."""
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return schema


def _change_prompt(change: ChangeInput, product: OurProduct) -> str:
    body = change.diff if change.kind == "page_diff" and change.diff else change.content
    return (
        f"<our_product>\n{product.as_prompt()}\n</our_product>\n\n"
        f"<change>\nКонкурент: {change.competitor}\nТип: {change.kind}\n"
        f"Заголовок: {change.title}\nДжерело: {change.url or '-'}\n\n"
        f"{(body or '(порожньо)')[:6000]}\n</change>"
    )


class ClaudeLLM:
    def __init__(self, model: str, client: Any | None = None, api_key: str | None = None):
        import anthropic

        self.name = model
        self.model = model
        self.client = client or anthropic.Anthropic(api_key=api_key or None, max_retries=4)

    def _structured(self, system: str, user: str, schema: type[M], effort: str) -> M:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": strict_json_schema(schema)},
            },
            # Server-side fallback if the primary model declines (stop_reason == "refusal")
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise LLMError("model refused the request")
        if response.stop_reason == "max_tokens":
            raise LLMError("response truncated at max_tokens")
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        try:
            return schema.model_validate_json(text)
        except ValueError as exc:
            raise LLMError(f"invalid structured output: {exc}") from exc

    def analyze(self, change: ChangeInput, product: OurProduct) -> ChangeAnalysis:
        return self._structured(
            ANALYZE_SYSTEM, _change_prompt(change, product), ChangeAnalysis, effort="medium"
        )

    def digest(self, items: list[AnalyzedChange], product: OurProduct, period: str) -> Digest:
        payload = [
            {
                "id": it.change.id,
                "competitor": it.change.competitor,
                "kind": it.change.kind,
                "title": it.change.title,
                "url": it.change.url,
                **it.analysis.model_dump(),
            }
            for it in items
        ]
        user = (
            f"<our_product>\n{product.as_prompt()}\n</our_product>\n\n"
            f"<period>{period}</period>\n\n"
            f"<changes>\n{json.dumps(payload, ensure_ascii=False, indent=1)}\n</changes>"
        )
        return self._structured(DIGEST_SYSTEM, user, Digest, effort="high")


# --------------------------------------------------------------------------- Heuristic

_KEYWORDS: dict[str, list[str]] = {
    "pricing": ["тариф", "комісі", "ставк", "кешбек", "cashback", "fee", "pricing", "price",
                "вартіст", "ціна", "ліміт", "limit", "interest", "відсот", "безкоштовн", "free"],
    "security": ["безпек", "security", "шахра", "fraud", "2fa", "passkey", "біометр", "пароль"],
    "regulatory": ["нбу", "регулят", "kyc", "ліценз", "regulat", "fca", "compliance", "закон"],
    "partnership": ["партнер", "partner", "інтеграц", "integrat", "apple pay", "google pay"],
    "new_feature": ["нов", "запуст", "launch", "introduc", "new ", "тепер можна", "now you can",
                    "додали", "added", "з'явил", "доступн"],
    "ux": ["дизайн", "design", "інтерфейс", "interface", "зручн", "redesign", "віджет"],
    "marketing": ["акці", "розіграш", "campaign", "promo", "конкурс", "подарун"],
    "bugfix": ["bug", "fix", "виправ", "стабільн", "improvement", "покращ", "оптиміз"],
}
_ORDER = ["pricing", "security", "regulatory", "partnership", "new_feature", "ux", "marketing",
          "bugfix"]
_WORD = re.compile(r"\w+", re.UNICODE)


def heuristic_category(text: str) -> str:
    low = text.lower()
    if len(_WORD.findall(low)) < 3:
        return "bugfix"
    scores = {cat: sum(low.count(k) for k in kws) for cat, kws in _KEYWORDS.items()}
    best = max(_ORDER, key=lambda c: (scores[c], -_ORDER.index(c)))
    return best if scores[best] > 0 else "other"


class HeuristicLLM:
    name = "heuristic-baseline"

    def analyze(self, change: ChangeInput, product: OurProduct) -> ChangeAnalysis:
        text = f"{change.title}\n{change.diff or change.content}"
        category = heuristic_category(change.diff or change.content or "")
        overlap = any(
            w in text.lower()
            for f in product.features
            for w in _WORD.findall(f.lower())
            if len(w) > 5
        )
        if category in ("pricing", "new_feature"):
            impact = "high" if overlap else "medium"
        elif category in ("bugfix", "marketing", "other"):
            impact = "low"
        else:
            impact = "medium"
        snippet = " ".join((change.content or change.diff or change.title).split())[:200]
        return ChangeAnalysis(
            category=category,  # type: ignore[arg-type]
            impact=impact,  # type: ignore[arg-type]
            position_effect="threat" if impact == "high" else "neutral",
            summary=f"{change.competitor}: {snippet}",
            our_position="Оцінено евристикою за ключовими словами (офлайн-режим).",
            radar_feature=change.title if category == "new_feature" else None,
            confidence=0.4,
        )

    def digest(self, items: list[AnalyzedChange], product: OurProduct, period: str) -> Digest:
        rank = {"high": 0, "medium": 1, "low": 2}
        ordered = sorted(items, key=lambda it: rank[it.analysis.impact])
        sections: dict[str, list[Highlight]] = {}
        for it in ordered:
            if it.analysis.impact == "low":
                continue
            sections.setdefault(it.change.competitor, []).append(
                Highlight(text=it.analysis.summary, change_ids=[it.change.id])
            )
        radar = [
            RadarItem(
                feature=it.analysis.radar_feature or it.change.title,
                seen_at=[it.change.competitor],
                why="Нова фіча конкурента з високим/середнім впливом.",
                effort="M",
                change_ids=[it.change.id],
            )
            for it in ordered
            if it.analysis.radar_feature and it.analysis.impact != "low"
        ][:3]
        return Digest(
            headline=f"Огляд ринку за {period}",
            tldr=[it.analysis.summary for it in ordered[:3]] or ["Суттєвих змін не виявлено."],
            by_competitor=[CompetitorSection(competitor=c, highlights=h) for c, h in
                           sections.items()],
            position_impact=[
                Highlight(text=it.analysis.our_position, change_ids=[it.change.id])
                for it in ordered
                if it.analysis.impact == "high"
            ][:3],
            radar=radar,
        )


def make_backend(*, offline: bool, model: str, api_key: str | None) -> LLMBackend:
    import os

    if offline or not (api_key or os.environ.get("ANTHROPIC_API_KEY")):
        return HeuristicLLM()
    return ClaudeLLM(model, api_key=api_key)
