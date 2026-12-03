"""Cross-market probability gaps: Kalshi S&P 500 / Nasdaq-100 range contracts
vs the probability implied by index options expiring the same day.

Either side can be the bargain: a Kalshi YES that is too cheap, or an option
digital (call spread) that is too cheap relative to Kalshi's crowd. Access to
Kalshi from outside the US may be restricted; the option side is tradeable
regardless."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from ..data import markets
from ..data import options as opt
from ..util import log, pct
from .base import Candidate, Context, clip01, screen


def _event_date(close_time: str) -> dt.date | None:
    try:
        return dt.datetime.fromisoformat(close_time.replace("Z", "+00:00")).astimezone(
            dt.timezone(dt.timedelta(hours=-5))).date()
    except (AttributeError, ValueError):
        return None


@screen("kalshi")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("kalshi")
    roots = p.get("option_root", {})
    out: list[Candidate] = []
    for series in p.get("series", []):
        mk = markets.kalshi_markets(ctx.http, series)
        if mk.empty:
            continue
        mk["date"] = mk["close_time"].map(_event_date)
        mk = mk[(mk["date"].notna()) & (mk["date"] > ctx.asof) & (mk["date"] <= ctx.asof + dt.timedelta(days=8))]
        if mk.empty:
            continue
        root = roots.get(series)
        ch = ctx.chain(root) if root else None
        if ch is None:
            log.info("kalshi: no option chain for %s", root)
            continue
        iv_df = opt.add_iv(ch, ctx.r)
        pm = iv_df[iv_df["root"].isin(["SPXW", "NDXP"])] if "root" in iv_df else iv_df
        if not pm.empty:  # Kalshi settles on the 4pm close: use PM-settled weeklies
            iv_df = pm
        for date, g in mk.groupby("date"):
            if date not in set(iv_df["expiry"]):
                continue
            T = max((date - ctx.asof).days, 1) / 365
            for _, m in g.iterrows():
                if m["yes_bid"] is None or m["yes_ask"] is None or m["yes_ask"] <= 0:
                    continue
                spread = m["yes_ask"] - m["yes_bid"]
                if spread > float(p.get("max_kalshi_spread", 0.06)):
                    continue
                st = m["strike_type"]
                pa = lambda k: opt.prob_above(iv_df, date, ch.spot, k, T, ctx.r)  # noqa: E731
                if st == "greater" and m["floor"]:
                    po = pa(m["floor"])
                elif st == "less" and m["cap"]:
                    q = pa(m["cap"])
                    po = None if q is None else 1 - q
                elif st == "between" and m["floor"] and m["cap"]:
                    a, b = pa(m["floor"]), pa(m["cap"])
                    po = None if a is None or b is None else a - b
                else:
                    continue
                if po is None:
                    continue
                mid = (m["yes_bid"] + m["yes_ask"]) / 2
                gap = mid - po
                if abs(gap) < float(p.get("min_gap", 0.08)):
                    continue
                edge_buy_yes = po - m["yes_ask"]     # buy YES on Kalshi if options say it's likelier
                edge_buy_no = m["yes_bid"] - po      # buy NO (sell YES) if Kalshi overprices it
                side = "buy YES on Kalshi" if edge_buy_yes > edge_buy_no else \
                    "buy NO on Kalshi / buy the option digital"
                out.append(Candidate(
                    module="kalshi", key=m["ticker"], tickers=[root], name=m["title"] or m["ticker"],
                    subtype="prob_gap", score=clip01(abs(gap) * 3 + 0.2), hard_fv=True,
                    headline=f"Kalshi {pct(mid)} vs options {pct(po)} ({'+' if gap > 0 else ''}{gap * 100:.0f}pt): {side}",
                    metrics={"kalshi_bid": m["yes_bid"], "kalshi_ask": m["yes_ask"], "options_prob": po,
                             "gap": gap, "strike_type": st, "floor": m["floor"], "cap": m["cap"],
                             "expiry": date.isoformat(), "index_spot": ch.spot},
                    questions=["Do settlement definitions match (index level time, rounding)?",
                               "Fees on Kalshi and bid/ask on the option call spread; can you access Kalshi from NL?"],
                    instruments=["kalshi_contract", "call_vertical"]))
    out.sort(key=lambda c: c.score, reverse=True)
    return out[:6]
