"""Research packs: everything the research agent needs about one candidate,
pre-fetched (its sandbox can't reach SEC or market-data hosts directly)."""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.sec import extract_section
from ..screens.base import Candidate, Context
from ..util import dump_json, log, money, pct
from ..valuation import volmodel

KEY_FORMS = {"10-K", "10-Q", "8-K", "DEF 14A", "DEFM14A", "PRE 14A", "SC TO-I", "SC TO-T", "SC 14D9",
             "SCHEDULE 13D", "SC 13D", "S-1", "S-3", "424B5", "10-12B", "N-CSR", "N-CSRS", "425"}
EQUITY_MODULES = {"value", "growth", "vol", "earnings_move", "events", "funds", "forced_selling",
                  "smart_money", "idea_flow", "adhoc"}


def _ret(c: pd.Series, days: int) -> float | None:
    if len(c) <= days:
        return None
    return float(c.iloc[-1] / c.iloc[-1 - days] - 1)


def price_block(ctx: Context, t: str) -> tuple[dict, pd.DataFrame]:
    h = ctx.history(t, 5)
    if h.empty:
        return {}, h
    c = h["close"]
    spy = ctx.history("SPY", 1)["close"]
    j = pd.concat([np.log(c).diff(), np.log(spy).diff()], axis=1, keys=["s", "m"]).dropna().tail(252)
    beta = float(j.cov().iloc[0, 1] / j["m"].var()) if len(j) > 60 else None
    yr = c[c.index >= pd.Timestamp(dt.date(ctx.asof.year, 1, 1))]
    blk = {
        "close": float(c.iloc[-1]), "as_of": c.index[-1].date().isoformat(),
        "ret_1m": _ret(c, 21), "ret_3m": _ret(c, 63), "ret_6m": _ret(c, 126), "ret_1y": _ret(c, 252),
        "ret_ytd": float(c.iloc[-1] / yr.iloc[0] - 1) if len(yr) > 1 else None,
        "high_52w": float(c.tail(252).max()), "low_52w": float(c.tail(252).min()),
        "drawdown_5y": float(1 - c.iloc[-1] / h["high"].max()),
        "rv20_yz": volmodel.yang_zhang(h, 20), "vol_forecast_1m": volmodel.har_forecast(c, 21),
        "beta_1y": beta,
    }
    return blk, h


