"""Growth at a fair price: businesses that look expensive on today's numbers but
cheap on the earnings they are about to produce.

Four signals, combined:
* forward_cheap      - consensus EPS grows fast enough that the FY2 P/E (and PEG) is low,
                       even if the trailing P/E looks extreme;
* revision_momentum  - FY2 EPS estimates rising faster than the share price, so the
                       forward P/E is compressing while the stock "looks" up a lot;
* acceleration       - y/y revenue growth accelerating over recent quarters with stable
                       or rising gross margin (from SEC filings; catches inflections
                       before consensus does);
* theme exposure     - membership of a structural theme in research/themes.yaml, or new
                       mentions of its keywords in SEC filings (boost, not a trigger).
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from ..data import estimates
from ..util import ROOT, log, pct
from .base import Candidate, Context, clip01, screen

QUESTIONS = [
    "Variant perception: what does consensus assume for revenue/EPS over 2-3 years, and why will it be too low?",
    "Durability: moat, capacity constraints, pricing power, customer concentration; position in the value chain "
    "(chokepoint vs commodity supplier).",
    "Peak-cycle trap: are margins far above the company's history? Where are we in the capex/inventory cycle? "
    "A low forward P/E at a cyclical peak is not cheap.",
    "Quality of EPS: stock-based compensation, dilution, one-offs; cash conversion of earnings.",
    "Reverse DCF: what growth does today's price imply (python -m bargain_hunter rdcf ...)?",
    "Value at a 2-3 year horizon: earnings power by scenario x exit multiple; bear = estimate cuts + de-rating.",
]


def load_themes() -> list[dict]:
    p = Path(ROOT / "research" / "themes.yaml")
    return ((yaml.safe_load(p.read_text()) or {}).get("themes") or []) if p.exists() else []


def theme_members(themes: list[dict]) -> dict[str, str]:
    out = {}
    for th in themes:
        for layer, ticks in (th.get("layers") or {}).items():
            for t in ticks or []:
                out[str(t).upper().replace(".", "-")] = f"{th['name']} / {layer}"
    return out


def _pkey(p: str) -> tuple[int, int]:
    return int(p[2:6]), int(p[-1])


def quarterly_metrics(ctx: Context) -> pd.DataFrame:
    q = ctx.sec.quarterly(ctx.asof, 8)
    if q.empty:
        return pd.DataFrame(columns=["cik"])
    rev = q[q["concept"] == "revenue"].pivot_table(index="cik", columns="period", values="val", aggfunc="first")
    gp = q[q["concept"] == "gross_profit"].pivot_table(index="cik", columns="period", values="val", aggfunc="first")
    op = q[q["concept"] == "op_income"].pivot_table(index="cik", columns="period", values="val", aggfunc="first")
    periods = sorted(rev.columns, key=_pkey, reverse=True)
    prior = {p: f"CY{_pkey(p)[0] - 1}Q{_pkey(p)[1]}" for p in periods}
    rows = []
    for cik, r in rev.iterrows():
        yoys, p0 = [], None
        for p in periods:
            a, b = r.get(p), r.get(prior[p])
            if pd.notna(a) and pd.notna(b) and a > 0 and b > 0:     # both positive: no negative-base artifacts
                yoys.append(a / b - 1)
                p0 = p0 or p
            if len(yoys) == 3:
                break
        if not yoys:
            continue
        gm0 = gm_prev = None
        if cik in gp.index and p0:
            g = gp.loc[cik]
            if pd.notna(g.get(p0)) and r.get(p0):
                gm0 = g.get(p0) / r.get(p0)
            if pd.notna(g.get(prior[p0])) and r.get(prior[p0]):
                gm_prev = g.get(prior[p0]) / r.get(prior[p0])
        # operating margin now vs the median of the quarters a year or more earlier (peak-cycle check)
        om0 = om_base = None
        if cik in op.index and p0:
            o = op.loc[cik]
            if pd.notna(o.get(p0)) and r.get(p0):
                om0 = o.get(p0) / r.get(p0)
            older = [o.get(p) / r.get(p) for p in periods[4:] if pd.notna(o.get(p)) and pd.notna(r.get(p)) and r.get(p) > 0]
            if older:
                om_base = float(np.median(older))
        rows.append({"cik": cik, "q_period": p0, "q_yoy0": yoys[0], "om0": om0, "om_base": om_base,
                     "q_yoy1": yoys[1] if len(yoys) > 1 else None, "q_yoy2": yoys[2] if len(yoys) > 2 else None,
                     "accel": yoys[0] - yoys[-1] if len(yoys) > 1 else None,
                     "gm0": gm0, "gm_change": (gm0 - gm_prev) if gm0 is not None and gm_prev is not None else None})
    out = pd.DataFrame(rows)
    rpo = ctx.sec.rpo(ctx.asof)
    if not rpo.empty and not out.empty:
        out = out.merge(rpo, on="cik", how="left")
        out["rpo_growth"] = np.where(out["rpo_prev"] > 0, out["rpo"] / out["rpo_prev"] - 1, np.nan)
    return out


def keyword_hits(ctx: Context, themes: list[dict], days: int) -> dict[str, str]:
    hits: dict[str, str] = {}
    start, end = ctx.asof - dt.timedelta(days=days), ctx.asof + dt.timedelta(days=1)
    for th in themes:
        for kw in th.get("keywords") or []:
            for h in ctx.sec.search(f'"{kw}"', ["10-Q", "10-K", "8-K"], start, end, max_pages=1):
                t = h.tickers[0] if h.tickers else ctx.ticker_for(h.cik)
                if t:
                    hits.setdefault(t, f"{th['name']} (filings mention \"{kw}\")")
    return hits


@screen("growth")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("growth")
    u = ctx.universe
    u = u[u["in_universe"] & ~u["data_suspect"].fillna(False)].copy()
    qm = quarterly_metrics(ctx)
    if not qm.empty:
        u = u.merge(qm, on="cik", how="left")
    for c in ("q_yoy0", "accel", "gm_change", "rpo_growth", "om0", "om_base"):
        if c not in u:
            u[c] = np.nan
    themes = load_themes()
    members = theme_members(themes)
    kw = keyword_hits(ctx, themes, int(p.get("keyword_days", 30))) if themes else {}
    min_g = float(p.get("min_growth", 0.15))
    u["theme"] = u["ticker"].map(members).fillna(u["ticker"].map(kw))
    pre = u[(u["rev_growth"] >= min_g) | (u["q_yoy0"] >= min_g) | u["theme"].notna()].copy()
    pre["prio"] = pre[["rev_growth", "q_yoy0"]].max(axis=1).fillna(0).clip(upper=3) + pre["theme"].notna() * 1.0
    pre = pre.sort_values(["prio", "dollar_vol_20d"], ascending=False).head(int(p.get("max_estimates", 600)))
    est = estimates.get_estimates(ctx.store, list(pre["ticker"]), float(p.get("estimates_ttl_days", 3)),
                                  int(p.get("estimates_budget", 250)))
    closes = ctx.store.closes(list(pre["ticker"]), start=(ctx.asof - dt.timedelta(days=100)).isoformat())

    out = []
    for _, r in pre.iterrows():
        t = r["ticker"]
        fm = estimates.forward_metrics(r["close"], est[t]) if t in est else {}
        px90 = None
        if t in closes and closes[t].dropna().size > 40:
            s = closes[t].dropna()
            px90 = float(s.iloc[-1] / s.iloc[0] - 1)
        rev = fm.get("eps_revision_90d")
        gap = (rev - px90) if rev is not None and px90 is not None else None
        trailing_pe = r["close"] / (r["net_income"] / r["shares"]) \
            if pd.notna(r.get("net_income")) and r.get("net_income", 0) > 0 and r.get("shares") else None
        flags = []
        e = est.get(t, {})
        analysts = e.get("analysts")
        covered = analysts is None or analysts >= int(p.get("min_analysts", 5))
        profitable_next = (e.get("eps_fy1") or 0) > 0
        if (fm.get("eps_cagr") or 0) >= float(p.get("min_eps_cagr", 0.2)) and fm.get("peg2") is not None \
                and fm["peg2"] <= float(p.get("max_peg", 1.0)) and (fm.get("fwd_pe2") or 99) <= float(p.get("max_fwd_pe2", 30)) \
                and profitable_next and covered:
            flags.append("forward_cheap")
        if rev is not None and rev >= float(p.get("min_revision", 0.1)) and gap is not None and covered \
                and profitable_next and gap >= float(p.get("min_revision_gap", 0.05)) \
                and ((fm.get("fwd_pe2") or 99) <= 45 or (fm.get("peg2") or 9) <= 1.5):
            flags.append("revision_momentum")
        if pd.notna(r.get("q_yoy0")) and r["q_yoy0"] >= min_g and pd.notna(r.get("accel")) \
                and r["accel"] >= float(p.get("min_accel", 0.08)) and (pd.isna(r.get("gm_change")) or r["gm_change"] >= -0.01):
            flags.append("acceleration")
        if not flags:
            continue
        # peak-cycle guard: margins far above their own history make a low forward P/E suspect
        peak = (pd.notna(r.get("om0")) and r["om0"] >= 0.25 and pd.notna(r.get("om_base"))
                and (r["om_base"] <= 0 or r["om0"] >= float(p.get("peak_margin_ratio", 1.8)) * r["om_base"]))
        peg = fm.get("peg2")
        score = clip01(
            0.30 * (clip01(1 - min(peg, 2) / 2) if peg is not None else 0.3)
            + 0.25 * (clip01(gap * 3) if gap is not None else 0.0)
            + 0.20 * (clip01(r["accel"] * 4) if pd.notna(r.get("accel")) else 0.0)
            + 0.15 * clip01((fm.get("eps_cagr") or 0) * 2)
            + 0.10 * (1.0 if pd.notna(r.get("theme")) else 0.0)
            + 0.05 * (len(flags) - 1))
        if peak:
            score *= 0.6
        bits = []
        if fm.get("fwd_pe2"):
            bits.append(f"P/E {'%.0f' % trailing_pe if trailing_pe else 'n/m'} trailing → {fm['fwd_pe2']:.0f} on FY2 "
                        f"(EPS CAGR {pct(fm.get('eps_cagr'))}, PEG {peg:.2f})" if peg else
                        f"FY2 P/E {fm['fwd_pe2']:.0f}")
        if rev is not None:
            bits.append(f"FY2 EPS est. {rev:+.0%} in 90d" + (f" vs price {px90:+.0%}" if px90 is not None else ""))
        if pd.notna(r.get("q_yoy0")):
            yo = [r.get("q_yoy2"), r.get("q_yoy1"), r.get("q_yoy0")]
            bits.append("revenue y/y " + " → ".join(pct(x) for x in yo if pd.notna(x)))
        if pd.notna(r.get("rpo_growth")):
            bits.append(f"backlog {pct(r['rpo_growth'])} y/y")
        if peak:
            bits.append(f"PEAK-CYCLE RISK: op margin {pct(r['om0'])} vs {pct(r['om_base'])} a year+ earlier")
        if analysts is not None and analysts < int(p.get("min_analysts", 5)):
            bits.append(f"thin coverage ({analysts} analysts)")
        if pd.notna(r.get("theme")):
            bits.append(f"theme: {r['theme']}")
        metrics = {**{k: (None if v is None or (isinstance(v, float) and math.isnan(v)) else v) for k, v in fm.items()},
                   "trailing_pe": trailing_pe, "price_90d": px90, "revision_gap": gap,
                   "consensus": est.get(t, {}), "theme": None if pd.isna(r.get("theme")) else r["theme"],
                   **{k: (None if pd.isna(r.get(k)) else float(r.get(k))) for k in
                      ("q_yoy0", "q_yoy1", "q_yoy2", "accel", "gm0", "gm_change", "rpo_growth", "rev_growth",
                       "op_margin", "fcf_yield", "market_cap")},
                   "q_period": r.get("q_period"), "flags": flags, "peak_cycle": bool(peak),
                   "op_margin_q": None if pd.isna(r.get("om0")) else float(r["om0"]),
                   "op_margin_base": None if pd.isna(r.get("om_base")) else float(r["om_base"]),
                   "analysts": analysts}
        out.append(Candidate(
            module="growth", key=t, tickers=[t], name=str(r["name"]), cik=int(r["cik"]),
            subtype="+".join(flags), headline="; ".join(bits), score=score, metrics=metrics,
            questions=QUESTIONS, instruments=["stock", "leaps", "call_vertical", "cash_secured_put"]))
    log.info("growth: %d pre-filtered, %d with estimates, %d flagged", len(pre), len(est), len(out))
    out.sort(key=lambda c: c.score, reverse=True)
    # at most N names per theme layer, so one hot theme can't fill the module
    per_layer, kept = int(p.get("max_per_theme_layer", 2)), []
    seen: dict[str, int] = {}
    for c in out:
        th = c.metrics.get("theme")
        if th:
            if seen.get(th, 0) >= per_layer:
                continue
            seen[th] = seen.get(th, 0) + 1
        kept.append(c)
    return kept[: int(p.get("top_n", 15))]
