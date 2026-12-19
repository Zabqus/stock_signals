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

with tab_scan:
    picks = [a for a in results if a.is_signal]
    c1, c2, c3 = st.columns(3)
    c1.metric("Przeskanowane", len(results))
    c2.metric("LONG", sum(a.side == "LONG" for a in picks))
    c3.metric("SHORT", sum(a.side == "SHORT" for a in picks))

    st.dataframe(pd.DataFrame([{
        "ticker": a.ticker, "strona": a.side, "wynik": round(a.score, 2), "zamknięcie": round(a.close, 2),
        "wejście": a.entry and round(a.entry, 2), "SL": a.stop and round(a.stop, 2),
        "TP": a.take_profit and round(a.take_profit, 2), "szt.": a.qty, "RSI": round(a.rsi or 0),
        "wolumen x": round(a.vol_ratio or 0, 1), "data": a.date.date(),
    } for a in results]), use_container_width=True, hide_index=True)

    for a in picks:
        with st.expander(f"{'🟢' if a.side == 'LONG' else '🔴'} {a.side} {a.ticker}  ({a.score:+.1f})"):
            for r in a.bull:
                st.markdown(f"➕ {r}")
            for r in a.bear:
                st.markdown(f"➖ {r}")
            if a.news:
                st.markdown("**Newsy:**")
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
    } for a in ideas]), use_container_width=True, hide_index=True)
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
            st.plotly_chart(fig, use_container_width=True)

with tab_bt:
    st.write("Sygnały cenowe na historii (bez newsów i insiderów). Koszty z config/settings.yaml.")
    if st.button("Uruchom backtest"):
        with st.spinner("Liczę…"):
            trades = run_backtest(cfg, tickers)
        if trades.empty:
            st.info("Brak transakcji.")
        else:
            st.dataframe(summarize(trades, "2024-07-01"), use_container_width=True)
            st.caption("'losowe' = wejście co drugą sesję z tym samym SL/TP i kosztami – punkt odniesienia.")
            signal_trades = trades[trades.strategy == "sygnały"].drop(columns="strategy")
            st.dataframe(signal_trades.sort_values("entry_date", ascending=False),
                         use_container_width=True, hide_index=True)
