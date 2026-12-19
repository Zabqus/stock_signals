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
.venv\Scripts\python -m stock_signals backtest --split 2024-07-01
.venv\Scripts\python -m stock_signals insiders --details      # zakupy insiderów, cały rynek USA
.venv\Scripts\python -m stock_signals insider-backtest --split 2024-07-01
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
| `insider_buying` | zdarzenie insiderskie z ostatnich 30 dni (niżej) | – |

Propozycja pojawia się, gdy |wynik| ≥ `min_score`. Stop = 2×ATR, TP = 2× odległość stopu,
wielkość pozycji z ryzyka 1% konta (`account_size` podaj w USD, bo ceny są w USD).
Wszystkie wagi i progi: [config/settings.yaml](config/settings.yaml).

Newsy i insiderzy liczą się tylko w bieżącym skanie; backtest testuje sygnały cenowe
(wejście na otwarciu następnej sesji, SL przed TP, spread i swap CFD dla shortów).

## Sygnał insiderski (najmocniejszy w testach)

Źródło: [OpenInsider](http://openinsider.com), czyli raporty Form 4 z SEC (pełna historia, bez klucza).
Zdarzenie = w 30 dni insiderzy (bez funduszy, które są tylko 10% akcjonariuszem) kupili za ≥ $500k,
przy czym kupowały ≥ 2 osoby (cluster buy) **albo** kupił CEO/CFO/prezes/przewodniczący.
Pomijane są akcje < $5 i spółki z obrotem < $10 mln dziennie. Ustawienia: sekcja `insiders`.

Backtest 2022–2026 (`insider-backtest`): ~1100 zdarzeń, wejście na otwarciu dzień po raporcie,
porównanie z losowym wejściem w **tych samych** spółkach, po 20 sesjach:

| | trafność | mediana | średnia |
|---|---|---|---|
| do 07.2024: insiderzy / losowe | 50,6% / 47,8% | +0,31% / −0,50% | +0,47% / +0,40% |
| od 07.2024: insiderzy / losowe | 57,5% / 51,8% | +1,41% / +0,43% | +1,99% / +1,97% |

Przewaga w trafności i medianie jest spójna (oba okresy, cluster i CEO osobno, małe i duże spółki),
ale średni zwrot nie jest istotnie wyższy, a ~20% zdarzeń nie ma notowań (spółki wycofane z
giełdy, część to bankruci), co zawyża wynik. To przewaga skromna, nie maszynka do pieniędzy.

Sygnały techniczne z tabeli wyżej **nie biły** losowego wejścia (`backtest --split`), shorty traciły.

## Kontekst Fed z Polymarket

Na początku `scan`, `insiders`, w alertach i na dashboardzie: prawdopodobieństwa decyzji Fed
na dwóch najbliższych posiedzeniach z rynków predykcyjnych Polymarket. Tylko kontekst, bez punktów.

## Homelab 24/7 (Docker / Dockge)

Stack z dwóch kontenerów ([compose.yaml](compose.yaml)):
- **scheduler**: `python -m stock_signals daemon`, czyli skan listy i sprawdzanie insiderów o godzinach
  z sekcji `daemon` w [settings.yaml](config/settings.yaml) (czas Nowego Jorku, pon–pt).
  Telegram dostaje tylko **nowe** propozycje (powtórki są pomijane, baza `data/signals.db`).
- **dashboard**: Streamlit na porcie 8501. **Bez logowania, więc tylko w sieci domowej**
  (z zewnątrz przez VPN, np. Tailscale/WireGuard, a nie przekierowanie portu).

Domyślny harmonogram (czas NY → Polska): insiderzy 8:00, 12:00, 16:45, 20:00 (→ 14:00, 18:00, 22:45, 2:00),
skan listy 16:45 (→ 22:45, po zamknięciu sesji).

Wdrożenie (Dockge trzyma stacki w `/opt/stacks`):

```bash
cd /opt/stacks
git clone https://github.com/Zabqus/stock_signals.git stock-signals
cd stock-signals
cp .env.example .env && nano .env      # token i chat ID bota Telegram
```

W Dockge: menu → „Scan Stacks Folder”, otwórz stack `stock-signals` → **Start** (pierwszy raz zbuduje obraz).
Albo z konsoli: `docker compose up -d --build`. Logi: `docker logs -f stock-signals-scheduler`.

- Konfiguracja: `config/` jest podpięty do kontenera, zmiany w `settings.yaml` / `watchlist.yaml`
  działają po restarcie stacka, bez przebudowy.
- Aktualizacja kodu: `git pull` i `docker compose up -d --build` (samo „Update” w Dockge nie przebuduje obrazu).
- Pierwszy alert po starcie zawiera wszystkie bieżące propozycje (dla aplikacji wszystkie są jeszcze „nowe”), kolejne już tylko nowe.
- Healthcheck: kontener jest „unhealthy”, jeśli pętla harmonogramu stoi dłużej niż 30 min.
- Do testu od razu: `docker compose run --rm scheduler python -m stock_signals daemon --now`.

## Sprawdzanie commitów (GitHub Actions)

[.github/workflows/ci.yml](.github/workflows/ci.yml) uruchamia się po każdym pushu i pull requeście:
1. import każdego modułu z repo (łapie pliki pominięte przez `.gitignore`), kompilacja dashboardu, wczytanie konfiguracji,
2. testy (`pytest`),
3. blokada sekretów: `.env` w repo albo token bota Telegram w kodzie,
4. poprawność `compose.yaml`, build obrazu Dockera i próbny start.

Wynik: znaczek ✓/✗ przy commicie na GitHubie i zakładka **Actions**. Przed `git pull` na homelabie
warto sprawdzić, czy ostatni commit jest zielony.

## Struktura

```
config/            watchlist.yaml, settings.yaml
src/stock_signals/
  data/            prices.py (Yahoo + cache), news.py, openinsider.py, polymarket.py
  indicators.py    SMA, EMA, RSI, MACD, ATR, wolumen, szczyty/dołki
  signals.py       reguły (dodawaj tutaj nowe)
  market.py        kondycja rynku (SPY + VIX)
  scoring.py       wynik, strona, SL/TP, wielkość pozycji
  scanner.py       skan listy
  backtest.py      symulacja sygnałów cenowych vs losowe wejście
  insider_events.py  zakupy → zdarzenia (cluster / CEO)
  insider_scan.py    świeże zdarzenia z całego rynku + poziomy ryzyka
  insider_backtest.py  event study zdarzeń insiderskich
  storage.py       historia propozycji i wysłanych alertów (data/signals.db)
  daemon.py        tryb 24/7: harmonogram + alerty o nowych sygnałach
  alerts/telegram.py
dashboard/app.py   Streamlit: skaner, insiderzy, wykres, backtest
Dockerfile, compose.yaml   kontenery pod Dockge
.github/workflows/ci.yml   sprawdzanie commitów
.claude/skills/    alphaear-news (skill dla Claude Code)
```

## Skill alphaear-news

Zainstalowany w `.claude/skills/alphaear-news` z
[RKiding/Awesome-finance-skills](https://github.com/RKiding/Awesome-finance-skills). To skill dla
Claude'a w czacie, nie część aplikacji. Testy na żywo (12.2026): „gorące newsy” to głównie chińskie
źródła o Chinach (WallstreetCN, Weibo, Zhihu) i Hacker News, a domyślna lista Polymarket to
polityka (nominacje 2028). Dla akcji USA realnie przydatny był pomysł z Polymarket, więc aplikacja
ma własny moduł `data/polymarket.py`, filtrowany do decyzji Fed.

## Dalej (wg planu z notatki)

1. Uruchomić skan i backtest na prawdziwych danych, dostroić wagi/progi.
2. Lepszy sentyment (FinBERT), Form 4 prosto z SEC EDGAR.
3. ~~Harmonogram~~: gotowe – tryb `daemon` w kontenerze (sekcja Homelab).
4. Płatne źródła (options flow, dark pool, short interest), jeśli backtest pokaże sens.
