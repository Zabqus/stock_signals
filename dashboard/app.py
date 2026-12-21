"""Dashboard: python -m stock_signals dashboard  (albo: streamlit run dashboard/app.py)"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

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

tab_scan, tab_ins, tab_chart, tab_bt = st.tabs(["Skaner", "Insiderzy", "Wykres", "Backtest"])

results = cached_scan(tuple(tickers), with_events) if tickers else []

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
        st.dataframe(pd.DataFrame([{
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
        } for a in picks]), width="stretch", hide_index=True, column_config={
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
        st.dataframe(pd.DataFrame([{
            "ticker": a.ticker,
            "wynik": a.score,
            "do progu": max(min_score - abs(a.score), 0),
            "kierunek": "↑" if a.score > 0 else ("↓" if a.score < 0 else "·"),
            "zamknięcie": a.close,
            "RSI": a.rsi,
            "wolumen x": a.vol_ratio,
            "sygnały": reasons(a),
        } for a in rest]), width="stretch", hide_index=True, column_config={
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
    st.dataframe(pd.DataFrame([{
        "ticker": a.ticker, "spółka": a.news[0] if a.news else "", "aktywne": a.is_signal,
        "zamknięcie": round(a.close, 2), "SL": a.stop and round(a.stop, 2), "szt.": a.qty,
        "zostało sesji": a.horizon_days, "zakup": a.bull[0] if a.bull else "", "od raportu": a.bull[1] if len(a.bull) > 1 else "",
    } for a in ideas]), width="stretch", hide_index=True)
    for a in ideas:
        if a.news:
            with st.expander(f"{a.ticker} – kto kupował"):
                st.write(a.news[1])
                for r in a.bull[2:] + a.bear:
                    st.markdown(f"- {r}")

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
            st.dataframe(summarize(trades, "2024-07-01"), width="stretch")
            st.caption("'losowe' = wejście co drugą sesję z tym samym SL/TP i kosztami – punkt odniesienia.")
            signal_trades = trades[trades.strategy == "sygnały"].drop(columns="strategy")
            st.dataframe(signal_trades.sort_values("entry_date", ascending=False),
                         width="stretch", hide_index=True)
