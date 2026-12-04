"""Volatility mispricing: implied vol far from a realised-vol forecast, plus
term-structure inversions and skew extremes. Scans a rotating slice of the
optionable universe each night to stay within free-data and runtime limits."""
from __future__ import annotations

import datetime as dt

import hashlib

import numpy as np
import pandas as pd

from ..util import log, pct
from ..valuation import volmodel
from .base import Candidate, Context, clip01, screen

RICH_Q = [
    "Is there a known event inside the 30-day window (earnings, FDA, vote, deal close) that justifies the premium?",
    "Would you be happy to own the stock at the put strike (cash-secured put) or sell it at the call strike?",
    "Check borrow/hard-to-borrow status and any corporate action that distorts option prices.",
]
CHEAP_Q = [
    "What could produce a move larger than options imply in the next 1-3 months?",
    "Is realised vol temporarily elevated by a one-off (index rebalance, squeeze) that will fade?",
]


def _slice_member(ticker: str, day_index: int, n: int) -> bool:
    h = int(hashlib.md5(ticker.encode()).hexdigest(), 16)
    return h % n == day_index % n


@screen("vol")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("vol")
    n = int(p.get("slice_days", 5))
    u = ctx.universe
    u = u[u["in_universe"] & (u["dollar_vol_20d"] >= 5e6)]
    day_index = ctx.asof.toordinal()
    names = [t for t in u["ticker"] if _slice_member(t, day_index, n)]
    # Event exclusion: an earnings release inside the IV30 window (expected ~91 days after the last
    # one) or inside the RV20 window makes "rich" or "cheap" an event, not a mispricing.
    from .earnings_move import _earnings_dates
    cik_of = dict(zip(u["ticker"], u["cik"]))
    clean = []
    for t in names:
        ds = _earnings_dates(ctx, int(cik_of[t])) if pd.notna(cik_of.get(t)) else []
        last = max((d for d in ds if d <= ctx.asof), default=None)
        if last is not None and ((ctx.asof - last).days <= 30
                                 or -7 <= (last + dt.timedelta(days=91) - ctx.asof).days <= 35):
            continue
        clean.append(t)
    log.info("vol: scanning %d optionable names (slice %d/%d; %d skipped near earnings)",
             len(clean), day_index % n + 1, n, len(names) - len(clean))
    names = clean
    rows, iv_rows = [], []
    for t in names:
        s = ctx.chain_summary(t)
        if not s or not s.get("iv30") or s["total_volume"] < float(p.get("min_option_volume", 200)):
            continue
        h = ctx.history(t, 3)
        if len(h) < 120:
            continue
        fc = volmodel.har_forecast(h["close"], 21)
        rv20 = volmodel.yang_zhang(h, 20)
        if not fc:
            continue
        iv_rows.append((t, ctx.asof.isoformat(), s["iv30"], s.get("iv90"), s.get("skew25_30d"), rv20, s["spot"]))
        rows.append({"ticker": t, "iv30": s["iv30"], "iv90": s.get("iv90"), "skew": s.get("skew25_30d"),
                     "fc": fc, "rv20": rv20, "ratio": s["iv30"] / fc, "vol": s["total_volume"],
                     "spread": s.get("median_spread_pct_atm")})
    ctx.store.upsert_iv(iv_rows)
    if not rows:
        return []
    df = pd.DataFrame(rows)
    df["term"] = df["iv30"] / df["iv90"]
    sk_lo, sk_hi = df["skew"].quantile([0.03, 0.97]) if df["skew"].notna().sum() > 30 else (np.nan, np.nan)
    rich, cheap = float(p.get("rich_ratio", 1.45)), float(p.get("cheap_ratio", 0.75))
    out = []
    for _, r in df.iterrows():
        hist = ctx.store.iv_history(r["ticker"])
        ivpct = float((hist["iv30"] < r["iv30"]).mean()) if len(hist) >= 40 else None
        flags = []
        if r["ratio"] >= rich:
            flags.append(("rich_premium", (r["ratio"] - rich) / rich))
        if r["ratio"] <= cheap:
            flags.append(("cheap_optionality", (cheap - r["ratio"]) / cheap))
        if r["term"] and r["term"] >= 1.25:
            flags.append(("term_inversion", (r["term"] - 1.25)))
        if not np.isnan(sk_hi) and r["skew"] is not None and (r["skew"] >= sk_hi or r["skew"] <= sk_lo):
            flags.append(("skew_extreme", 0.3))
        if not flags:
            continue
        sub, strength = max(flags, key=lambda x: x[1])
        liquidity = clip01(np.log10(max(r["vol"], 1)) / 5)
        spread_pen = 1 - clip01((r["spread"] or 0.2) / 0.5)
        score = clip01(0.55 * clip01(strength * 2) + 0.25 * liquidity + 0.20 * spread_pen)
        name = ctx.universe.loc[ctx.universe["ticker"] == r["ticker"], "name"]
        headline = (f"IV30 {pct(r['iv30'])} vs forecast RV {pct(r['fc'])} (x{r['ratio']:.2f}); "
                    f"IV30/IV90 {r['term']:.2f}" + (f"; IV percentile {ivpct:.0%}" if ivpct is not None else ""))
        out.append(Candidate(
            module="vol", key=r["ticker"], tickers=[r["ticker"]], name=str(name.iloc[0]) if len(name) else "",
            subtype=sub, headline=headline, score=score, cik=ctx.cik_for(r["ticker"]),
            metrics={**{k: (None if pd.isna(v) else float(v)) for k, v in r.items() if k != "ticker"},
                     "iv_percentile": ivpct, "flags": [f[0] for f in flags]},
            questions=RICH_Q if sub in ("rich_premium", "term_inversion") else CHEAP_Q,
            instruments=(["cash_secured_put", "covered_call", "iron_fly", "put_vertical"]
                         if sub in ("rich_premium", "term_inversion")
                         else ["long_straddle", "long_call", "leaps"])))
    return sorted(out, key=lambda c: c.score, reverse=True)[: int(p.get("top_n", 10))]
