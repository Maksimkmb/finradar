"""Structured outputs the LLM must return (validated with Pydantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Category = Literal[
    "pricing",        # тарифи, комісії, ставки, кешбек, ліміти
    "new_feature",    # новий продукт або функція
    "ux",             # редизайн, покращення інтерфейсу
    "security",       # безпека, антифрод, автентифікація
    "regulatory",     # вимоги НБУ/регуляторів, KYC, ліцензії
    "partnership",    # партнерства, інтеграції, нові ринки
    "marketing",      # акції, кампанії, PR без зміни продукту
    "bugfix",         # виправлення помилок, стабільність
    "other",
]
CATEGORIES: tuple[str, ...] = Category.__args__  # type: ignore[attr-defined]

Impact = Literal["high", "medium", "low"]
PositionEffect = Literal["threat", "opportunity", "neutral"]


class ChangeAnalysis(BaseModel):
    category: Category = Field(description="Основний тип зміни")
    impact: Impact = Field(description="Наскільки це важливо для нашого продукту")
    position_effect: PositionEffect = Field(
        description="threat - конкурент отримує перевагу; opportunity - ми можемо скористатися"
    )
    summary: str = Field(description="1-2 речення українською: що саме змінилося")
    our_position: str = Field(description="1-2 речення: як це впливає на нашу позицію")
    radar_feature: str | None = Field(
        description="Фіча, яку варто взяти на радар (коротко), або null"
    )
    confidence: float = Field(description="Впевненість від 0 до 1")

    @field_validator("confidence")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return max(0.0, min(1.0, v))


class Highlight(BaseModel):
    text: str = Field(description="Одне речення про ключову зміну")
    change_ids: list[int] = Field(description="id змін із вхідних даних, на які спирається пункт")


class CompetitorSection(BaseModel):
    competitor: str
    highlights: list[Highlight]


class RadarItem(BaseModel):
    feature: str
    seen_at: list[str] = Field(description="У яких конкурентів помічено")
    why: str = Field(description="Чому це важливо для нас")
    effort: Literal["S", "M", "L"] = Field(description="Орієнтовна складність реалізації")
    change_ids: list[int]


class Digest(BaseModel):
    headline: str = Field(description="Заголовок тижня, до 12 слів")
    tldr: list[str] = Field(description="3 найважливіші висновки тижня")
    by_competitor: list[CompetitorSection]
    position_impact: list[Highlight] = Field(description="Як зміни ринку впливають на нас")
    radar: list[RadarItem] = Field(description="До 3 фіч, які варто взяти на радар")
