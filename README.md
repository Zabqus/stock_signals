# stock_signals – skaner sygnałów long / short

Narzędzie analityczne + alerty dla rynku USA i ETF-ów światowych. **Nie składa zleceń**
(XTB wyłączył API w marcu 2025): propozycje sprawdzasz i otwierasz ręcznie w xStation.
Short na akcjach w XTB = CFD (dźwignia, swap za noc), dlatego shorty mają krótszy horyzont.

> Narzędzie, nie porada inwestycyjna. Najpierw backtest i konto demo.

## Start

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dashboard,dev]"
copy .env.example .env      # uzupełnij Telegram (opcjonalnie Finnhub)
```

```powershell
.venv\Scripts\python -m stock_signals scan             # skan listy z config/watchlist.yaml
.venv\Scripts\python -m stock_signals scan --alert     # + Telegram
.venv\Scripts\python -m stock_signals scan -t NVDA AMD --no-events
.venv\Scripts\python -m stock_signals backtest --out trades.csv
.venv\Scripts\python -m stock_signals dashboard        # http://localhost:8501
.venv\Scripts\python -m pytest
```

## Jak to działa

```
dane (Yahoo) → wskaźniki → reguły (+1/-1) → wynik = Σ waga × kierunek → LONG/SHORT + SL/TP/wielkość
```

| Reguła | Byczy (+1) | Niedźwiedzi (-1) |
|---|---|---|
| `trend` | cena > SMA50 > SMA200 | cena < SMA50 < SMA200 |
| `macd_cross` | MACD przeciął sygnał w górę (ost. 3 sesje) | w dół |
| `rsi_reversal` | RSI odbija spod 30 | RSI zawraca znad 70 |
| `breakout` | zamknięcie nad szczytem 20 sesji, wolumen ≥1.5× | pod dołkiem 20 sesji |
| `volume_spike` | wolumen ≥2.5× na wzrostowej świecy | na spadkowej |
| `market_regime` | SPY nad SMA200 i VIX < 20 | SPY pod SMA200 lub VIX > 30 |
| `news_sentiment` | wydźwięk newsów > +0.2 | < −0.2 |
| `insider_buying` | zakupy insiderów ≥ $100k / 90 dni | – |

Propozycja pojawia się, gdy |wynik| ≥ `min_score`. Stop = 2×ATR, TP = 2× odległość stopu,
wielkość pozycji z ryzyka 1% konta (`account_size` podaj w USD, bo ceny są w USD).
Wszystkie wagi i progi: [config/settings.yaml](config/settings.yaml).

Newsy i insiderzy liczą się tylko w bieżącym skanie; backtest testuje sygnały cenowe
(wejście na otwarciu następnej sesji, SL przed TP, spread i swap CFD dla shortów).

## Struktura

```
config/            watchlist.yaml, settings.yaml
src/stock_signals/
  data/            prices.py (Yahoo + cache), news.py, insiders.py
  indicators.py    SMA, EMA, RSI, MACD, ATR, wolumen, szczyty/dołki
  signals.py       reguły (dodawaj tutaj nowe)
  market.py        kondycja rynku (SPY + VIX)
  scoring.py       wynik, strona, SL/TP, wielkość pozycji
  scanner.py       skan listy
  backtest.py      symulacja na historii
  storage.py       historia propozycji w data/signals.db
  alerts/telegram.py
dashboard/app.py   Streamlit: skaner, wykres, backtest
.claude/skills/    alphaear-news (skill dla Claude Code)
```

## Skill alphaear-news

Zainstalowany w projekcie (`.claude/skills/alphaear-news`) z
[RKiding/Awesome-finance-skills](https://github.com/RKiding/Awesome-finance-skills).
Daje Claude'owi dostęp do gorących newsów (WallstreetCN, Hacker News, głównie źródła chińskie)
i rynków predykcyjnych Polymarket (np. szanse obniżki stóp przez Fed). Używasz go, prosząc
Claude'a w tym folderze np. „sprawdź Polymarket pod kątem Fed”. Wymaga `loguru` (jest w .venv).

Przydatne później z tego samego repo: `alphaear-sentiment` (FinBERT zamiast słownika w
`data/news.py`), `alphaear-signal-tracker`.

```powershell
npx skills add RKiding/Awesome-finance-skills -s alphaear-sentiment -a claude-code -p
```

## Dalej (wg planu z notatki)

1. Uruchomić skan i backtest na prawdziwych danych, dostroić wagi/progi.
2. Lepszy sentyment (FinBERT), Form 4 prosto z SEC EDGAR.
3. Harmonogram: Harmonogram zadań Windows → `scan --alert` codziennie po zamknięciu sesji USA (22:15).
4. Płatne źródła (options flow, dark pool, short interest), jeśli backtest pokaże sens.
