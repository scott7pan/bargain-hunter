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


DROP_Q = ["What caused the drop (short report, guidance cut, lost contract, dilution, index deletion, fraud)?",
          "Is the damage to intrinsic value smaller than the fall in price? Quantify both.",
          "Who is selling (forced/mechanical vs informed) and is the selling done?"]


def sharp_drops(ctx: Context, p: dict, u: pd.DataFrame) -> list[Candidate]:
    from .earnings_move import _earnings_dates
    thr = float(p.get("sharp_drop_pct", 0.15))
    days = int(p.get("sharp_drop_days", 3))
    closes = ctx.store.closes(list(u["ticker"]), start=(ctx.asof - dt.timedelta(days=20)).isoformat())
    if closes.empty or len(closes) < days + 1:
        return []
    rets = closes.pct_change(fill_method=None).iloc[-days:].dropna(axis=1, how="all")
    if rets.empty:
        return []
    worst, when = rets.min(), rets.idxmin()
    hit = worst[worst <= -thr].sort_values().head(int(p.get("sharp_drop_top", 8)))
    out = []
    for t, r in hit.items():
        row = u[u["ticker"] == t].iloc[0]
        d = when[t].date()
        earn = any(abs((e - d).days) <= 1 for e in _earnings_dates(ctx, int(row["cik"])))
        out.append(Candidate(
            module="forced_selling", key=f"drop-{t}-{d}", tickers=[t], name=str(row["name"]), cik=int(row["cik"]),
            subtype="post_earnings_drop" if earn else "sharp_drop",
            score=clip01((0.35 if earn else 0.5) + (-r - thr) * 1.5),
            headline=f"fell {pct(-r)} on {d}" + (" around earnings" if earn else " with no earnings release that day")
                     + (f"; FCF yield {pct(row['fcf_yield'])}" if pd.notna(row.get("fcf_yield")) else ""),
            metrics={"drop": float(r), "date": d.isoformat(), "earnings_day": earn,
                     "fcf_yield": None if pd.isna(row.get("fcf_yield")) else float(row["fcf_yield"]),
                     "market_cap": float(row["market_cap"])},
            questions=DROP_Q, instruments=["stock", "cash_secured_put", "leaps"]))
    return out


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
            # FCF yields above 60% are data errors or lenders' cash flows (mortgage REITs), not cash generation
            # and the business must earn an operating profit: brokers, lenders and mortgage REITs
            # (no operating-income tag) report client and loan flows as operating cash flow
            ok = ok[~ok["data_suspect"].fillna(False) & (ok["fcf_yield"] <= 0.6) & (ok["op_income"] > 0)]
            sel = ok[(ok["ytd"] <= -float(p.get("taxloss_min_ytd_drop", 0.4))) & (ok["fcf"] > 0) &
                     (ok["fcf_prev"] > 0) & (ok["interest_cover"].fillna(99) >= 2)]
            for t, r in sel.iterrows():
                out.append(Candidate(
                    module="forced_selling", key=f"taxloss-{t}-{year}", tickers=[t], name=str(r["name"]),
                    cik=int(r["cik"]), subtype="tax_loss", score=clip01(-r["ytd"] * 0.8 + min(r["fcf_yield"], 0.2) * 2),
                    headline=f"{pct(r['ytd'])} YTD with positive FCF (yield {pct(r['fcf_yield'])}) - tax-loss candidate",
                    metrics={"ytd": float(r["ytd"]), "fcf_yield": float(r["fcf_yield"]),
                             "market_cap": float(r["market_cap"])},
                    questions=TAX_Q, instruments=["stock", "call_vertical", "long_call"]))

    # --- sharp drops (possible overreaction; research finds the cause) ------------------
    out += sharp_drops(ctx, p, u)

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
