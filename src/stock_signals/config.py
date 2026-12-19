"""Wczytywanie konfiguracji (config/*.yaml) i zmiennych środowiskowych (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

# STOCK_SIGNALS_HOME pozwala wskazać katalog z config/ i data/ (np. /app w kontenerze)
ROOT = Path(os.getenv("STOCK_SIGNALS_HOME") or Path(__file__).resolve().parents[2])
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"


@dataclass
class Config:
    settings: dict[str, Any]
    tickers: list[str]
    benchmark: str = "SPY"
    volatility_index: str = "^VIX"
    env: dict[str, str] = field(default_factory=dict)

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.settings.get(section, {}).get(key, default)


def _flatten_tickers(raw: Any) -> list[str]:
    if isinstance(raw, dict):
        out: list[str] = []
        for group in raw.values():
            out.extend(_flatten_tickers(group))
        return out
    if isinstance(raw, list):
        return [str(t).strip().upper() for t in raw if str(t).strip()]
    return []


def load_config(config_dir: Path | None = None) -> Config:
    config_dir = config_dir or CONFIG_DIR
    load_dotenv(ROOT / ".env")

    settings = yaml.safe_load((config_dir / "settings.yaml").read_text(encoding="utf-8")) or {}
    watch = yaml.safe_load((config_dir / "watchlist.yaml").read_text(encoding="utf-8")) or {}

    tickers = list(dict.fromkeys(_flatten_tickers(watch.get("tickers", []))))  # bez duplikatów
    env_keys = ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "FINNHUB_API_KEY"]
    env = {k: os.getenv(k, "") for k in env_keys}

    return Config(
        settings=settings,
        tickers=tickers,
        benchmark=watch.get("benchmark", "SPY"),
        volatility_index=watch.get("volatility_index", "^VIX"),
        env=env,
    )
