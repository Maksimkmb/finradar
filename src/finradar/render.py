"""Render a Digest to Markdown (console/README/DB) and Telegram HTML."""

from __future__ import annotations

from html import escape

from finradar.llm.schemas import Digest, Highlight

EFFECT_ICON = {"S": "🟢", "M": "🟡", "L": "🔴"}


def _md_refs(ids: list[int], urls: dict[int, str]) -> str:
    refs = [f"[{i}]({urls[i]})" if i in urls else f"#{i}" for i in ids]
    return f" ({', '.join(refs)})" if refs else ""


def _html_refs(ids: list[int], urls: dict[int, str]) -> str:
    refs = [
        f'<a href="{escape(urls[i], quote=True)}">{i}</a>' if i in urls else f"#{i}" for i in ids
    ]
    return f" ({', '.join(refs)})" if refs else ""


def to_markdown(d: Digest, period: str, urls: dict[int, str]) -> str:
    out = [f"# 📡 FinRadar · {period}", f"**{d.headline}**", "", "## TL;DR"]
    out += [f"- {x}" for x in d.tldr]
    if d.by_competitor:
        out += ["", "## Що нового на ринку"]
        for sec in d.by_competitor:
            out.append(f"### {sec.competitor}")
            out += [f"- {h.text}{_md_refs(h.change_ids, urls)}" for h in sec.highlights]
    if d.position_impact:
        out += ["", "## Вплив на нашу позицію"]
        out += [f"- {h.text}{_md_refs(h.change_ids, urls)}" for h in d.position_impact]
    if d.radar:
        out += ["", "## 🎯 На радар"]
        for r in d.radar:
            out.append(
                f"- **{r.feature}** ({', '.join(r.seen_at)}; складність {r.effort}) — {r.why}"
                f"{_md_refs(r.change_ids, urls)}"
            )
    return "\n".join(out) + "\n"


def _html_list(items: list[Highlight], urls: dict[int, str]) -> list[str]:
    return [f"• {escape(h.text)}{_html_refs(h.change_ids, urls)}" for h in items]


def to_telegram_html(d: Digest, period: str, urls: dict[int, str]) -> str:
    out = [f"<b>📡 FinRadar · {escape(period)}</b>", f"<i>{escape(d.headline)}</i>", "",
           "<b>TL;DR</b>"]
    out += [f"• {escape(x)}" for x in d.tldr]
    if d.by_competitor:
        out += ["", "<b>Що нового на ринку</b>"]
        for sec in d.by_competitor:
            out.append(f"\n<u>{escape(sec.competitor)}</u>")
            out += _html_list(sec.highlights, urls)
    if d.position_impact:
        out += ["", "<b>Вплив на нашу позицію</b>"]
        out += _html_list(d.position_impact, urls)
    if d.radar:
        out += ["", "<b>🎯 На радар</b>"]
        for r in d.radar:
            out.append(
                f"{EFFECT_ICON.get(r.effort, '')} <b>{escape(r.feature)}</b> "
                f"({escape(', '.join(r.seen_at))}) — {escape(r.why)}"
                f"{_html_refs(r.change_ids, urls)}"
            )
    return "\n".join(out)


def split_message(text: str, limit: int = 4096) -> list[str]:
    """Split on line boundaries so no HTML tag is cut (each line is self-contained)."""
    chunks: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:  # pathological single line
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks
