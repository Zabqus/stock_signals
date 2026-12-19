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


def format_message(analyses: list[Analysis]) -> str:
    picks = [a for a in analyses if a.is_signal]
    if not picks:
        return "Brak propozycji powyżej progu."
    parts = [f"<b>Propozycje ({len(picks)})</b>"]
    for a in picks:
        icon = "🟢" if a.side == "LONG" else "🔴"
        block = [
            f"{icon} <b>{a.side} {html.escape(a.ticker)}</b>  wynik {a.score:+.1f}",
            f"wejście ~{a.entry:.2f} | SL {a.stop:.2f} | TP {a.take_profit:.2f} | {a.horizon_days} sesji",
        ]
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
