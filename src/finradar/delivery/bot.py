"""Interactive Telegram bot: read the latest digest and recent changes on demand."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from html import escape

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

from finradar.config import Settings, load_competitors
from finradar.db import Database
from finradar.llm.schemas import Digest
from finradar.render import split_message, to_telegram_html

HELP = (
    "<b>FinRadar</b> — моніторинг конкурентів і фінтех-релізів.\n\n"
    "/digest — останній тижневий дайджест\n"
    "/latest — зміни за останні 7 днів\n"
    "/competitor &lt;назва&gt; — зміни конкретного конкурента\n"
    "/sources — що ми відстежуємо"
)


def build_app(settings: Settings) -> Application:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    db = Database(settings.finradar_db)
    app = Application.builder().token(settings.telegram_bot_token).build()

    async def reply(update: Update, html: str) -> None:
        for chunk in split_message(html):
            await update.effective_message.reply_text(
                chunk, parse_mode=ParseMode.HTML, disable_web_page_preview=True
            )

    async def start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        await reply(update, HELP)

    async def digest(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        row = db.latest_digest()
        if row is None:
            await reply(update, "Дайджестів ще немає. Запустіть <code>finradar run-weekly</code>.")
            return
        payload = json.loads(row["payload"])
        d = Digest.model_validate(payload["digest"])
        urls = {int(k): v for k, v in payload.get("urls", {}).items()}
        await reply(update, to_telegram_html(d, payload["period"], urls))

    def changes_html(competitor: str | None) -> str:
        since = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
        rows = db.changes_since(since, competitor)
        if not rows:
            return "За останні 7 днів змін не знайдено."
        lines = [f"<b>Зміни за 7 днів ({len(rows)})</b>"]
        for r in rows[-40:]:
            title = escape(r.title)
            link = f'<a href="{escape(r.url, quote=True)}">{title}</a>' if r.url else title
            lines.append(f"• <b>{escape(r.competitor)}</b> [{r.kind}] {link}")
        return "\n".join(lines)

    async def latest(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        await reply(update, changes_html(None))

    async def competitor(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await reply(update, "Використання: /competitor monobank")
            return
        await reply(update, changes_html(" ".join(context.args)))

    async def sources(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        lines = ["<b>Відстежувані джерела</b>"]
        for c in load_competitors(settings.finradar_config_dir):
            types = ", ".join(sorted({s.type for s in c.sources}))
            lines.append(f"• <b>{escape(c.name)}</b> ({c.region}): {types}")
        await reply(update, "\n".join(lines))

    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("digest", digest))
    app.add_handler(CommandHandler("latest", latest))
    app.add_handler(CommandHandler("competitor", competitor))
    app.add_handler(CommandHandler("sources", sources))
    return app
