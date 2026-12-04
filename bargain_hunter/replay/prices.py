"""Daily history for one ticker over any window, with both the price that actually traded (for
market cap) and a total-return series (for outcomes). Falls back to Massive and Tiingo, which
keep delisted tickers, when Yahoo has dropped a name."""
from __future__ import annotations

import datetime as dt
import os

import pandas as pd

from ..data.http import Http, HttpError
from ..util import log

COLS = ["open", "high", "low", "close", "adj_close", "volume"]


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], name="date"))


def yahoo(ticker: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    import yfinance as yf
    try:
        t = yf.Ticker(ticker)
        # always fetch to today: Yahoo's prices are adjusted for every later split, so the split
        # history after the window is needed to recover the prices that actually traded
        df = t.history(start=start.isoformat(), end=(dt.date.today() + dt.timedelta(days=1)).isoformat(),
                       interval="1d", auto_adjust=False, actions=True)
    except Exception as e:  # yfinance raises many exception types
        log.warning("yahoo %s: %s", ticker, e)
        return _empty()
    if df is None or df.empty:
        return _empty()
    df.index = pd.DatetimeIndex(df.index.tz_localize(None).normalize(), name="date")
    # Yahoo's Close is split-adjusted; undo later splits to get the price that traded that day.
    splits = df.get("Stock Splits", pd.Series(0.0, index=df.index)).fillna(0.0)
    ratio = splits.where(splits > 0, 1.0)
    later = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)   # product of splits after each day
    out = pd.DataFrame({
        "open": df["Open"] * later, "high": df["High"] * later, "low": df["Low"] * later,
        "close": df["Close"] * later, "adj_close": df.get("Adj Close", df["Close"]),
        "volume": df["Volume"] / later})
    out = out.dropna(subset=["close"])
    return out[out.index <= pd.Timestamp(end)]


def massive(http: Http, key: str, ticker: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    url = (f"https://api.massive.com/v2/aggs/ticker/{ticker}/range/1/day/"
           f"{start.isoformat()}/{end.isoformat()}")
    try:
        j = http.get_json(url, {"adjusted": "false", "limit": 50000, "apiKey": key}, ttl=7 * 86400)
    except HttpError as e:
        log.info("massive %s: %s", ticker, e)
        return _empty()
    rows = (j or {}).get("results") or []
    if not rows:
        return _empty()
    df = pd.DataFrame(rows)
    df.index = pd.DatetimeIndex(pd.to_datetime(df["t"], unit="ms").dt.normalize(), name="date")
    out = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    out["adj_close"] = out["close"]          # unadjusted: dividends missing from returns
    return out[COLS]


def tiingo(http: Http, key: str, ticker: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    url = f"https://api.tiingo.com/tiingo/daily/{ticker.lower()}/prices"
    try:
        rows = http.get_json(url, {"startDate": start.isoformat(), "endDate": end.isoformat(),
                                   "token": key}, ttl=7 * 86400)
    except HttpError as e:
        log.info("tiingo %s: %s", ticker, e)
        return _empty()
    if not rows:
        return _empty()
    df = pd.DataFrame(rows)
    df.index = pd.DatetimeIndex(pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize(), name="date")
    out = df.rename(columns={"adjClose": "adj_close"})
    return out[COLS]


def history(http: Http, ticker: str, start: dt.date, end: dt.date) -> tuple[pd.DataFrame, str]:
    """Best available history and the name of the source used. A bankrupt company's shares often
    keep trading over the counter with a Q suffix (FNHC -> FNHCQ); that series is appended to the
    listed one when it exists."""
    df = yahoo(ticker, start, end)
    if len(df) > 20 and df.index[-1].date() >= end - dt.timedelta(days=10):
        return df, "yahoo"
    massive_start = max(start, dt.date.today() - dt.timedelta(days=2 * 365 - 5))   # free plan: 2 years

    def best_for(t: str) -> tuple[pd.DataFrame, str]:
        got = [(yahoo(t, start, end) if t != ticker else df, "yahoo")]
        if os.environ.get("MASSIVE_API_KEY") and end > massive_start:
            got.append((massive(http, os.environ["MASSIVE_API_KEY"], t, massive_start, end), "massive"))
        if os.environ.get("TIINGO_API_KEY"):
            got.append((tiingo(http, os.environ["TIINGO_API_KEY"], t, start, end), "tiingo"))
        return max(got, key=lambda x: len(x[0]))

    listed, src = best_for(ticker)
    otc, src_q = best_for(ticker + "Q")
    if len(otc) > 20:
        tail = otc[otc.index > listed.index[-1]] if len(listed) else otc
        if len(tail):
            return pd.concat([listed, tail]) if len(listed) else otc, \
                (f"{src} ({ticker}) then {src_q} ({ticker}Q)" if len(listed) else f"{src_q} ({ticker}Q)")
    return listed, (f"{src} ({ticker})" if len(listed) else "none")
