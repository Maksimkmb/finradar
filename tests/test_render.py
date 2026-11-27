from finradar.llm.schemas import CompetitorSection, Digest, Highlight, RadarItem
from finradar.render import split_message, to_markdown, to_telegram_html

DIGEST = Digest(
    headline="Ціни на перекази падають",
    tldr=["monobank знизив комісію <0.5%>", "Revolut підняв ціни", "Wise запустив відсотки"],
    by_competitor=[CompetitorSection(
        competitor="monobank",
        highlights=[Highlight(text="Комісія за зняття знижена до 0.5%", change_ids=[1])],
    )],
    position_impact=[Highlight(text="Наш тариф 1% виглядає дорожче", change_ids=[1, 2])],
    radar=[RadarItem(feature="BNPL", seen_at=["A-Bank"], why="Збігається з нашою ціллю",
                     effort="L", change_ids=[2])],
)
URLS = {1: "https://example.com/a?x=1&y=2"}


def test_markdown_contains_sections_and_links():
    md = to_markdown(DIGEST, "16.11–23.11.2026", URLS)
    assert "## TL;DR" in md and "## 🎯 На радар" in md
    assert "[1](https://example.com/a?x=1&y=2)" in md and "#2" in md


def test_telegram_html_escapes_text():
    html = to_telegram_html(DIGEST, "16.11–23.11.2026", URLS)
    assert "&lt;0.5%&gt;" in html
    assert 'href="https://example.com/a?x=1&amp;y=2"' in html


def test_split_message_respects_limit_and_lines():
    text = "\n".join(f"<b>рядок {i}</b> " + "x" * 50 for i in range(300))
    chunks = split_message(text, limit=1000)
    assert all(len(c) <= 1000 for c in chunks)
    assert "\n".join(chunks) == text
    assert all(c.count("<b>") == c.count("</b>") for c in chunks)
