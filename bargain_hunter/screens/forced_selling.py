"""Forced / non-economic selling: December tax-loss candidates with healthy cash
flow, and recently spun-off companies that index funds and parent holders dump."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from ..util import log, pct
from .base import Candidate, Context, clip01, screen

TAX_Q = ["Is the decline driven by fundamentals or by tax-loss / window-dressing selling?",
         "Does FCF cover debt service comfortably; what would a January rebound to the 200-day average imply?"]
SPIN_Q = ["Spin-co vs parent size: who must sell (index exclusion, mandate mismatch)?",
          "Management incentive plan, debt loaded onto the spin-co, standalone costs.",
          "Valuation vs peers once forced selling is done (typically 3-9 months after the spin)."]


@screen("forced_selling")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("forced_selling")
    out: list[Candidate] = []
    u = ctx.universe[ctx.universe["in_universe"]]

    # --- tax-loss selling (seasonal) ---------------------------------------------------
    if ctx.asof.month in set(p.get("taxloss_months", [11, 12, 1])):
        year = ctx.asof.year if ctx.asof.month != 1 else ctx.asof.year - 1
        start = dt.date(year - 1, 12, 20).isoformat()
        closes = ctx.store.closes(list(u["ticker"]), start=start)
        if not closes.empty:
            first = closes[closes.index >= pd.Timestamp(dt.date(year, 1, 1))].iloc[0]
            ytd = closes.iloc[-1] / first - 1
            ok = u.set_index("ticker")
            ok = ok.assign(ytd=ytd.reindex(ok.index))
            sel = ok[(ok["ytd"] <= -float(p.get("taxloss_min_ytd_drop", 0.4))) & (ok["fcf"] > 0) &
                     (ok["fcf_prev"] > 0) & (ok["interest_cover"].fillna(99) >= 2)]
            for t, r in sel.iterrows():
                out.append(Candidate(
                    module="forced_selling", key=f"taxloss-{t}-{year}", tickers=[t], name=str(r["name"]),
                    cik=int(r["cik"]), subtype="tax_loss", score=clip01(-r["ytd"] * 0.8 + r["fcf_yield"] * 2),
                    headline=f"{pct(r['ytd'])} YTD with positive FCF (yield {pct(r['fcf_yield'])}) - tax-loss candidate",
                    metrics={"ytd": float(r["ytd"]), "fcf_yield": float(r["fcf_yield"]),
                             "market_cap": float(r["market_cap"])},
                    questions=TAX_Q, instruments=["stock", "call_vertical", "long_call"]))

    # --- recent spin-offs: new listings whose filer submitted a Form 10 -----------------
    window = int(p.get("spinoff_window_days", 120))
    first_dates = pd.read_sql_query(
        "SELECT ticker, MIN(date) AS first FROM prices GROUP BY ticker HAVING first >= ?",
        ctx.store.db, params=[(ctx.asof - dt.timedelta(days=window)).isoformat()])
    seeded_cut = ctx.store.kv_get("first_seed_date")
    if seeded_cut:  # ignore tickers whose 'first' date is just our own seed horizon
        first_dates = first_dates[first_dates["first"] > seeded_cut]
    for t in first_dates["ticker"]:
        cik = ctx.cik_for(t)
        if not cik:
            continue
        try:
            subs = ctx.sec.recent_filings(cik)
        except Exception as e:
            log.debug("submissions %s: %s", t, e)
            continue
        if subs.empty or not subs["form"].isin(["10-12B", "10-12B/A"]).any():
            continue
        first = first_dates.loc[first_dates["ticker"] == t, "first"].iloc[0]
        close = ctx.close(t)
        out.append(Candidate(
            module="forced_selling", key=f"spin-{t}", tickers=[t],
            name=str(ctx.tickers.loc[ctx.tickers["ticker"] == t, "name"].iloc[0]),
            cik=cik, subtype="spinoff_aftermath", score=0.55,
            headline=f"spun off, trading since {first}; close ${close:.2f}" if close else f"spun off, trading since {first}",
            metrics={"first_trade": first, "close": close}, questions=SPIN_Q,
            instruments=["stock", "leaps"]))
    return out
