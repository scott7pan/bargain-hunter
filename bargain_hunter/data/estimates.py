"""Forward consensus estimates and revision trends (Yahoo via yfinance; free but
unofficial). Cached per ticker in the store, so each name is refreshed every few
days rather than nightly."""
from __future__ import annotations

import math
import time
from typing import Any

from ..util import fnum, log
from .store import Store


def _row(df, idx: str, col: str) -> float | None:
    try:
        return fnum(df.loc[idx, col])
    except (KeyError, AttributeError, TypeError):
        return None


def yf_estimates(ticker: str) -> dict[str, Any] | None:
    """EPS/revenue consensus for the current (FY1) and next (FY2) fiscal year, last
    fiscal year actual EPS (FY0), and how FY1/FY2 EPS estimates moved over 90 days."""
    try:
        import yfinance as yf
        tk = yf.Ticker(ticker)
        ee = tk.earnings_estimate
        et = tk.eps_trend
        re_ = tk.revenue_estimate
    except Exception as e:  # network / parsing errors from Yahoo
        log.debug("estimates %s: %s", ticker, e)
        return None
    if ee is None or getattr(ee, "empty", True):
        return None
    out = {
        "eps_fy0": _row(ee, "0y", "yearAgoEps"),
        "eps_fy1": _row(ee, "0y", "avg"),
        "eps_fy2": _row(ee, "+1y", "avg"),
        "analysts": _row(ee, "+1y", "numberOfAnalysts") or _row(ee, "0y", "numberOfAnalysts"),
        "rev_fy0": _row(re_, "0y", "yearAgoRevenue") if re_ is not None else None,
        "rev_fy1": _row(re_, "0y", "avg") if re_ is not None else None,
        "rev_fy2": _row(re_, "+1y", "avg") if re_ is not None else None,
    }
    if et is not None and not getattr(et, "empty", True):
        for per, key in (("0y", "fy1"), ("+1y", "fy2")):
            cur, old = _row(et, per, "current"), _row(et, per, "90daysAgo")
            out[f"eps_{key}_90d_ago"] = old
            out[f"rev90_{key}"] = (cur / old - 1) if cur and old and old > 0 else None
    return out


def get_estimates(store: Store, tickers: list[str], ttl_days: float = 3, budget: int = 250,
                  fetch=None) -> dict[str, dict]:
    """Cached estimates for tickers; fetch at most `budget` stale ones per call."""
    fetch = fetch or yf_estimates
    out, fetched = {}, 0
    for t in tickers:
        cached = store.kv_get(f"est:{t}", max_age_days=ttl_days)
        if cached is None and fetched < budget:
            cached = fetch(t) or {}
            store.kv_set(f"est:{t}", cached)
            fetched += 1
            time.sleep(0.3)
        if cached:
            out[t] = cached
    log.info("estimates: %d tickers (%d refreshed)", len(out), fetched)
    return out


def forward_metrics(price: float, est: dict) -> dict:
    """Forward P/E on FY1/FY2, two-year EPS CAGR, PEG on FY2, revision momentum."""
    e0, e1, e2 = est.get("eps_fy0"), est.get("eps_fy1"), est.get("eps_fy2")
    m: dict[str, float | None] = {"fwd_pe1": None, "fwd_pe2": None, "eps_cagr": None, "peg2": None}
    if e1 and e1 > 0:
        m["fwd_pe1"] = price / e1
    if e2 and e2 > 0:
        m["fwd_pe2"] = price / e2
    # Growth from a tiny base is an artifact (EPS 0.05 -> 0.50 is "900%"): the base must be at least
    # 1% of the price, else FY1 -> FY2 growth is used, and PEG uses growth capped at 50%.
    if e2 and e2 > 0:
        if e0 and e0 > 0 and e0 >= 0.01 * price:
            m["eps_cagr"] = math.sqrt(e2 / e0) - 1
        elif e1 and e1 > 0 and e1 >= 0.01 * price:
            m["eps_cagr"] = e2 / e1 - 1
    if m["fwd_pe2"] and m["eps_cagr"] and m["eps_cagr"] > 0:
        m["peg2"] = m["fwd_pe2"] / (min(m["eps_cagr"], 0.5) * 100)
    r1, r2 = est.get("rev90_fy1"), est.get("rev90_fy2")
    m["eps_revision_90d"] = r2 if r2 is not None else r1
    if est.get("rev_fy2") and est.get("rev_fy0") and est["rev_fy0"] > 0:
        m["rev_cagr"] = math.sqrt(est["rev_fy2"] / est["rev_fy0"]) - 1
    return m
