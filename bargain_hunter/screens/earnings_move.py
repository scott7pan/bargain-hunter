"""Earnings-move mispricing: option-implied earnings move vs the stock's own
history of earnings reactions.

Earnings dates come from SEC 8-K Item 2.02 filings (free, exact for the past).
The next date is projected from the company's usual quarterly cadence and must
be confirmed in research (the pack says it is an estimate).
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

from ..data import options as opt
from ..util import log, pct
from ..valuation import volmodel
from .base import Candidate, Context, clip01, screen

QUESTIONS = [
    "Confirm the earnings date and time (before open / after close) on the company IR site.",
    "What is different this quarter (guidance change, new segment, macro shock) vs the historical reactions?",
    "Pick a defined-risk structure: long straddle/strangle if cheap, iron fly/condor if rich.",
]


def _project_next(dates: list[dt.date], asof: dt.date) -> dt.date | None:
    if len(dates) < 3:
        return None
    gaps = np.diff([d.toordinal() for d in dates[-5:]])
    gap = int(np.median(gaps))
    if not 70 <= gap <= 110:
        return None
    nxt = dates[-1] + dt.timedelta(days=gap)
    while nxt <= asof:
        nxt += dt.timedelta(days=gap)
    return nxt


def _earnings_dates(ctx: Context, cik: int) -> list[dt.date]:
    """8-K 2.02 dates, cached for 6 days in the store (submissions JSON is large)."""
    key = f"earnings_dates:{cik}"
    cached = ctx.store.kv_get(key, max_age_days=6)
    if cached is None:
        try:
            cached = [d.isoformat() for d in ctx.sec.earnings_dates(cik)]
        except Exception as e:
            log.debug("earnings dates %s: %s", cik, e)
            cached = []
        ctx.store.kv_set(key, cached)
    return [dt.date.fromisoformat(d) for d in cached]


@screen("earnings_move")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("earnings_move")
    ahead = int(p.get("days_ahead", 10))
    u = ctx.universe
    u = u[u["in_universe"] & (u["dollar_vol_20d"] >= 5e6)]
    out = []
    checked = 0
    for _, row in u.iterrows():
        dates = _earnings_dates(ctx, int(row["cik"]))
        nxt = _project_next(dates, ctx.asof)
        if not nxt or not (ctx.asof < nxt <= ctx.asof + dt.timedelta(days=ahead)):
            continue
        t = row["ticker"]
        hist = ctx.history(t, 3)
        moves = volmodel.earnings_reactions(hist, [d for d in dates if d < ctx.asof])[-8:]
        if len(moves) < int(p.get("min_history", 6)):
            continue
        ch = ctx.chain(t)
        if ch is None or ch.df.empty:
            continue
        checked += 1
        exps = sorted(e for e in ch.df["expiry"].unique() if e >= nxt + dt.timedelta(days=1))
        if not exps:
            continue
        e1 = exps[0]
        mv = opt.implied_move(ch, e1)
        summ = ctx.chain_summary(t) or {}
        base_iv = summ.get("iv90") or summ.get("iv30")
        if not mv or not base_iv:
            continue
        # strip ordinary diffusion over the non-event days from the straddle
        days = max((e1 - ctx.asof).days, 1)
        total_sd = mv / math.sqrt(2 / math.pi)
        event_var = total_sd ** 2 - base_iv ** 2 * max(days - 2, 0) / 365
        implied_event = math.sqrt(2 / math.pi) * math.sqrt(max(event_var, 1e-6))
        hist_mean = float(np.mean(moves))
        ratio = implied_event / hist_mean if hist_mean > 0 else None
        if ratio is None:
            continue
        cheap, rich = float(p.get("cheap_ratio", 0.7)), float(p.get("rich_ratio", 1.6))
        if cheap < ratio < rich:
            continue
        sub = "cheap_event_move" if ratio <= cheap else "rich_event_move"
        strength = (cheap - ratio) / cheap if sub.startswith("cheap") else (ratio - rich) / rich
        consistency = 1 - float(np.std(moves) / (np.mean(moves) + 1e-9)) / 2
        score = clip01(0.6 * clip01(strength * 2.5) + 0.25 * clip01(consistency) + 0.15)
        out.append(Candidate(
            module="earnings_move", key=f"{t}-{nxt.isoformat()}", tickers=[t], name=str(row["name"]),
            cik=int(row["cik"]), subtype=sub, score=score,
            headline=(f"earnings ~{nxt.isoformat()} (est.): options imply {pct(implied_event, 1)} event move "
                      f"vs {pct(hist_mean, 1)} avg of last {len(moves)} (x{ratio:.2f})"),
            metrics={"next_earnings_est": nxt.isoformat(), "expiry": e1.isoformat(),
                     "straddle_move": mv, "implied_event_move": implied_event, "hist_moves": moves,
                     "hist_mean": hist_mean, "ratio": ratio, "base_iv": base_iv},
            questions=QUESTIONS,
            instruments=["long_straddle"] if sub.startswith("cheap") else ["iron_fly"]))
    log.info("earnings_move: %d names with chains checked", checked)
    out.sort(key=lambda c: c.score, reverse=True)
    return out[: int(p.get("top_n", 8))]
