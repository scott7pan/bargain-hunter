"""Replay one case study: what the screens, and the proposed rules, would have shown day by day,
using only information public on each day. Writes research/cases/<TICKER>/replay.json and .md."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..config import Config, load_config
from ..data.http import Http
from ..data.sec import ANNUAL, INSTANT, SEC
from ..screens import universe as uni
from ..screens import value as value_screen
from ..screens.base import Context
from ..screens.events import SEARCHES as EVENT_SEARCHES
from ..util import RESEARCH, dump_json, log, money, pct
from . import prices as rprices
from .insiders import form4_purchases
from .pit import GROSS_Q, INCOME_Q, REVENUE_Q, Facts
from .signals import (LIVE, NOT_REPLAYABLE, PROPOSED, SIMPLIFICATION_PHRASES, Signal, drawdown,
                      episodes)

CASES = RESEARCH / "cases"
# every column the live fundamentals snapshot can carry, so screens see the same shape
FUND_COLS = ([c for n in ANNUAL for c in (n, f"{n}_end", f"{n}_prev")] +
             [c for n in INSTANT for c in (n, f"{n}_end")] + ["debt"])
HORIZONS = {"3m": 63, "6m": 126, "12m": 252}


def _defaults(cfg: Config) -> dict:
    p = cfg.get_path("replay.proposed", {}) or {}
    return {
        "inflection_min_ey": float(p.get("quarterly_inflection", {}).get("min_earnings_yield", 0.15)),
        "inflection_multiple": float(p.get("quarterly_inflection", {}).get("min_growth_multiple", 2.0)),
        "inflection_fresh_days": int(p.get("quarterly_inflection", {}).get("fresh_days", 120)),
        "reversal_jump": float(p.get("earnings_reversal", {}).get("min_jump", 0.15)),
        "reversal_dd": float(p.get("earnings_reversal", {}).get("min_drawdown", 0.5)),
        "reversal_dd_days": int(p.get("earnings_reversal", {}).get("drawdown_window_days", 1260)),
        "insider_window": int(p.get("insider_buying", {}).get("window_days", 90)),
        "insider_min_people": int(p.get("insider_buying", {}).get("min_insiders", 2)),
        "insider_min_usd": float(p.get("insider_buying", {}).get("min_single_usd", 100_000)),
        "insider_dd": float(p.get("insider_buying", {}).get("min_drawdown", 0.5)),
        "insider_dd_days": int(p.get("insider_buying", {}).get("drawdown_window_days", 1260)),
    }


class CaseData:
    """Everything fetched once for a case."""

    def __init__(self, cfg: Config, ticker: str, start: dt.date, end: dt.date, cik: int | None = None,
                 http: Http | None = None):
        self.cfg, self.ticker, self.start, self.end = cfg, ticker.upper().replace(".", "-"), start, end
        self.http = http or Http(cfg.sec_user_agent)
        self.sec = SEC(self.http)
        if cik is None:
            t = self.sec.tickers()
            m = t[t["ticker"] == self.ticker]
            if m.empty:
                raise SystemExit(f"{self.ticker}: no current SEC ticker; pass --cik for delisted or renamed names")
            cik = int(m.iloc[0]["cik"])
        self.cik = int(cik)
        self.facts = Facts(self.sec.companyfacts(self.cik))
        self.name = self.facts.name or self.ticker
        px_end = min(end + dt.timedelta(days=400), dt.date.today())
        self.px, self.px_source = rprices.history(self.http, self.ticker, start - dt.timedelta(days=5 * 366), px_end)
        self.filings = self.sec.all_filings(self.cik, since=start - dt.timedelta(days=400))
        self.earnings = self._earnings_dates()
        self.insider_buys = form4_purchases(self.sec, self.cik, self.filings,
                                            start - dt.timedelta(days=200), end)
        self.event_hits = self._event_hits()
        self.spin_first = None
        if not self.filings.empty and self.filings["form"].isin(["10-12B", "10-12B/A"]).any() and not self.px.empty:
            self.spin_first = self.px.index[0].date()

    def _earnings_dates(self) -> list[dt.date]:
        f = self.filings
        if f.empty or "items" not in f:
            return []
        m = (f["form"] == "8-K") & f["items"].fillna("").astype(str).str.contains("2.02", regex=False)
        return sorted({dt.date.fromisoformat(x) for x in f.loc[m, "filingDate"]})

    def _event_hits(self) -> list[dict]:
        a, b = self.start - dt.timedelta(days=200), self.end
        out = []
        for sub, query, forms, _prior, _hard in EVENT_SEARCHES:
            for h in self.sec.search(query, forms, a, b, max_pages=1, cik_filter=[self.cik]):
                out.append({"signal": f"events:{sub}", "kind": LIVE, "date": h.file_date, "form": h.form,
                            "query": query, "url": h.url})
        for q in SIMPLIFICATION_PHRASES:
            for h in self.sec.search(q, ["8-K", "10-Q", "10-K"], a, b, max_pages=1, cik_filter=[self.cik]):
                out.append({"signal": "proposed:simplification_event", "kind": PROPOSED, "date": h.file_date,
                            "form": h.form, "query": q, "url": h.url})
        # every 13D filed on the company (the live screen only picks up 'strategic alternatives' ones)
        if not self.filings.empty:
            m = self.filings["form"].astype(str).str.contains("13D")
            for _, r in self.filings[m].iterrows():
                out.append({"signal": "info:13D_filed", "kind": "info", "date": r["filingDate"],
                            "form": r["form"], "query": "", "url": r["url"]})
        seen, dedup = set(), []
        for e in sorted(out, key=lambda e: e["date"]):
            k = (e["signal"], e["date"], e["url"])
            if k not in seen:
                seen.add(k)
                dedup.append(e)
        return dedup


def _fwd(px: pd.DataFrame, d: pd.Timestamp) -> dict[str, float | None]:
    """Forward returns entering at the next session's open (a signal known after the close of d
    can't be bought at d's close), on dividend-adjusted prices."""
    nxt = px[px.index > d]
    if nxt.empty:
        return {k: None for k in HORIZONS}
    adj_open = nxt["open"] * nxt["adj_close"] / nxt["close"]
    base = float(adj_open.iloc[0]) if pd.notna(adj_open.iloc[0]) and adj_open.iloc[0] > 0 else float(nxt["adj_close"].iloc[0])
    after = nxt["adj_close"]
    return {k: (float(after.iloc[n - 1] / base - 1) if len(after) >= n else None) for k, n in HORIZONS.items()}


def run_case(ticker: str, start: dt.date, end: dt.date, out: str | Path | None = None,
             cik: int | None = None, lookalikes: bool = True, cfg: Config | None = None,
             data: CaseData | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    cd = data or CaseData(cfg, ticker, start, end, cik)
    p = _defaults(cfg)
    px = cd.px
    if px.empty:
        log.warning("%s: no price history from any source; replaying filings only", cd.ticker)
    adj = px["adj_close"]
    adj_high = px["high"] * (px["adj_close"] / px["close"])
    hi = np.maximum(adj_high.fillna(adj), adj)
    dvol = (px["close"] * px["volume"]).rolling(20, min_periods=10).median()
    days = [d for d in px.index if start <= d.date() <= end]

    sig: dict[str, Signal] = {}

    def S(key: str, kind: str, desc: str) -> Signal:
        if key not in sig:
            sig[key] = Signal(key, kind, desc)
        return sig[key]

    S("universe:in_universe", LIVE, "Passes the size/liquidity floor (market cap and 20-day $ volume)")
    mc_min = float(cfg.get_path("universe.min_market_cap", 1e8))
    dv_min = float(cfg.get_path("universe.min_dollar_volume", 5e5))
    fs = cfg.module("forced_selling")
    gr = cfg.module("growth")
    monthly, row_cache, last_month = [], {}, None
    filing_days = cd.facts.filing_dates()

    for d in days:
        dd = d.date()
        known = sum(1 for f in filing_days if f <= dd)
        if known not in row_cache:
            row_cache.clear()
            row_cache[known] = cd.facts.fundamentals_row(dd)
        frow = row_cache[known]
        close = float(px.at[d, "close"])
        row = {"ticker": cd.ticker, "name": cd.name, "cik": cd.cik, "close": close,
               "high_5y": close, "dollar_vol_20d": float(dvol.get(d, np.nan)),
               **{c: np.nan for c in FUND_COLS}, **frow}
        u = uni.add_metrics(pd.DataFrame([row]), dd)
        h5 = hi.loc[:d].tail(5 * 252).max()
        dd5 = float(1 - adj.loc[d] / h5) if h5 and h5 > 0 else None
        u["drawdown_5y"] = dd5 if dd5 is not None else np.nan
        r = u.iloc[0]
        mc = r["market_cap"]
        in_u = bool(pd.notna(mc) and mc >= mc_min and pd.notna(r["dollar_vol_20d"]) and r["dollar_vol_20d"] >= dv_min)
        u["in_universe"] = in_u
        if in_u:
            sig["universe:in_universe"].fire(dd)
        dd252 = drawdown(adj, d, 252)

        # --- live: value screen (the real screen code on the point-in-time row) -------------
        ctx = Context(cfg=cfg, http=None, sec=None, store=None, asof=dd, r=0.04, tickers=pd.DataFrame(),
                      stats=pd.DataFrame(), fundamentals=pd.DataFrame(), universe=u,
                      shared={"insider_scores": {}})
        for c in value_screen.run(ctx):
            S(f"value:{c.subtype}", LIVE, "Live value screen (annual figures)").fire(dd, c.headline)

        # --- live: forced selling (conditions mirrored from screens/forced_selling.py) -------
        if in_u and dd.month in set(fs.get("taxloss_months", [11, 12, 1])):
            year = dd.year if dd.month != 1 else dd.year - 1
            ys = adj[(adj.index >= pd.Timestamp(dt.date(year, 1, 1))) & (adj.index <= d)]
            if len(ys) > 5:
                ytd = ys.iloc[-1] / ys.iloc[0] - 1
                if (ytd <= -float(fs.get("taxloss_min_ytd_drop", 0.4)) and (r.get("fcf") or 0) > 0
                        and (r.get("fcf_prev") or 0) > 0 and (r.get("interest_cover") if pd.notna(r.get("interest_cover")) else 99) >= 2):
                    S("forced_selling:tax_loss", LIVE, "Live tax-loss screen").fire(dd, f"{pct(ytd)} YTD")
        if in_u:
            rets = adj.loc[:d].pct_change().tail(int(fs.get("sharp_drop_days", 3)))
            if len(rets) and rets.min() <= -float(fs.get("sharp_drop_pct", 0.15)):
                near = any(abs((e - rets.idxmin().date()).days) <= 1 for e in cd.earnings)
                S("forced_selling:" + ("post_earnings_drop" if near else "sharp_drop"), LIVE,
                  "Live sharp-drop screen").fire(dd, f"{pct(rets.min())} on {rets.idxmin().date()}")

        # --- live: spin-off aftermath (Form 10 filer whose shares started trading recently) ----
        spin = getattr(cd, "spin_first", None)
        if spin is not None and 0 <= (dd - spin).days <= int(fs.get("spinoff_window_days", 120)):
            S("forced_selling:spinoff_aftermath", LIVE, "Live spin-off screen (Form 10 + new listing)").fire(
                dd, f"trading since {spin}")

        # --- live: growth acceleration flag (forward-estimate flags are not replayable) -------
        rq = cd.facts.quarters(REVENUE_Q, dd)
        yoys = []
        for qe, v in list(rq.items())[:6]:
            ya = Facts.year_ago(rq, qe)
            if ya and ya["val"] > 0:
                yoys.append((qe, v["val"] / ya["val"] - 1))
            if len(yoys) == 3:
                break
        if in_u and len(yoys) >= 2:
            g0, accel = yoys[0][1], yoys[0][1] - yoys[-1][1]
            gq = cd.facts.quarters(GROSS_Q, dd)
            gm_ok = True
            q0 = yoys[0][0]
            if q0 in gq and q0 in rq and rq[q0]["val"]:
                ya_g, ya_r = Facts.year_ago(gq, q0), Facts.year_ago(rq, q0)
                if ya_g and ya_r and ya_r["val"]:
                    gm_ok = gq[q0]["val"] / rq[q0]["val"] - ya_g["val"] / ya_r["val"] >= -0.01
            if g0 >= float(gr.get("min_growth", 0.15)) and accel >= float(gr.get("min_accel", 0.08)) and gm_ok:
                S("growth:acceleration", LIVE, "Live growth screen, revenue-acceleration flag").fire(
                    dd, f"revenue y/y {pct(g0)} (accel {accel:+.0%})")

        # --- proposed: quarterly profit inflection ---------------------------------------------
        iq = cd.facts.quarters(INCOME_Q, dd)
        if iq and pd.notna(mc) and mc > 0:
            q0, cur = next(iter(iq.items()))
            ya = Facts.year_ago(iq, q0)
            fresh = (dd - dt.date.fromisoformat(cur["filed"])).days <= p["inflection_fresh_days"]
            if ya is not None and cur["val"] > 0 and fresh and (
                    ya["val"] <= 0 or cur["val"] >= p["inflection_multiple"] * ya["val"]):
                ey = 4 * cur["val"] / mc
                if ey >= p["inflection_min_ey"]:
                    caveat = ""
                    if cur["tag"].split(" ")[0] in ("NetIncomeLoss", "ProfitLoss") and "less discontinued" not in cur["tag"]:
                        caveat = " - net income: the filing has no standard continuing-ops tag, may include one-offs"
                        if ey > 1:
                            caveat += " (P/E under 1: likely a gain)"
                    S("proposed:quarterly_inflection", PROPOSED,
                      "Latest quarter's continuing-ops profit turned positive or doubled y/y, and "
                      "annualised it is >= {:.0%} of market cap".format(p["inflection_min_ey"])).fire(
                        dd, f"Q ending {q0}: {money(cur['val'])} vs {money(ya['val'])} a year earlier "
                            f"({cur['tag']}); annualised P/E {mc / (4 * cur['val']):.1f}{caveat}")

        # --- proposed: first big up-move on earnings after a collapse ---------------------------
        for e in cd.earnings:
            pos = adj.index.searchsorted(pd.Timestamp(e))
            if pos < 1 or pos + 1 >= len(adj):
                continue
            react_day = adj.index[pos + 1] if adj.index[pos].date() == e else adj.index[pos]
            if react_day != d:
                continue
            before = adj.index[pos - 1]
            jump = adj.loc[d] / adj.loc[before] - 1
            ddb = drawdown(adj, before, p["reversal_dd_days"])
            if jump >= p["reversal_jump"] and ddb is not None and ddb >= p["reversal_dd"]:
                S("proposed:earnings_reversal", PROPOSED,
                  "Two-session move >= {:.0%} around an earnings release while >= {:.0%} below the "
                  "{}-day high".format(p["reversal_jump"], p["reversal_dd"], p["reversal_dd_days"])).fire(
                    dd, f"{pct(jump)} around the {e} release, from {pct(ddb)} below the high")

        # --- proposed: insider buying while beaten down ------------------------------------------
        ib = cd.insider_buys
        ddi = drawdown(adj, d, p["insider_dd_days"])
        if not ib.empty and ddi is not None and ddi >= p["insider_dd"]:
            w = ib[(ib["filed"] <= dd.isoformat()) &
                   (ib["date"] >= (dd - dt.timedelta(days=p["insider_window"])).isoformat())]
            if not w.empty:
                by = w.groupby("insider")["value"].sum()
                if len(by) >= p["insider_min_people"] or by.max() >= p["insider_min_usd"]:
                    S("proposed:insider_buying", PROPOSED,
                      "Open-market insider buys (>= {} people or >= {} by one) in {} days while >= {:.0%} "
                      "below the {}-day high".format(p["insider_min_people"], money(p["insider_min_usd"]),
                                                       p["insider_window"], p["insider_dd"], p["insider_dd_days"])).fire(
                        dd, "; ".join(f"{k}: {money(v)}" for k, v in by.sort_values(ascending=False).items()))

        # --- monthly snapshot ----------------------------------------------------------------------
        if last_month != (dd.year, dd.month):
            last_month = (dd.year, dd.month)
            monthly.append({"date": dd.isoformat(), "close": round(close, 4),
                            "market_cap": None if pd.isna(mc) else float(mc),
                            "dollar_vol_20d": None if pd.isna(r["dollar_vol_20d"]) else float(r["dollar_vol_20d"]),
                            "in_universe": in_u, "drawdown_1y": dd252,
                            "on": sorted(k for k, s in sig.items() if s.days and s.days[-1] == dd.isoformat())})

    # dated filing events (live events screen, proposed simplification, 13Ds)
    for e in cd.event_hits:
        if start.isoformat() <= e["date"] <= end.isoformat():
            S(e["signal"], e["kind"], {"info:13D_filed": "Schedule 13D filed on the company"}.get(
                e["signal"], "EDGAR filing matched " + e["query"])).fire(
                dt.date.fromisoformat(e["date"]), f"{e['form']} {e['url']}")

    summary = summarize(cd, sig, start, end)
    result = {"summary": summary, "signals": {k: vars(v) for k, v in sig.items()}, "monthly": monthly,
              "earnings_dates": [e.isoformat() for e in cd.earnings],
              "insider_buys": cd.insider_buys.to_dict("records") if not cd.insider_buys.empty else [],
              "event_hits": cd.event_hits, "not_replayable": NOT_REPLAYABLE, "params": p}
    if lookalikes:
        from .lookalikes import inflection_lookalikes
        fire = sig.get("proposed:quarterly_inflection")
        if fire and fire.days:
            try:
                result["lookalikes"] = {"quarterly_inflection": inflection_lookalikes(
                    cd, dt.date.fromisoformat(fire.days[0]), p)}
            except Exception as e:  # lookalikes are best effort; the case replay still stands
                log.exception("lookalikes failed: %s", e)
                result["lookalikes"] = {"error": str(e)}
    outdir = Path(out) if out else CASES / cd.ticker
    outdir.mkdir(parents=True, exist_ok=True)
    dump_json(result, outdir / "replay.json")
    (outdir / "replay.md").write_text(render_md(cd, result), encoding="utf-8")
    log.info("replay written to %s", outdir)
    return result


def summarize(cd: CaseData, sig: dict[str, Signal], start: dt.date, end: dt.date) -> dict:
    adj = cd.px["adj_close"]
    win = adj[(adj.index >= pd.Timestamp(start)) & (adj.index <= pd.Timestamp(end))]
    win = win[cd.px.loc[win.index, "close"] >= 0.01]       # sub-penny prints are not tradeable prices
    peak_day = win.idxmax() if not win.empty else None
    out = {"ticker": cd.ticker, "cik": cd.cik, "name": cd.name, "window": [start.isoformat(), end.isoformat()],
           "price_source": cd.px_source,
           "window_return": float(win.iloc[-1] / win.iloc[0] - 1) if len(win) > 1 else None,
           "window_low": [win.idxmin().date().isoformat(), float(cd.px.loc[win.idxmin(), "close"])] if len(win) else None,
           "window_peak": [peak_day.date().isoformat(), float(cd.px.loc[peak_day, "close"])] if peak_day is not None else None,
           "signals": {}}
    for k, s in sorted(sig.items(), key=lambda kv: (kv[1].days[0] if kv[1].days else "9999")):
        if not s.days:
            continue
        first = pd.Timestamp(s.days[0])
        pos = cd.px.index.searchsorted(first)
        nxt = cd.px.index[pos + 1] if pos + 1 < len(cd.px.index) else None
        entry = None
        if nxt is not None and pd.notna(cd.px.loc[nxt, "open"]) and cd.px.loc[nxt, "close"] > 0:
            entry = cd.px.loc[nxt, "open"] * cd.px.loc[nxt, "adj_close"] / cd.px.loc[nxt, "close"]
        to_end = win.iloc[-1] / entry - 1 if entry and len(win) else None
        out["signals"][k] = {
            "kind": s.kind, "first": s.days[0], "days_on": len(s.days),
            "episodes": episodes(s.days),
            "close_at_first": float(cd.px.loc[first, "close"]) if first in cd.px.index else None,
            "next_open": float(cd.px.loc[nxt, "open"]) if nxt is not None and pd.notna(cd.px.loc[nxt, "open"]) else None,
            "return_to_window_end": None if to_end is None else float(to_end),
            "forward": _fwd(cd.px, first), "note": s.notes.get(s.days[0], "")}
    return out


def render_md(cd: CaseData, res: dict) -> str:
    s = res["summary"]
    lines = [f"# Replay: {cd.name} ({cd.ticker}), {s['window'][0]} to {s['window'][1]}", "",
             "No price history was available (Yahoo, Massive and Tiingo), so only filing-based signals "
             "are shown." if not s.get("window_low") else "",
             f"Prices: {s['price_source']}. Window return {pct(s['window_return'])}; low "
             f"${s['window_low'][1]:.2f} on {s['window_low'][0]}; peak ${s['window_peak'][1]:.2f} on "
             f"{s['window_peak'][0]}." if s.get("window_low") else "", "",
             "Only facts filed by each day are used. 'live' = what the nightly scan does today; "
             "'proposed' = candidate rules not yet in the scan.", "",
             "| Signal | Kind | First on | Close | Next open | Next open to window end | 6m | 12m | Detail |",
             "|---|---|---|---|---|---|---|---|---|"]
    for k, v in s["signals"].items():
        lines.append(f"| {k} | {v['kind']} | {v['first']} | "
                     f"{'' if v['close_at_first'] is None else '$%.2f' % v['close_at_first']} | "
                     f"{'' if v['next_open'] is None else '$%.2f' % v['next_open']} | "
                     f"{pct(v['return_to_window_end'])} | {pct(v['forward']['6m'])} | {pct(v['forward']['12m'])} | "
                     f"{v['note'][:140]} |")
    lines += ["", "## Episodes", ""]
    for k, v in s["signals"].items():
        eps = ", ".join(a if a == b else f"{a} to {b}" for a, b in v["episodes"][:8])
        lines.append(f"- **{k}** ({v['days_on']} days): {eps}")
    lines += ["", "## Monthly state", "", "| Month | Close | Market cap | $ vol 20d | In universe | Below 1y high | On |",
              "|---|---|---|---|---|---|---|"]
    for m in res["monthly"]:
        lines.append(f"| {m['date'][:7]} | ${m['close']:.2f} | {money(m['market_cap'])} | {money(m['dollar_vol_20d'])} | "
                     f"{'yes' if m['in_universe'] else 'no'} | {pct(m['drawdown_1y'])} | {', '.join(m['on'])} |")
    if res["insider_buys"]:
        lines += ["", "## Open-market insider purchases (Form 4)", "", "| Trade | Filed | Insider | Role | Shares | Price | Value |",
                  "|---|---|---|---|---|---|---|"]
        for b in res["insider_buys"]:
            lines.append(f"| {b['date']} | {b['filed']} | {b['insider']} | {b['role']} | {b['shares']:,.0f} | "
                         f"${b['price']:.2f} | {money(b['value'])} |")
    if res.get("lookalikes", {}).get("quarterly_inflection"):
        lk = res["lookalikes"]["quarterly_inflection"]
        lines += ["", "## Lookalikes: everything the inflection rule flagged on the same day", "",
                  lk.get("text", "")]
    lines += ["", "## Not replayable", ""] + [f"- {k}: {v}" for k, v in res["not_replayable"].items()]
    return "\n".join(x for x in lines if x is not None) + "\n"
