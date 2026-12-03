"""Share-class spreads and holding-company stubs.

Dual-class pairs normally trade at a stable ratio; a ratio far from its own
1-year history is a relative-value bargain (buy the cheap class, or swap).
Holdco stubs come from research/holdco.yaml, which the research agent
maintains (parent, listed stakes, net cash) - values are never hard-coded here.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from ..util import ROOT, money, pct
from .base import Candidate, Context, clip01, screen

# (class A, class B, economic ratio A/B). Self-calibrating via z-score, so the
# ratio only matters for display; BRK is the one non-1:1 pair.
PAIRS = [
    ("GOOGL", "GOOG", 1.0), ("FOXA", "FOX", 1.0), ("NWSA", "NWS", 1.0), ("BRK-A", "BRK-B", 1500.0),
    ("LBRDA", "LBRDK", 1.0), ("BF-A", "BF-B", 1.0), ("LEN", "LEN-B", 1.0), ("HEI", "HEI-A", 1.0),
    ("MOG-A", "MOG-B", 1.0), ("GEF", "GEF-B", 1.0), ("ZG", "Z", 1.0), ("UAA", "UA", 1.0),
    ("FWONA", "FWONK", 1.0), ("LILA", "LILAK", 1.0), ("CWEN-A", "CWEN", 1.0), ("RUSHA", "RUSHB", 1.0),
    ("BIO", "BIO-B", 1.0), ("MKC", "MKC-V", 1.0), ("CRD-A", "CRD-B", 1.0), ("GTN", "GTN-A", 1.0),
    ("KELYA", "KELYB", 1.0), ("BATRA", "BATRK", 1.0), ("LLYVA", "LLYVK", 1.0),
]
Q = ["Differences in votes, dividends, conversion rights and index membership between the classes.",
     "Is there a corporate action (collapse of classes, buyback of one class) that would close the gap?",
     "Can the cheap class simply replace the rich one in an existing position?"]


@screen("dual_class")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("dual_class")
    start = (ctx.asof - pd.Timedelta(days=400)).isoformat()
    out: list[Candidate] = []
    for a, b, ratio in PAIRS:
        px = ctx.store.closes([a, b], start=start)
        if px.empty or a not in px or b not in px:
            continue
        s = np.log(px[a] / px[b]).dropna()
        if len(s) < 120:
            continue
        hist = s.iloc[:-1].tail(252)
        z = (s.iloc[-1] - hist.mean()) / (hist.std() or np.nan)
        gap = float(np.exp(s.iloc[-1] - hist.median()) - 1)
        if np.isnan(z) or abs(z) < float(p.get("min_abs_z", 2.5)) or abs(gap) < 0.015:
            continue
        cheap, rich = (a, b) if z < 0 else (b, a)
        out.append(Candidate(
            module="dual_class", key=f"{a}-{b}", tickers=[a, b], name=f"{a}/{b}",
            subtype="share_class_spread", score=clip01(abs(z) / 5 + abs(gap) * 5),
            headline=f"{cheap} cheap vs {rich}: ratio {pct(gap, 1)} from 1y median (z={z:.1f})",
            metrics={"z": float(z), "gap_vs_median": gap, "ratio_now": float(np.exp(s.iloc[-1])),
                     "ratio_median_1y": float(np.exp(hist.median())), "economic_ratio": ratio,
                     "cheap": cheap, "rich": rich},
            hard_fv=False, questions=Q, instruments=["stock", "pair"]))

    reg = Path(ROOT / "research" / "holdco.yaml")
    if reg.exists():
        entries = yaml.safe_load(reg.read_text()) or []
        for e in entries:
            parent = e.get("parent")
            ppx = ctx.close(parent) if parent else None
            shares = e.get("parent_shares")
            if not ppx or not shares:
                continue
            stakes = sum((ctx.close(s["ticker"]) or 0) * s["shares"] for s in e.get("stakes", []))
            other = float(e.get("other_net_assets", 0))
            nav = stakes + other
            mcap = ppx * shares
            disc = mcap / nav - 1 if nav > 0 else None
            if disc is not None and disc <= -float(e.get("alert_discount", 0.3)):
                out.append(Candidate(
                    module="dual_class", key=f"holdco-{parent}", tickers=[parent] + [s["ticker"] for s in e["stakes"]],
                    name=e.get("name", parent), subtype="holdco_stub", score=clip01(-disc * 1.5), hard_fv=True,
                    quick_fv=nav / shares,
                    headline=f"market cap {money(mcap)} vs look-through NAV {money(nav)} ({pct(disc, 1)})",
                    metrics={"discount": disc, "nav_per_share": nav / shares, "stakes_value": stakes,
                             "registry_updated": e.get("updated")},
                    questions=["Is the registry (stakes, share count, net debt) still current?",
                               "Why does the discount exist (taxes on unwind, governance, leakage) and what closes it?"],
                    instruments=["stock", "pair"]))
    return out
