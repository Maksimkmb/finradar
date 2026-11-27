"""Settings (env) and YAML configuration (competitors, our product profile)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    finradar_model: str = "claude-opus-5-5"
    finradar_db: Path = Path("data/finradar.db")
    finradar_config_dir: Path = Path("config")
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    anthropic_api_key: str | None = None

    # Polite scraping
    user_agent: str = "FinRadar/0.1 (competitor-monitoring pet project)"
    request_delay_s: float = 1.0
    request_timeout_s: float = 20.0


SourceType = Literal["appstore", "googleplay", "rss", "news", "webpage"]


class SourceConfig(BaseModel):
    type: SourceType
    # appstore / googleplay
    app_id: str | None = None
    country: str = "ua"
    lang: str = "uk"
    # rss / webpage
    url: str | None = None
    # news (Google News RSS search)
    query: str | None = None
    # webpage
    render_js: bool = False
    label: str | None = None

    def key(self, competitor: str) -> str:
        ident = self.app_id or self.url or self.query or "?"
        return f"{competitor}:{self.type}:{ident}"


class Competitor(BaseModel):
    name: str
    region: str = "UA"
    # Spellings used to check that a news item is really about this competitor
    aliases: list[str] = Field(default_factory=list)
    sources: list[SourceConfig] = Field(default_factory=list)

    def all_aliases(self) -> list[str]:
        return [self.name, *self.aliases]


class CompetitorsFile(BaseModel):
    competitors: list[Competitor]


class OurProduct(BaseModel):
    name: str
    description: str
    segments: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    pricing: list[str] = Field(default_factory=list)
    strategic_goals: list[str] = Field(default_factory=list)

    def as_prompt(self) -> str:
        def block(title: str, items: list[str]) -> str:
            return f"{title}:\n" + "\n".join(f"- {i}" for i in items) if items else ""

        parts = [
            f"Продукт: {self.name}",
            self.description,
            block("Сегменти", self.segments),
            block("Ключові фічі", self.features),
            block("Тарифи", self.pricing),
            block("Стратегічні цілі", self.strategic_goals),
        ]
        return "\n\n".join(p for p in parts if p)


def load_competitors(config_dir: Path) -> list[Competitor]:
    data = yaml.safe_load((config_dir / "competitors.yaml").read_text(encoding="utf-8"))
    return CompetitorsFile.model_validate(data).competitors


def load_our_product(config_dir: Path) -> OurProduct:
    data = yaml.safe_load((config_dir / "our_product.yaml").read_text(encoding="utf-8"))
    return OurProduct.model_validate(data)
