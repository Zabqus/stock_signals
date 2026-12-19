"""Alerty na Telegram.

Konfiguracja (raz):
  1. W Telegramie napisz do @BotFather → /newbot → dostaniesz token.
  2. Napisz cokolwiek do swojego bota, potem otwórz
     https://api.telegram.org/bot<TOKEN>/getUpdates i odczytaj chat.id.
  3. Wpisz oba do .env (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).
"""
from __future__ import annotations

import html
import logging

import requests

from stock_signals.scoring import Analysis

log = logging.getLogger(__name__)
MAX_LEN = 4000  # limit Telegrama to 4096 znaków


def format_message(analyses: list[Analysis], title: str = "Propozycje", macro: list[str] | None = None) -> str:
    picks = [a for a in analyses if a.is_signal]
    if not picks:
        return f"{title}: brak propozycji."
    parts = [f"<b>{html.escape(title)} ({len(picks)})</b>"]
    if macro:
        parts.append("\n".join(html.escape(m) for m in macro))
    for a in picks:
        icon = "🟢" if a.side == "LONG" else "🔴"
        block = [f"{icon} <b>{a.side} {html.escape(a.ticker)}</b>  wynik {a.score:+.1f}"]
        if a.entry is not None:
            block.append(html.escape(a.levels_text()))
        block += [f"+ {html.escape(r)}" for r in a.bull] + [f"− {html.escape(r)}" for r in a.bear]
        parts.append("\n".join(block))
    parts.append("<i>Narzędzie analityczne, nie porada inwestycyjna. Short w XTB = CFD.</i>")
    return "\n\n".join(parts)


def send(text: str, token: str, chat_id: str) -> bool:
    if not token or not chat_id:
        log.warning("Brak TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID w .env – pomijam alert.")
        return False
    ok = True
    for i in range(0, len(text), MAX_LEN):
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text[i:i + MAX_LEN], "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=15,
        )
        if not resp.ok:
            log.error("Telegram odrzucił wiadomość: %s", resp.text[:200])
            ok = False
    return ok
