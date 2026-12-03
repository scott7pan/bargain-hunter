"""Futures: positioning extremes (CFTC Commitments of Traders) and carry
extremes (front-to-second roll yield). Commercial hedgers at a multi-year net
long extreme is the classic contrarian bullish setup, and vice versa."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from ..data import markets
from ..util import log, pct
from .base import Candidate, Context, clip01, screen

Q = ["Supply/demand drivers behind the positioning extreme (weather, inventories, policy, USD).",
     "Term structure: carry earned or paid over the holding period; which contract month to use.",
     "Size with defined risk: futures vs options on futures vs an ETF proxy; margin and stop level."]


@screen("futures")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("futures")
    roots = p.get("roots", [])
    weeks = int(p.get("cot_lookback_weeks", 156))
    cot = markets.cot(ctx.http, [r["cftc"] for r in roots], ctx.asof - dt.timedelta(weeks=weeks + 2))
    if cot.empty:
        log.warning("futures: no COT data")
    ext = float(p.get("cot_extreme_pct", 0.05))
    out = []
    for spec in roots:
        sub = cot[cot["cftc_contract_market_code"] == spec["cftc"]].sort_values("date") if not cot.empty else pd.DataFrame()
        pctile = None
        if len(sub) >= 52:
            x = sub["comm_net_pct_oi"].to_numpy()
            pctile = float((x[:-1] < x[-1]).mean())
        try:
            ts = markets.term_structure(spec["root"], spec["suffix"], ctx.asof)
        except Exception as e:
            log.warning("term structure %s: %s", spec["root"], e)
            ts = pd.DataFrame()
        carry = markets.roll_yield(ts) if not ts.empty else None
        flags = []
        if pctile is not None and pctile <= ext:
            flags.append(("commercials_max_short", 1 - pctile / max(ext, 1e-9) * 0.5, "bearish"))
        if pctile is not None and pctile >= 1 - ext:
            flags.append(("commercials_max_long", 1 - (1 - pctile) / max(ext, 1e-9) * 0.5, "bullish"))
        if carry is not None and abs(carry) >= 0.25:
            flags.append(("carry_extreme", min(abs(carry), 1.0), "long" if carry > 0 else "short"))
        if not flags:
            continue
        name, strength, bias = max(flags, key=lambda f: f[1])
        head = []
        if pctile is not None:
            head.append(f"commercial net {pct(sub['comm_net_pct_oi'].iloc[-1], 1)} of OI "
                        f"({pctile:.0%} percentile of {weeks}w)")
        if carry is not None:
            head.append(f"roll yield {pct(carry, 0)}/yr ({'backwardation' if carry > 0 else 'contango'})")
        out.append(Candidate(
            module="futures", key=spec["root"], tickers=[f"{spec['root']}=F"], name=spec["name"],
            subtype=name, score=clip01(0.4 + 0.5 * strength), headline=f"{bias}: " + "; ".join(head),
            metrics={"cot_percentile": pctile, "roll_yield": carry, "bias": bias,
                     "term": ts.to_dict("records") if not ts.empty else [],
                     "cot_last": sub.iloc[-1][["date", "comm_net", "spec_net", "open_interest_all"]].to_dict()
                     if len(sub) else None},
            questions=Q, instruments=["future"]))
    return out