def fmt_table(df: pd.DataFrame, scale: float = 1e6) -> str:
    if df.empty:
        return "_no XBRL annual data_"
    cols = list(df.columns)
    lines = ["| FY end | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for idx, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if pd.isna(v):
                cells.append("")
            elif c == "shares":
                cells.append(f"{v / 1e6:,.1f}M")
            else:
                cells.append(f"{v / scale:,.1f}")
        lines.append(f"| {idx} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n\n_(USD millions unless noted)_"


def build(ctx: Context, c: Candidate, also_flagged: list[dict], qdir: Path) -> Path:
    d = qdir / c.slug
    d.mkdir(parents=True, exist_ok=True)
    t = c.tickers[0] if c.tickers else None
    pack: dict = {"candidate": c.to_dict(), "asof": ctx.asof.isoformat(), "risk_free": ctx.r,
                  "also_flagged": [x for x in also_flagged if x["module"] != c.module or x["headline"] != c.headline]}
    md: list[str] = [f"# {c.name} ({', '.join(c.tickers)}) — {c.module}/{c.subtype}",
                     f"*Pack built {ctx.asof} after the close. Risk-free {pct(ctx.r, 2)}. "
                     f"Screen score {c.score:.2f}{' — hard fair value' if c.hard_fv else ''}.*",
                     "", "## Why it was flagged", c.headline, ""]
    if pack["also_flagged"]:
        md += ["Also flagged by:"] + [f"- {x['module']}/{x['subtype']}: {x['headline']}" for x in pack["also_flagged"]] + [""]
    md += ["**Screen metrics**", "```", _kv(c.metrics), "```", ""]

    if t and c.module in EQUITY_MODULES:
        blk, h = price_block(ctx, t)
        pack["price"] = blk
        if not h.empty:
            h.tail(520)[["open", "high", "low", "close", "volume"]].to_csv(d / "prices.csv")
        md += ["## Price & risk", "```", _kv(blk), "```", ""]
        u = ctx.universe[ctx.universe["ticker"] == t]
        if not u.empty:
            r = u.iloc[0]
            snap = {k: r.get(k) for k in ("market_cap", "ev", "net_cash", "fcf", "fcf_prev", "fcf_yield", "ev_ebit",
                                          "earnings_yield", "rev_growth", "op_margin", "op_margin_prev",
                                          "interest_cover", "ncav_ratio", "p_tbv", "debt", "shares")}
            pack["valuation_snapshot"] = snap
            md += ["## Valuation snapshot (latest FY flows, latest quarter balance sheet)", "```", _kv(snap), "```", ""]
        cik = c.cik or ctx.cik_for(t)
        if cik:
            _company_section(ctx, cik, c, d, pack, md)
        try:
            from ..data.markets import finra_short_interest
            si = finra_short_interest(t)
        except Exception:
            si = []
        if si:
            pack["short_interest"] = si
            md += ["## Short interest (FINRA, settlement dates)", "```",
                   "\n".join(_kv(r).replace("\n", " | ") for r in si), "```", ""]
        ch = ctx.chain(t)
        if ch is not None and not ch.df.empty:
            s = ctx.chain_summary(t)
            pack["options"] = s
            cols = ["expiry", "cp", "strike", "bid", "ask", "mid", "volume", "oi"]
            sub = ch.df[(ch.df["strike"].between(ch.spot * 0.4, ch.spot * 2.2))][cols]
            sub.to_csv(d / "chain.csv", index=False)
            md += ["## Options", f"Chain saved to `chain.csv` ({len(sub)} contracts, source {ch.source}, delayed).",
                   "```", _kv({k: v for k, v in (s or {}).items() if k != "term"}), "```",
                   "ATM IV term structure: " + ", ".join(f"{x['days']}d {pct(x['atm_iv'])}" for x in (s or {}).get("term", [])),
                   ""]
        else:
            md += ["## Options", "_No listed options found (or chain unavailable)._", ""]
    elif c.module == "futures":
        md += ["## Futures data", "Use the IBKR connector (search_futures + get_price_snapshot) for the live "
               "term structure, and options on futures if a defined-risk expression is better.", ""]

    if c.links:
        md += ["## Source filings"] + [f"- {u}" for u in c.links] + [""]
        if c.module in ("events", "smart_money") and "sec.gov" in c.links[0]:
            try:
                if c.links[0].lower().endswith(".xml"):      # EDGAR XML Schedule 13D (2025+)
                    item4 = _xml_purpose(ctx.http.get(c.links[0], ttl=30 * 86400) or b"")
                    txt = item4
                else:
                    txt = ctx.sec.filing_text(c.links[0], 200_000)
                    item4 = extract_section(txt, [r"Item\s*4\.?\s*Purpose of (the )?Transaction"], 7000)
                md += ["### Filing excerpt" + (" — Item 4 (purpose)" if item4 else ""), "```",
                       item4 or txt[:9000], "```", ""]
            except Exception as e:
                log.debug("excerpt %s: %s", c.links[0], e)

    md += ["## Questions to answer", *[f"- {q}" for q in c.questions],
           "- Apply research/RUBRIC.md (thesis test, value-trap checks, sustained vs peak-and-fade).", "",
           "## Instruments the screen suggests", ", ".join(c.instruments), ""]
    dump_json(pack, d / "pack.json")
    text = "\n".join(md)
    (d / "pack.md").write_text(text[:60_000])
    return d / "pack.md"


def _company_section(ctx: Context, cik: int, c: Candidate, d: Path, pack: dict, md: list[str]) -> None:
    try:
        sub = ctx.sec.submissions(cik)
    except Exception as e:
        log.debug("submissions %s: %s", cik, e)
        sub = {}
    info = {"cik": cik, "sic": sub.get("sic"), "industry": sub.get("sicDescription"),
            "exchanges": sub.get("exchanges"), "fiscal_year_end": sub.get("fiscalYearEnd"),
            "state": sub.get("stateOfIncorporation")}
    pack["company"] = info
    md += ["## Company", "```", _kv(info), "```", ""]
    try:
        tab = ctx.sec.annual_table(cik)
    except Exception as e:
        log.debug("companyfacts %s: %s", cik, e)
        tab = pd.DataFrame()
    pack["annual"] = tab.reset_index().to_dict("records") if not tab.empty else []
    md += ["## Annual financials (10-K, XBRL)", fmt_table(tab), ""]
    try:
        f = ctx.sec.recent_filings(cik)
    except Exception:
        f = pd.DataFrame()
    if not f.empty:
        f = f[f["form"].isin(KEY_FORMS)].head(15)
        pack["filings"] = f[["form", "filingDate", "url"] + (["items"] if "items" in f else [])].to_dict("records")
        md += ["## Recent filings"] + [f"- {r['filingDate']} {r['form']} {r.get('items') or ''} — {r['url']}"
                                       for _, r in f.iterrows()] + [""]
        periodic = f[f["form"].isin(["10-Q", "10-K"])]
        if not periodic.empty and c.module in ("value", "growth", "forced_selling", "funds", "adhoc"):
            url = periodic.iloc[0]["url"]
            try:
                txt = ctx.sec.filing_text(url, 400_000)
                mdna = extract_section(txt, [r"Item\s*2\.\s*Management.s Discussion",
                                             r"Item\s*7\.\s*Management.s Discussion"], 10_000)
                if mdna:
                    md += [f"### MD&A excerpt — latest {periodic.iloc[0]['form']}", "```", mdna, "```", ""]
            except Exception as e:
                log.debug("MD&A %s: %s", url, e)


def _xml_purpose(body: bytes, max_chars: int = 7000) -> str:
    """Text of the purpose-of-transaction element(s) in an XML Schedule 13D."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return ""
    parts = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if ("purpose" in tag or tag in ("item4", "item_4")) and "".join(el.itertext()).strip():
            parts.append(" ".join("".join(el.itertext()).split()))
    return "\n\n".join(dict.fromkeys(parts))[:max_chars]


def _kv(d: dict) -> str:
    out = []
    for k, v in d.items():
        if isinstance(v, float):
            if math.isnan(v):
                continue
            if "shares" in k and abs(v) >= 1e5:
                v = f"{v / 1e6:,.1f}M shares"
            elif abs(v) >= 1e5:
                v = money(v)
            else:
                v = f"{v:.4g}"
        elif isinstance(v, (list, dict)):
            v = str(v)[:300]
        out.append(f"{k}: {v}")
    return "\n".join(out)
