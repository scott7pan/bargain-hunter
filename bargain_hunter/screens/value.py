"""Undervalued stocks: cheap cash generators, net-cash / net-net names, and
turnaround inflections in beaten-down companies.

The research rubric (research/RUBRIC.md) then separates genuine bargains from
value traps; this screen only needs to be cheap, broad and roughly right.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..util import money, pct
from .base import Candidate, Context, rank01, screen

QUESTIONS = [
    "Is the cheapness explained by a one-off (write-down, litigation, lost customer) or by structural decline?",
    "Normalised owner earnings / FCF: what does a mid-cycle year look like, and how much is maintenance capex?",
    "Balance sheet: maturities in the next 24 months, covenants, off-balance-sheet obligations, dilution risk.",
    "Catalyst within 6-18 months that makes the market re-rate it (buyback, asset sale, margin inflection, activist, spin)?",
    "Insider behaviour: open-market buys or sells by CEO/CFO in the past year?",
    "Build bear/base/bull values with probabilities; what is the downside if the thesis is wrong?",
]


@screen("value")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("value")
    u = ctx.universe
    u = u[u["in_universe"] & ~u["data_suspect"].fillna(False) & (u["fund_age_days"] < 470)].copy()
    if u.empty:
        return []
    min_fcfy, max_eve = float(p.get("min_fcf_yield", 0.06)), float(p.get("max_ev_ebit", 10))
    min_dd, min_ic = float(p.get("min_drawdown_5y", 0.3)), float(p.get("min_interest_cover", 2))

    cheap_cash = (u["fcf_yield"] >= min_fcfy) & (u["fcf_prev"] > 0) & (u["ev_ebit"] <= max_eve) & \
        (u["ev_ebit"] > 0) & (u["interest_cover"].fillna(0) >= min_ic)
    burn = (-u["fcf"]).clip(lower=0)
    # net cash only counts with positive NCAV: otherwise debt is probably hiding in untagged
    # converts or notes (TDOC), or the balance sheet is unclassified (insurers' "cash" is float)
    net_net = ((u["ncav_ratio"] >= 1.0) | ((u["net_cash"] >= 0.6 * u["market_cap"]) & (u["ncav"] > 0))) & \
        (burn < 0.15 * u["net_cash"].clip(lower=1))
    inflection = (u["drawdown_5y"] >= 0.4) & (u["op_income"] > 0) & \
        ((u["op_income_prev"] < 0) | (u["op_margin"] - u["op_margin_prev"] >= 0.05)) & \
        (u["rev_growth"].fillna(-1) >= -0.05)
    u["arch"] = np.select([cheap_cash, net_net, inflection],
                          ["cheap_cash_generator", "net_cash_or_net_net", "turnaround_inflection"], "")
    u = u[u["arch"] != ""].copy()
    if u.empty:
        return []

    u["s"] = (0.30 * rank01(u["fcf_yield"]).fillna(0.3)
              + 0.20 * rank01(u["ev_ebit"], ascending=False).fillna(0.3)
              + 0.20 * rank01(u["drawdown_5y"]).fillna(0.3)
              + 0.15 * rank01(u["ncav_ratio"].clip(upper=3)).fillna(0.3)
              + 0.15 * rank01(u["op_margin"] - u["op_margin_prev"]).fillna(0.3))
    # drawdown requirement acts as a 'neglect' filter for the cheap-cash archetype
    u.loc[(u["arch"] == "cheap_cash_generator") & (u["drawdown_5y"] < min_dd), "s"] *= 0.7
    insiders = ctx.shared.get("insider_scores", {})
    u["insider"] = u["ticker"].map(insiders).fillna(0)
    u["s"] = (u["s"] + 0.15 * (u["insider"] >= 60)).clip(upper=1)
    u = u.sort_values("s", ascending=False).head(int(p.get("top_n", 30)))

    out = []
    for _, r in u.iterrows():
        bits = {
            "cheap_cash_generator": f"FCF yield {pct(r['fcf_yield'])}, EV/EBIT {r['ev_ebit']:.1f}",
            "net_cash_or_net_net": f"net cash {money(r['net_cash'])} vs mkt cap {money(r['market_cap'])}, "
                                   f"NCAV/mcap {r['ncav_ratio']:.2f}",
            "turnaround_inflection": f"op margin {pct(r['op_margin_prev'])} -> {pct(r['op_margin'])}, "
                                     f"{pct(r['drawdown_5y'])} below 5y high",
        }[r["arch"]]
        if r["insider"] >= 60:
            bits += f", insider-buy score {r['insider']:.0f}"
        metrics = {k: (None if pd.isna(r.get(k)) else float(r.get(k))) for k in (
            "close", "market_cap", "ev", "net_cash", "fcf", "fcf_prev", "fcf_yield", "ev_ebit", "earnings_yield",
            "rev_growth", "op_margin", "op_margin_prev", "interest_cover", "ncav_ratio", "p_tbv",
            "drawdown_5y", "dollar_vol_20d", "insider")}
        out.append(Candidate(
            module="value", key=r["ticker"], tickers=[r["ticker"]], name=str(r["name"]), cik=int(r["cik"]),
            subtype=r["arch"], headline=f"{r['arch'].replace('_', ' ')}: {bits}", score=float(r["s"]),
            metrics=metrics, questions=QUESTIONS,
            instruments=["stock", "leaps", "cash_secured_put", "call_vertical"]))
    return out
