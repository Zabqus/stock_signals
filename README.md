# stock_signals – skaner sygnałów long / short

Narzędzie analityczne z alertami dla rynku akcji USA i ETF-ów światowych. **Nie składa zleceń**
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
.venv\Scripts\python -m stock_signals paper                # wyniki paper trading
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
giełdy, część to bankruci), co zawyża wynik. Przewaga jest umiarkowana.

Sygnały techniczne z tabeli wyżej **nie biły** losowego wejścia (`backtest --split`), shorty traciły.

## Kontekst Fed z Polymarket

Na początku `scan`, `insiders`, w alertach i na dashboardzie: prawdopodobieństwa decyzji Fed
na dwóch najbliższych posiedzeniach z rynków predykcyjnych Polymarket. Tylko kontekst, bez punktów.

## Paper trading (wyniki na żywo)

Każda propozycja skanera i każde zdarzenie insiderskie otwiera wirtualną pozycję, rozliczaną na
rzeczywistych notowaniach według zasad backtestu: wejście na otwarciu pierwszej sesji po sygnale,
SL/TP sprawdzane na świecach dziennych (przy jednoczesnym dotknięciu liczy się SL), wyjście na
zamknięciu ostatniej sesji okna, spread oraz swap CFD dla shortów. Niedokończona sesja jest pomijana.

- skaner: jedna otwarta pozycja na spółkę i kierunek (sygnał trwający kilka sesji nie mnoży pozycji),
- insiderzy: jedna pozycja na zdarzenie, bez TP, wyjście po 20 sesjach od raportu,
- wynik porównywany z S&P 500 w tych samych dniach.

Pozycje są w `data/signals.db` (tabela `paper_trades`). Tryb `daemon` rozlicza je po każdym zadaniu
i wysyła na Telegram podsumowanie zamkniętych (`daemon.paper_alerts`). Podgląd: zakładka **Wyniki**
w dashboardzie albo `python -m stock_signals paper`. Wnioski mają sens dopiero przy kilkudziesięciu
zamkniętych pozycjach.

## Uruchomienie w kontenerach

Obraz jest publikowany przez CI w GitHub Container Registry: `ghcr.io/zabqus/stock_signals:latest`.
[compose.yaml](compose.yaml) uruchamia dwie usługi z tego obrazu:

| Usługa | Opis |
|---|---|
| `scheduler` | `python -m stock_signals daemon`: skan listy obserwowanych i zakupów insiderów według harmonogramu, alerty Telegram wyłącznie o nowych propozycjach |
| `dashboard` | interfejs Streamlit na porcie `8501` |

```bash
mkdir stock-signals && cd stock-signals
curl -O https://raw.githubusercontent.com/Zabqus/stock_signals/main/compose.yaml
curl -o .env https://raw.githubusercontent.com/Zabqus/stock_signals/main/.env.example   # uzupełnij
docker compose up -d
docker compose logs -f scheduler
```

Menedżery stacków (np. Dockge, Portainer) przyjmują zawartość `compose.yaml` bez zmian. Zmienne
z `.env.example` można podać w ich edytorze zmiennych środowiskowych.

Konfiguracja i dane:
- `./config`: przy pierwszym starcie trafiają tu domyślne `settings.yaml` i `watchlist.yaml`. Zmiany
  obowiązują po restarcie kontenerów, bez przebudowy obrazu.
- `./data`: cache notowań i danych insiderów, baza propozycji oraz wysłanych alertów (`signals.db`).

Harmonogram (sekcja `daemon` w `settings.yaml`, czas America/New_York, dni robocze):

| Zadanie | Domyślne godziny (NY) | Czas polski |
|---|---|---|
| zakupy insiderów | 08:00, 12:00, 16:45, 20:00 | 14:00, 18:00, 22:45, 02:00 |
| skan listy obserwowanych | 16:45 | 22:45 |

Uwagi eksploatacyjne:
- Pierwszy alert po starcie obejmuje wszystkie bieżące propozycje, kolejne wyłącznie nowe.
- Healthcheck oznacza `scheduler` jako `unhealthy`, gdy pętla harmonogramu nie działa dłużej niż 30 minut.
- Natychmiastowe wykonanie wszystkich zadań: `docker compose run --rm scheduler python -m stock_signals daemon --now`.
- Aktualizacja: `docker compose pull && docker compose up -d`.
- Dashboard nie ma uwierzytelniania. Udostępniaj go wyłącznie w sieci lokalnej lub przez VPN.

## Ciągła integracja

[.github/workflows/ci.yml](.github/workflows/ci.yml) uruchamia się przy każdym pushu i pull requeście:
1. import wszystkich modułów pakietu, kompilacja dashboardu i wczytanie konfiguracji,
2. testy jednostkowe (`pytest`),
3. kontrola sekretów (plik `.env` lub token bota Telegram w repozytorium),
4. walidacja `compose.yaml`, build obrazu i test uruchomienia,
5. na gałęzi `main`: publikacja obrazu w `ghcr.io` (tagi `latest` i skrót commita).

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
  paper.py         paper trading: wirtualne pozycje i ich rozliczanie
  market_calendar.py  kalendarz sesji NYSE
  daemon.py        tryb ciągły: harmonogram i alerty o nowych sygnałach
  alerts/telegram.py
dashboard/app.py   Streamlit: skaner, insiderzy, wyniki, wykres, backtest
Dockerfile, compose.yaml   obraz i uruchomienie w kontenerach
.github/workflows/ci.yml   ciągła integracja i publikacja obrazu
```
