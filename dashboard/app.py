"""Dashboard: python -m stock_signals dashboard  (albo: streamlit run dashboard/app.py)"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from stock_signals import paper
from stock_signals.backtest import run_backtest, summarize
from stock_signals.config import load_config
from stock_signals.data.polymarket import fed_outlook
from stock_signals.insider_scan import insider_ideas
from stock_signals.market_calendar import add_sessions, exit_date
from stock_signals.scanner import load_regime, prepare, scan

st.set_page_config(page_title="Stock signals", layout="wide")
cfg = load_config()


@st.cache_data(ttl=3600, show_spinner="Skanuję rynek…")
def cached_scan(tickers: tuple[str, ...], with_events: bool):
    return scan(cfg, list(tickers), with_events)


@st.cache_data(ttl=3600, show_spinner="Pobieram zakupy insiderów…")
def cached_insiders():
    return insider_ideas(cfg)


@st.cache_data(ttl=3600)
def cached_fed():
    return fed_outlook()


@st.cache_data(ttl=3600)
def cached_prepared(ticker: str):
    p = prepare(cfg, ticker, load_regime(cfg))
    return None if p is None else (p.df, p.score)


with st.sidebar:
    st.header("Ustawienia")
    tickers = st.multiselect("Tickery", cfg.tickers, default=cfg.tickers)
    extra = st.text_input("Dodatkowe tickery (spacja)", "")
    tickers = list(dict.fromkeys(tickers + extra.upper().split()))
    with_events = st.checkbox("Newsy i insiderzy (wolniej)", value=True)
    if st.button("Odśwież dane"):
        st.cache_data.clear()
    st.caption("Narzędzie analityczne, nie porada inwestycyjna. Short w XTB = CFD.")

for line in cached_fed():
    st.info(line)

tab_scan, tab_ins, tab_res, tab_chart, tab_bt = st.tabs(["Skaner", "Insiderzy", "Wyniki", "Wykres", "Backtest"])

results = cached_scan(tuple(tickers), with_events) if tickers else []

CELL_BG = "#22211d"   # tło komórek: ciemniejsze od białego, odróżnia tabelę od tła strony


def table(df: pd.DataFrame, **kwargs) -> None:
    """Wszystkie tabele w jednym stylu: ciemne komórki, czarne linie (motyw w .streamlit/config.toml)."""
    if len(df) <= 15:  # krótkie tabele bez przewijania w środku
        kwargs.setdefault("height", 35 * (len(df) + 1) + 3)
    st.dataframe(df.style.set_properties(**{"background-color": CELL_BG}), width="stretch", **kwargs)


def reasons(a) -> str:
    return " · ".join([f"＋ {r}" for r in a.bull] + [f"－ {r}" for r in a.bear])


PRICE = st.column_config.NumberColumn(format="%.2f")
PCT = st.column_config.NumberColumn(format="%.1f%%")
DATE = st.column_config.DateColumn(format="DD.MM.YYYY")
SCORE = st.column_config.NumberColumn(format="%+.2f")

with tab_scan:
    picks = [a for a in results if a.is_signal]
    rest = [a for a in results if not a.is_signal]
    min_score = float(cfg.get("thresholds", "min_score", 2.5))

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Przeskanowane", len(results))
    c2.metric("🟢 LONG", sum(a.side == "LONG" for a in picks))
    c3.metric("🔴 SHORT", sum(a.side == "SHORT" for a in picks))
    if results:
        last = max(a.date for a in results)
        c4.metric("Dane z sesji", f"{last:%d.%m}", help=f"{last:%d.%m.%Y}. Nowa sesja pojawia się po zamknięciu giełdy w USA (ok. 22:00 czasu polskiego).")

    st.subheader("Propozycje")
    st.caption(f"Propozycja pojawia się przy wyniku ≥ +{min_score:g} (LONG) lub ≤ −{min_score:g} (SHORT). "
               "Wejście na pierwszej sesji po sygnale, wyjście przy SL, TP albo na zamknięciu w dniu „wyjście do”. "
               "LONG zarabia na wzroście (SL pod ceną), SHORT na spadku (SL nad ceną).")
    if picks:
        table(pd.DataFrame([{
            "strona": ("🟢 LONG" if a.side == "LONG" else "🔴 SHORT"),
            "ticker": a.ticker,
            "wynik": a.score,
            "cena": a.entry,
            "SL": a.stop,
            "TP": a.take_profit,
            "ryzyko do SL": abs(a.stop / a.entry - 1) * 100,
            "zysk do TP": abs(a.take_profit / a.entry - 1) * 100 if a.take_profit else None,
            "szt.": a.qty,
            "ryzyko $": a.risk_amount,
            "wejście": add_sessions(a.date, 1),
            "wyjście do": exit_date(a.date, a.horizon_days),
            "uzasadnienie": reasons(a),
        } for a in picks]), hide_index=True, column_config={
            "wynik": SCORE, "cena": PRICE, "SL": PRICE, "TP": PRICE,
            "ryzyko do SL": PCT, "zysk do TP": PCT,
            "ryzyko $": st.column_config.NumberColumn(format="%.0f"),
            "wejście": DATE, "wyjście do": DATE,
            "uzasadnienie": st.column_config.TextColumn(width="large"),
        })
    else:
        st.info("Brak propozycji powyżej progu.")

    st.subheader("Pozostałe spółki")
    st.caption("Bez propozycji. „Do progu” = ile punktów brakuje do propozycji LONG/SHORT.")
    if rest:
        table(pd.DataFrame([{
            "ticker": a.ticker,
            "wynik": a.score,
            "do progu": max(min_score - abs(a.score), 0),
            "kierunek": "↑" if a.score > 0 else ("↓" if a.score < 0 else "·"),
            "zamknięcie": a.close,
            "RSI": a.rsi,
            "wolumen x": a.vol_ratio,
            "sygnały": reasons(a),
        } for a in rest]), hide_index=True, column_config={
            "wynik": SCORE, "do progu": st.column_config.NumberColumn(format="%.2f"),
            "zamknięcie": PRICE, "RSI": st.column_config.NumberColumn(format="%.0f"),
            "wolumen x": st.column_config.NumberColumn(format="%.1fx"),
            "sygnały": st.column_config.TextColumn(width="large"),
        })

    news_picks = [a for a in picks if a.news]
    if news_picks:
        st.subheader("Newsy przy propozycjach")
        for a in news_picks:
            with st.expander(f"{a.ticker}: {len(a.news)} nagłówków"):
                for n in a.news:
                    st.markdown(f"- {n}")

with tab_ins:
    st.write("Świeże zakupy insiderów (cluster buy albo CEO/CFO) w płynnych spółkach z całego rynku USA. "
             "Backtest 2022–2026: ok. +5 pp trafności i wyższa mediana niż losowe wejście, "
             "średni zwrot bez istotnej przewagi. Trzymanie 20 sesji, bez TP.")
    ideas = cached_insiders()
    active = [a for a in ideas if a.is_signal]
    done = [a for a in ideas if not a.is_signal]

    c1, c2, c3 = st.columns(3)
    c1.metric("Zdarzenia (30 dni)", len(ideas))
    c2.metric("🟢 W oknie trzymania", len(active))
    c3.metric("Po oknie 20 sesji", len(done))

    def tech(a) -> str:
        return " · ".join(r.replace("[tech] ", "＋ ") for r in a.bull if r.startswith("[tech]")) + \
            "".join(" · " + r.replace("[tech] ", "－ ") for r in a.bear if r.startswith("[tech]"))

    st.subheader("W oknie trzymania")
    st.caption("LONG od otwarcia sesji po raporcie do zamknięcia w dniu „wyjście do” (20 sesji). "
               "SL z ATR służy do wielkości pozycji, TP nie ma (tak był testowany sygnał).")
    if active:
        table(pd.DataFrame([{
            "ticker": a.ticker,
            "spółka": a.extra.get("company", ""),
            "zakupy $": a.extra.get("value"),
            "kto": a.extra.get("who", ""),
            "raport": a.extra.get("report_date"),
            "od raportu": a.extra.get("since_pct"),
            "cena": a.close,
            "SL": a.stop,
            "ryzyko do SL": abs(a.stop / a.close - 1) * 100 if a.stop else None,
            "szt.": a.qty,
            "ryzyko $": a.risk_amount,
            "zostało sesji": a.horizon_days,
            "wyjście do": exit_date(a.date, a.horizon_days),
            "technika": tech(a),
        } for a in active]), hide_index=True, column_config={
            "zakupy $": st.column_config.NumberColumn(format="$%,.0f"),
            "raport": DATE, "wyjście do": DATE,
            "od raportu": st.column_config.NumberColumn(format="%+.1f%%"),
            "cena": PRICE, "SL": PRICE, "ryzyko do SL": PCT,
            "ryzyko $": st.column_config.NumberColumn(format="%.0f"),
            "technika": st.column_config.TextColumn(width="large"),
        })
    else:
        st.info("Brak zdarzeń w oknie trzymania.")

    if done:
        st.subheader("Po oknie 20 sesji")
        st.caption("Okno z backtestu minęło – już nie są propozycjami, zostają do wglądu.")
        table(pd.DataFrame([{
            "ticker": a.ticker,
            "spółka": a.extra.get("company", ""),
            "zakupy $": a.extra.get("value"),
            "kto": a.extra.get("who", ""),
            "raport": a.extra.get("report_date"),
            "od raportu": a.extra.get("since_pct"),
            "cena": a.close,
        } for a in done]), hide_index=True, column_config={
            "zakupy $": st.column_config.NumberColumn(format="$%,.0f"),
            "raport": DATE, "od raportu": st.column_config.NumberColumn(format="%+.1f%%"), "cena": PRICE,
        })

    with st.expander("Kto kupował (nazwiska i funkcje)"):
        for a in ideas:
            st.markdown(f"**{a.ticker}** – {a.extra.get('insiders', '')}")

with tab_res:
    st.write("Paper trading: każda propozycja otwiera wirtualną pozycję, rozliczaną na prawdziwych notowaniach "
             "według zasad z backtestu (wejście na otwarciu sesji po sygnale, SL/TP na świecach dziennych, "
             "wyjście w dniu „wyjście do”, spread i swap CFD dla shortów). To test na danych, których nie było "
             "w backteście.")
    if st.button("Rozlicz teraz"):
        with st.spinner("Rozliczam pozycje…"):
            n = len(paper.update_trades(cfg))
        st.success(f"Zamknięte w tym przebiegu: {n}")
    trades = paper.load_trades()
    if trades.empty:
        st.info("Brak pozycji. Powstaną z kolejnych propozycji skanera i insiderów (tryb daemon robi to sam).")
    else:
        closed = trades[trades.status == "closed"]
        live = trades[trades.status != "closed"].copy()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Otwarte / oczekujące", len(live))
        c2.metric("Zamknięte", len(closed))
        c3.metric("Trafność", f"{100 * (closed.ret_pct > 0).mean():.0f}%" if len(closed) else "–")
        c4.metric("Śr. wynik", f"{closed.ret_pct.mean():+.2f}%" if len(closed) else "–")

        stats = paper.summary(trades)
        if not stats.empty:
            st.subheader("Podsumowanie")
            st.caption("„vs S&P 500” = wynik ponad rynek w tych samych dniach (dla shortów: o ile spółka była "
                       "słabsza od rynku). Wiarygodne dopiero przy kilkudziesięciu zamkniętych pozycjach.")
            table(stats.reset_index().rename(columns={"source": "źródło", "side": "strona"}), hide_index=True)

        side_label = {"LONG": "🟢 LONG", "SHORT": "🔴 SHORT"}
        if not live.empty:
            st.subheader("Otwarte i oczekujące")
            direction = live["side"].map({"LONG": 1}).fillna(-1)
            live["teraz"] = direction * (live["last_price"] / live["entry_price"] - 1) * 100
            table(pd.DataFrame({
                "strona": live["side"].map(side_label), "ticker": live["ticker"], "źródło": live["source"],
                "status": live["status"].map({"pending": "czeka na wejście", "open": "otwarta"}),
                "wejście": pd.to_datetime(live["entry_date"]), "cena wejścia": live["entry_price"],
                "SL": live["stop"], "TP": live["take_profit"], "kurs": live["last_price"],
                "wynik teraz": live["teraz"], "wyjście do": pd.to_datetime(live["exit_by"]),
            }), hide_index=True, column_config={
                "wejście": DATE, "wyjście do": DATE, "cena wejścia": PRICE, "SL": PRICE, "TP": PRICE,
                "kurs": PRICE, "wynik teraz": st.column_config.NumberColumn(format="%+.2f%%"),
            })

        if not closed.empty:
            st.subheader("Zamknięte")
            table(pd.DataFrame({
                "strona": closed["side"].map(side_label), "ticker": closed["ticker"], "źródło": closed["source"],
                "wejście": pd.to_datetime(closed["entry_date"]), "wyjście": pd.to_datetime(closed["exit_date"]),
                "cena wejścia": closed["entry_price"], "cena wyjścia": closed["exit_price"],
                "powód": closed["exit_reason"], "wynik": closed["ret_pct"], "S&P 500": closed["spy_ret_pct"],
            }), hide_index=True, column_config={
                "wejście": DATE, "wyjście": DATE, "cena wejścia": PRICE, "cena wyjścia": PRICE,
                "wynik": st.column_config.NumberColumn(format="%+.2f%%"),
                "S&P 500": st.column_config.NumberColumn(format="%+.2f%%"),
            })

with tab_chart:
    if tickers:
        ticker = st.selectbox("Spółka", tickers)
        data = cached_prepared(ticker)
        if data is None:
            st.warning("Brak danych.")
        else:
            df, score = data
            df = df.tail(250)
            fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.6, 0.2, 0.2], vertical_spacing=0.03)
            fig.add_trace(go.Candlestick(x=df.index, open=df.open, high=df.high, low=df.low, close=df.close,
                                         name=ticker), row=1, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df.sma_fast, name="SMA50", line=dict(width=1)), row=1, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df.sma_slow, name="SMA200", line=dict(width=1)), row=1, col=1)
            fig.add_trace(go.Bar(x=df.index, y=df.volume, name="Wolumen"), row=2, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=score.reindex(df.index), name="Wynik", fill="tozeroy"), row=3, col=1)
            fig.update_layout(height=750, xaxis_rangeslider_visible=False, margin=dict(t=20, b=20))
            st.plotly_chart(fig, width="stretch")

with tab_bt:
    st.write("Sygnały cenowe na historii (bez newsów i insiderów). Koszty z config/settings.yaml.")
    if st.button("Uruchom backtest"):
        with st.spinner("Liczę…"):
            trades = run_backtest(cfg, tickers)
        if trades.empty:
            st.info("Brak transakcji.")
        else:
            table(summarize(trades, "2024-07-01"))
            st.caption("'losowe' = wejście co drugą sesję z tym samym SL/TP i kosztami – punkt odniesienia.")
            signal_trades = trades[trades.strategy == "sygnały"].drop(columns="strategy")
            table(signal_trades.sort_values("entry_date", ascending=False), hide_index=True)
