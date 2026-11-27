"""Push delivery through the Telegram Bot API (used by the weekly cron job)."""

from __future__ import annotations

import httpx

from finradar.render import split_message

API = "https://api.telegram.org/bot{token}/sendMessage"


class TelegramError(Exception):
    pass


def send_html(token: str, chat_id: str, html: str, client: httpx.Client | None = None) -> int:
    """Send (possibly long) HTML text; returns number of messages sent."""
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        chunks = split_message(html)
        for chunk in chunks:
            resp = client.post(
                API.format(token=token),
                json={
                    "chat_id": chat_id,
                    "text": chunk,
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                },
            )
            data = resp.json()
            if not data.get("ok"):
                raise TelegramError(data.get("description", f"HTTP {resp.status_code}"))
        return len(chunks)
    finally:
        if own:
            client.close()
