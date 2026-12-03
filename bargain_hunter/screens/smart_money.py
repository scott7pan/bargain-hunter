"""Smart money: activist 13D filings, short-seller reports, and new 13F
positions of concentrated value funds. Who to watch lives in
research/watchlist.yaml (edit it to add or remove names)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import yaml

from ..data import feeds, markets
from ..data.sec import norm_company
from ..util import ROOT, log, pct
from .base import Candidate, Context, clip01, screen

FORMS_13D = ["SCHEDULE 13D", "SCHEDULE 13D/A", "SC 13D", "SC 13D/A"]

ACTIVIST_Q = ["Read Item 4 (purpose) of the 13D: demands, board seats, sale/breakup, capital return?",
              "Activist's track record at similar campaigns; stake size and cost basis; standstill or settlement?",
              "Is the stock still cheap after the 13D pop; what is it worth if the activist wins vs. walks away?"]
SHORT_Q = ["Classify the allegations: fraud/accounting (avoid unless clearly refuted) vs. valuation/competition "
           "(a sell-off may overshoot).", "Company rebuttal, auditor, insiders buying or selling since the report.",
           "Price reaction vs. the substance: is the downside now priced in?"]
FUND_Q = ["Why might the fund own it (fund letter, 13D/G, public comments)?",
          "Approximate cost basis (quarter VWAP) vs. today's price; position size in the fund.",
          "Does the fund typically hold for years or trade around positions?"]


def load_watchlist() -> dict:
    p = Path(ROOT / "research" / "watchlist.yaml")
    return (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}


def _subject_ticker(ctx: Context, ciks: list[str]) -> tuple[str | None, int | None]:
    for c in ciks:
        t = ctx.ticker_for(c)
        if t:
            return t, int(c)
    return None, None


def activists(ctx: Context, wl: dict, days: int) -> list[Candidate]:
    start, end = ctx.asof - dt.timedelta(days=days), ctx.asof + dt.timedelta(days=1)
    out: dict[str, Candidate] = {}
    for a in wl.get("activists") or []:
        hits = ctx.sec.search(f'"{a["search"]}"', FORMS_13D, start, end, max_pages=1)
        for h in hits:
            ticker, cik = _subject_ticker(ctx, h.all_ciks or [h.cik])
            if not ticker:
                continue
            initial = not h.form.endswith("/A")
            key = f"13d-{ticker}"
            score = 0.75 if initial else 0.45
            prev = out.get(key)
            if prev and prev.score >= score:
                if a["name"] not in prev.metrics["activists"]:
                    prev.metrics["activists"].append(a["name"])
                continue
            close = ctx.close(ticker)
            out[key] = Candidate(
                module="smart_money", key=key, tickers=[ticker], cik=cik,
                name=str(ctx.tickers.loc[ctx.tickers["ticker"] == ticker, "name"].iloc[0]),
                subtype="activist_13d" if initial else "activist_13d_amendment", score=score,
                headline=f"{a['name']} filed {'a new 13D' if initial else 'a 13D amendment'} on {h.file_date}"
                         + (f"; close ${close:.2f}" if close else ""),
                metrics={"activists": [a["name"]], "form": h.form, "file_date": h.file_date, "close": close},
                links=[h.url], questions=ACTIVIST_Q, instruments=["stock", "leaps", "call_vertical"])
    return list(out.values())


def short_reports(ctx: Context, wl: dict, days: int, valid: set[str]) -> list[Candidate]:
    out = []
    cut = ctx.asof - dt.timedelta(days=days)
    status = {}
    for s in wl.get("short_sellers") or []:
        if not s.get("feed"):
            continue
        items = feeds.fetch_feed(ctx.http, s["feed"], s["name"])
        status[s["name"]] = len(items)
        for it in items:
            if it.published and it.published < cut:
                continue
            tickers = feeds.extract_tickers(it.title, valid) or \
                feeds.extract_tickers(it.summary[:5000], valid, min_bare_count=2)
            for t in tickers[:2]:
                h = ctx.history(t, 1)
                ret = None
                if it.published is not None and not h.empty:
                    pre = h[h.index < pd.Timestamp(it.published)]["close"]
                    if not pre.empty:
                        ret = float(h["close"].iloc[-1] / pre.iloc[-1] - 1)
                drop = -ret if ret is not None and ret < 0 else 0.0
                out.append(Candidate(
                    module="smart_money", key=f"short-{t}-{it.published}", tickers=[t], cik=ctx.cik_for(t),
                    name=str(ctx.tickers.loc[ctx.tickers["ticker"] == t, "name"].iloc[0]),
                    subtype="short_report", score=clip01(0.4 + drop * 1.5),
                    headline=f"{s['name']} short report {it.published}: \"{it.title[:90]}\""
                             + (f"; stock {pct(ret)} since" if ret is not None else ""),
                    metrics={"short_seller": s["name"], "title": it.title, "published": str(it.published),
                             "return_since": ret},
                    links=[it.link], questions=SHORT_Q, instruments=["stock", "cash_secured_put", "leaps"]))
    ctx.shared["short_feed_status"] = status
    return out


def fund_13f(ctx: Context, wl: dict, valid_names: dict[str, str]) -> list[Candidate]:
    """New positions / big increases in the latest 13F vs the one before.
    Re-checked at most weekly per fund; results stay live for 30 days."""
    out = []
    for f in wl.get("funds_13f") or []:
        key = f"13f:{f['name']}"
        cached = ctx.store.kv_get(key, max_age_days=7)
        if cached is None:
            cached = _fund_changes(ctx, f, valid_names)
            ctx.store.kv_set(key, cached)
        if not cached or not cached.get("filed"):
            continue
        filed = dt.date.fromisoformat(cached["filed"])
        if (ctx.asof - filed).days > 30:
            continue
        for ch in cached.get("changes", []):
            t = ch.get("ticker")
            if not t or t not in valid_names.values():
                continue
            out.append(Candidate(
                module="smart_money", key=f"13f-{t}-{cached['period']}-{f['name']}", tickers=[t],
                cik=ctx.cik_for(t), name=ch["issuer"], subtype="fund_new_position",
                score=clip01(0.35 + min(ch["weight"], 0.1) * 3),
                headline=f"{f['name']} {'new position' if ch['new'] else 'added ' + pct(ch['change'])} "
                         f"({pct(ch['weight'], 1)} of 13F portfolio, period {cached['period']}, filed {cached['filed']})",
                metrics={"fund": f["name"], **ch, "period": cached["period"]},
                questions=FUND_Q, instruments=["stock", "leaps"]))
    return out


def _fund_changes(ctx: Context, f: dict, valid_names: dict[str, str]) -> dict:
    start = ctx.asof - dt.timedelta(days=150)
    hits = ctx.sec.search(f'"{f["search"]}"', ["13F-HR"], start, ctx.asof + dt.timedelta(days=1), max_pages=1)
    ciks = [h.cik for h in hits if h.cik]
    if not ciks:
        return {}
    cik = int(pd.Series(ciks).mode().iloc[0])
    filings = ctx.sec.latest_13f(cik, 2)
    if len(filings) < 2:
        return {}
    new, old = (ctx.sec.thirteenf_holdings(cik, x["accessionNumber"]) for x in filings)
    if new.empty:
        return {}
    total = new["value"].sum()
    m = new.merge(old[["cusip", "shares"]].rename(columns={"shares": "old_shares"}), on="cusip", how="left") \
        if not old.empty else new.assign(old_shares=float("nan"))
    m["weight"] = m["value"] / total
    m["new"] = m["old_shares"].isna()
    m["change"] = m["shares"] / m["old_shares"] - 1
    sel = m[(m["weight"] >= 0.01) & (m["new"] | (m["change"] >= 0.5))]
    changes = []
    unmapped = []
    for _, r in sel.iterrows():
        t = valid_names.get(norm_company(r["issuer"]))
        changes.append({"issuer": r["issuer"], "cusip": r["cusip"], "ticker": t, "weight": float(r["weight"]),
                        "new": bool(r["new"]), "change": None if r["new"] else float(r["change"])})
        if not t:
            unmapped.append(r["cusip"])
    if unmapped:
        figi = markets.openfigi_tickers(ctx.http, unmapped)
        for ch in changes:
            ch["ticker"] = ch["ticker"] or figi.get(ch["cusip"])
    log.info("13F %s: %d new/increased positions", f["name"], len(changes))
    return {"cik": cik, "period": filings[0]["reportDate"], "filed": filings[0]["filingDate"], "changes": changes}


@screen("smart_money")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("smart_money")
    wl = load_watchlist()
    valid = set(ctx.tickers["ticker"])
    out = activists(ctx, wl, int(p.get("activist_lookback_days", 7)))
    out += short_reports(ctx, wl, int(p.get("short_lookback_days", 10)), valid)
    if p.get("funds_13f", True):
        names = {}
        liq = ctx.stats["dollar_vol_20d"] if "dollar_vol_20d" in ctx.stats else pd.Series(dtype=float)
        for _, r in ctx.tickers.sort_values("ticker").iterrows():
            k = norm_company(r["name"])
            if k and (k not in names or liq.get(r["ticker"], 0) > liq.get(names[k], 0)):
                names[k] = r["ticker"]
        out += fund_13f(ctx, wl, names)
    out.sort(key=lambda c: c.score, reverse=True)
    return out[: int(p.get("top_n", 15))]
