"""Command line interface: `finradar --help`."""

from __future__ import annotations

import logging
import sys
import warnings

warnings.filterwarnings("ignore", message="SOCKS support")

import typer
from rich.console import Console
from rich.markdown import Markdown

from finradar.config import Settings, load_competitors, load_our_product
from finradar.db import Database
from finradar.llm import make_backend
from finradar.pipeline import analyze_pending, build_digest, collect_all
from finradar.render import to_markdown, to_telegram_html

app = typer.Typer(help="FinRadar — моніторинг конкурентів і фінтех-релізів з ШІ-дайджестом.",
                  no_args_is_help=True)
console = Console()

OfflineOpt = typer.Option(False, "--offline", help="Без Claude API: евристичний аналіз")


def _ctx():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles + Cyrillic
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    settings = Settings()
    return settings, Database(settings.finradar_db)


def _llm(settings: Settings, offline: bool):
    llm = make_backend(offline=offline, model=settings.finradar_model,
                       api_key=settings.anthropic_api_key)
    if llm.name == "heuristic-baseline" and not offline:
        console.print("[yellow]ANTHROPIC_API_KEY не задано — використовую офлайн-евристику.")
    return llm


@app.command()
def collect(competitor: str = typer.Option(None, help="Лише один конкурент")) -> None:
    """Зібрати дані з усіх джерел і виявити зміни."""
    settings, db = _ctx()
    report = collect_all(db, load_competitors(settings.finradar_config_dir), settings, competitor)
    console.print(f"Джерел: {report.sources} · нових змін: [bold]{report.new_changes}[/] · "
                  f"базових знімків: {report.baseline} · відфільтровано шуму: {report.filtered} · "
                  f"помилок: {len(report.failed)}")
    for f in report.failed:
        console.print(f"  [red]✗[/] {f}")


@app.command()
def analyze(offline: bool = OfflineOpt) -> None:
    """Проаналізувати нові зміни за допомогою LLM."""
    settings, db = _ctx()
    llm = _llm(settings, offline)
    report = analyze_pending(db, llm, load_our_product(settings.finradar_config_dir))
    console.print(f"Проаналізовано: {report.analyzed} ({llm.name}) · помилок: {len(report.failed)}")
    for f in report.failed:
        console.print(f"  [red]✗[/] {f}")


@app.command()
def digest(
    offline: bool = OfflineOpt,
    days: int = typer.Option(7, help="Період у днях"),
    send: bool = typer.Option(False, "--send", help="Надіслати в Telegram"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Не зберігати в БД"),
) -> None:
    """Згенерувати продуктовий дайджест за період."""
    settings, db = _ctx()
    llm = _llm(settings, offline)
    result = build_digest(db, llm, load_our_product(settings.finradar_config_dir), days)
    if result is None:
        console.print("Немає проаналізованих змін за період.")
        raise typer.Exit()
    md = to_markdown(result.digest, result.period, result.urls)
    console.print(Markdown(md))
    if result.dropped_ids:
        console.print(f"[yellow]Відкинуто вигаданих посилань на зміни: {result.dropped_ids}")
    if not dry_run:
        payload = {"digest": result.digest.model_dump(), "urls": result.urls,
                   "period": result.period, "model": llm.name}
        db.save_digest(result.period, result.period, payload, md)
    if send:
        _send(settings, to_telegram_html(result.digest, result.period, result.urls))


def _send(settings: Settings, html: str) -> None:
    from finradar.delivery.telegram import send_html

    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        console.print("[red]TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не задані.")
        raise typer.Exit(1)
    n = send_html(settings.telegram_bot_token, settings.telegram_chat_id, html)
    console.print(f"[green]Надіслано в Telegram ({n} повідомл.)")


@app.command("run-weekly")
def run_weekly(offline: bool = OfflineOpt, send: bool = typer.Option(True, "--send/--no-send")):
    """Повний цикл: collect → analyze → digest → Telegram."""
    collect(competitor=None)
    analyze(offline=offline)
    digest(offline=offline, days=7, send=send, dry_run=False)


@app.command()
def bot() -> None:
    """Запустити інтерактивного Telegram-бота (/digest, /latest, /competitor)."""
    from finradar.delivery.bot import build_app

    settings, _ = _ctx()
    console.print("Бот запущено. Ctrl+C для зупинки.")
    build_app(settings).run_polling()


@app.command("eval")
def eval_cmd(
    offline: bool = OfflineOpt,
    limit: int = typer.Option(0, help="Перші N прикладів (0 = всі)"),
) -> None:
    """Оцінити якість класифікації на розміченому наборі evals/labeled_changes.jsonl."""
    from finradar.evaluation import run_eval

    settings, _ = _ctx()
    run_eval(_llm(settings, offline), load_our_product(settings.finradar_config_dir), limit,
             console)


if __name__ == "__main__":
    app()
