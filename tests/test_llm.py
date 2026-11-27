import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from finradar.collectors.base import RawItem
from finradar.config import load_our_product
from finradar.detect import mentions
from finradar.llm import ChangeInput, ClaudeLLM, LLMError

PRODUCT = load_our_product(Path(__file__).parents[1] / "config")
CHANGE = ChangeInput(id=1, competitor="monobank", kind="release", title="monobank 9.22",
                     content="Знизили комісію за зняття готівки до 0.5%")

GOOD = {
    "category": "pricing", "impact": "high", "position_effect": "threat",
    "summary": "monobank знизив комісію за зняття готівки до 0.5%.",
    "our_position": "Наш тариф 1% стає менш конкурентним.",
    "radar_feature": None, "confidence": 1.4,
}


class FakeMessages:
    def __init__(self, text: str, stop_reason: str = "end_turn"):
        self.text, self.stop_reason, self.calls = text, stop_reason, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=self.text)])


def fake_llm(text: str, stop_reason: str = "end_turn") -> tuple[ClaudeLLM, FakeMessages]:
    messages = FakeMessages(text, stop_reason)
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return ClaudeLLM("claude-opus-5-5", client=client), messages


def test_claude_analyze_request_shape_and_parsing():
    llm, messages = fake_llm(json.dumps(GOOD, ensure_ascii=False))
    result = llm.analyze(CHANGE, PRODUCT)
    assert result.category == "pricing" and result.confidence == 1.0  # clamped
    req = messages.calls[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["output_config"]["effort"] == "medium"
    assert req["fallbacks"] == "default"
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "Hryvnia Neo" in req["messages"][0]["content"]


def test_claude_refusal_raises():
    llm, _ = fake_llm("", stop_reason="refusal")
    with pytest.raises(LLMError):
        llm.analyze(CHANGE, PRODUCT)


def test_claude_invalid_json_raises():
    llm, _ = fake_llm('{"category": "pricing"}')
    with pytest.raises(LLMError):
        llm.analyze(CHANGE, PRODUCT)


@pytest.mark.parametrize(("text", "aliases", "expected"), [
    ("Wise launches new card", ["Wise"], True),
    ("Otherwise the market is calm", ["Wise"], False),
    ("Клієнти monobank отримали нову функцію", ["monobank", "mono"], True),
    ("Кредити в банках дорожчають", ["А-Банк", "абанк"], False),
])
def test_news_alias_filter(text, aliases, expected):
    assert mentions(RawItem(item_key="1", kind="news", title=text, content=""), aliases) is expected
