"""Realised-volatility estimators and a simple HAR forecast from daily bars."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def close_to_close(close: pd.Series, window: int = 20) -> float | None:
    r = np.log(close).diff().dropna().tail(window)
    if len(r) < max(5, window // 2):
        return None
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))


def yang_zhang(df: pd.DataFrame, window: int = 20) -> float | None:
    """Yang-Zhang estimator using open/high/low/close (more efficient than close-to-close)."""
    d = df[["open", "high", "low", "close"]].dropna().tail(window + 1)
    if len(d) < max(6, window // 2):
        return None
    o, h, l, c = (np.log(d[k]) for k in ("open", "high", "low", "close"))
    co = (o - c.shift(1)).dropna()
    oc = (c - o).iloc[1:]
    rs = ((h - c) * (h - o) + (l - c) * (l - o)).iloc[1:]
    n = len(oc)
    k = 0.34 / (1.34 + (n + 1) / (n - 1))
    var = co.var(ddof=1) + k * oc.var(ddof=1) + (1 - k) * rs.mean()
    return float(math.sqrt(max(var, 0) * TRADING_DAYS))


def har_forecast(close: pd.Series, horizon_days: int = 21) -> float | None:
    """HAR-style annualised vol forecast over the next horizon.

    With daily data only, squared returns are a noisy variance proxy, so the
    regression is fitted on rolling 1/5/22-day mean squared returns and blended
    50/50 with the 1-year average variance for stability.
    """
    r = np.log(close).diff().dropna()
    if len(r) < 160:
        rv = close_to_close(close, min(len(r), 60))
        return rv
    r2 = r ** 2
    d = pd.DataFrame({
        "d": r2,
        "w": r2.rolling(5).mean(),
        "m": r2.rolling(22).mean(),
    })
    fwd = r2[::-1].rolling(horizon_days).mean()[::-1].shift(-1)
    data = pd.concat([d, fwd.rename("y")], axis=1).dropna()
    data = data.tail(750)
    if len(data) < 120:
        return close_to_close(close, 60)
    X = np.column_stack([np.ones(len(data)), data["d"], data["w"], data["m"]])
    beta, *_ = np.linalg.lstsq(X, data["y"].to_numpy(), rcond=None)
    last = d.dropna().iloc[-1]
    pred = beta @ np.array([1.0, last["d"], last["w"], last["m"]])
    long_run = r2.tail(252).mean()
    var = 0.5 * max(pred, 0.2 * long_run) + 0.5 * long_run
    return float(math.sqrt(var * TRADING_DAYS))


def earnings_reactions(df: pd.DataFrame, dates: list) -> list[float]:
    """Absolute move across each earnings release.

    8-K 2.02 filings land either before the open (reaction on day d) or after
    the close (reaction on d+1). Timing is unknown, so we use the two-session
    window close[d-1] -> close[d+1], which contains the reaction either way plus
    one ordinary session. Compare it with an option-implied move that likewise
    includes the event plus a few ordinary sessions.
    """
    closes = df["close"].dropna()
    if closes.empty:
        return []
    idx = closes.index
    out = []
    for d in dates:
        ts = pd.Timestamp(d)
        pos = idx.searchsorted(ts)
        if pos <= 0 or pos >= len(idx):
            continue
        post = pos + 1 if idx[pos] == ts else pos
        if post >= len(idx):
            continue
        out.append(abs(math.log(closes.iloc[post] / closes.iloc[pos - 1])))
    return out
