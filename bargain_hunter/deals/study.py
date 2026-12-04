"""Historical study of hard-fair-value deals: what would buying every merger target (and every
issuer tender with odd-lot priority) at the next open after the filing have earned, by spread
bucket and size, against T-bills? Uses the same parser and economics as the live deal book, so it
also measures the parser. Runs in GitHub Actions (EDGAR and price hosts), writes one JSON file.

Known biases, stated in the report: deal value for stock deals uses the acquirer's price at entry;
dividends are ignored; an exit is the cash consideration when a cash deal completes, otherwise the
last close; a target that stops trading below 97% of the deal value counts as 'delisted' (not a
completion); targets whose ticker cannot be read from the filing are missed.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd

from ..data.http import Http
from ..data.sec import SEC
from ..replay import prices as P
from ..screens.events import deal_texts
from ..util import log
from . import terms as T

SEARCH = {
    "merger_agreement": ('"Agreement and Plan of Merger"', ["8-K"]),
    "odd_lot_tender": ('"odd lot"', ["SC TO-I"]),
    "dutch_tender": ('"modified Dutch auction"', ["SC TO-I"]),
}


def _fetch(http: Http, ticker: str, start: dt.date, end: dt.date) -> tuple[pd.DataFrame, str]:
    df = P.yahoo(ticker, start, end)
    if len(df) > 5 and df.index[0].date() <= start + dt.timedelta(days=12):
        return df, "yahoo"
    key = os.environ.get("MASSIVE_API_KEY")
    if key and start > dt.date.today() - dt.timedelta(days=2 * 365 - 5):
        m = P.massive(http, key, ticker, start, end)
        if len(m):
            return m, "massive"
    key = os.environ.get("TIINGO_API_KEY")
    if key:
        t = P.tiingo(http, key, ticker, start, end)
        if len(t):
            return t, "tiingo"
    return df, "yahoo" if len(df) else "none"


def _cut_at_gap(df: pd.DataFrame, after: pd.Timestamp, max_gap_days: int = 10) -> pd.DataFrame:
    """A reused ticker shows up as a gap followed by another company's prices: keep the first run."""
    post = df[df.index > after]
    if len(post) < 2:
        return df
    gaps = post.index.to_series().diff().dt.days
    big = gaps[gaps > max_gap_days]
    return df[df.index < big.index[0]] if len(big) else df


def collect(sec: SEC, start: dt.date, end: dt.date, step_days: int = 7, pages: int = 3) -> list[dict]:
    deals: dict[str, dict] = {}
    d0 = start
    while d0 <= end:
        d1 = min(d0 + dt.timedelta(days=step_days - 1), end)
        for sub, (q, forms) in SEARCH.items():
            hits = sorted(sec.search(q, forms, d0, d1, max_pages=pages), key=lambda h: h.file_date)
            seen = set()
            for h in hits:
                if h.adsh in seen:
                    continue
                seen.add(h.adsh)
                try:
                    texts, n = deal_texts(sec, h)
                except Exception as e:
                    log.debug("texts %s: %s", h.url, e)
                    continue
                if not texts:
                    continue
                tm = T.parse(sub, texts, h.name, n)
                if tm.status != "announced":
                    continue
                own = (tm.trading_symbols[0] if tm.trading_symbols else None) or (h.tickers[0] if h.tickers else None)
                acq = None
                if sub == "merger_agreement":
                    others = [t for t in tm.counter_tickers if t != own]
                    if tm.role == "acquirer":
                        own, acq = (others[0] if others else None), own
                    else:
                        acq = others[0] if others else None
                    if tm.cash is None and tm.ratio is None:
                        continue
                elif tm.price_low is None and tm.cash is None:
                    continue
                if not own:
                    continue
                k = f"{'merger' if sub == 'merger_agreement' else 'tender'}-{own}"
                if k in deals:
                    continue
                deals[k] = {"key": k, "sub": sub, "ticker": own, "acq_ticker": acq, "cik": h.cik, "name": h.name,
                            "file_date": h.file_date, "url": h.url, "terms": tm.to_dict()}
        log.info("study: %s..%s, %d deals so far", d0, d1, len(deals))
        d0 = d1 + dt.timedelta(days=1)
    return list(deals.values())


def _final_tender_price(sec: SEC, cik: str, after: str, until: dt.date) -> float | None:
    hits = sec.search('"final results"', ["SC TO-I/A"], dt.date.fromisoformat(after), until, max_pages=1,
                      cik_filter=[int(cik)])
    for h in sorted(hits, key=lambda h: h.file_date):
        texts, n = deal_texts(sec, h)
        tm = T.parse("dutch_tender", texts, h.name, n)
        if tm.status == "completed" and tm.cash:
            return tm.cash
    return None


def outcome(http: Http, sec: SEC, d: dict, asof: dt.date, r: float = 0.043) -> dict:
    fd = pd.Timestamp(d["file_date"])
    start = fd.date() - dt.timedelta(days=20)
    df, src = _fetch(http, d["ticker"], start, asof)
    out = {"price_source": src}
    if df is None or len(df) < 3:
        out["result"] = "no_prices"
        return out
    df = _cut_at_gap(df, fd)
    pre, post = df[df.index < fd], df[df.index > fd]
    if post.empty:
        out["result"] = "no_prices_after"
        return out
    entry_date = post.index[0]
    entry = float(post["open"].iloc[0]) if post["open"].iloc[0] == post["open"].iloc[0] else float(post["close"].iloc[0])
    tm = T.Terms(**{k: v for k, v in d["terms"].items() if k in T.Terms.__dataclass_fields__})
    acq_px = None
    if tm.ratio and d.get("acq_ticker"):
        a, _ = _fetch(http, d["acq_ticker"], entry_date.date() - dt.timedelta(days=7), entry_date.date() + dt.timedelta(days=7))
        a = a[a.index <= entry_date]
        acq_px = float(a["close"].iloc[-1]) if len(a) else None
    v = T.deal_value(tm, acq_px)
    unaffected = float(pre["close"].iloc[-5]) if len(pre) >= 5 else None
    econ = T.economics(tm, entry, entry_date.date(), unaffected, acq_px, r)
    last_date, last = post.index[-1], float(post["close"].iloc[-1])
    ended = last_date.date() < asof - dt.timedelta(days=10)
    out.update({"entry_date": entry_date.date().isoformat(), "entry": entry, "deal_value": v,
                "unaffected": unaffected, "last_date": last_date.date().isoformat(), "last": last,
                **{f"e_{k}": x for k, x in econ.items() if k in ("spread", "days", "ann_return", "implied_p_complete",
                                                                  "downside", "days_assumed")}})
    if not v or not entry:
        out["result"] = "no_deal_value"
        return out
    if not 0.5 <= v / entry <= 2.0:
        out["result"] = "value_mismatch"     # parser or ticker error; excluded from returns
        return out
    if d["sub"] != "merger_agreement":
        if not tm.odd_lot:
            out["result"] = "dutch_no_odd_lot"
            return out
        final = _final_tender_price(sec, d["cik"], d["file_date"], asof)
        pay = dt.date.fromisoformat(tm.expires) + dt.timedelta(days=4) if tm.expires else entry_date.date() + dt.timedelta(days=35)
        if final is None:
            out["result"] = "no_final_price"
            return out
        exit_px, exit_date, res = final, pd.Timestamp(pay), "tendered"
    elif ended:
        cash_only = tm.cash and not tm.ratio
        if last >= 0.97 * v:
            exit_px, res = (v if cash_only else last), "completed"
        else:
            exit_px, res = last, "delisted_below_value"
        exit_date = last_date
    else:
        mid = (unaffected + 0.4 * (v - unaffected)) if unaffected and v > unaffected else entry * 0.85
        exit_px, exit_date = last, last_date
        res = "broken_still_trading" if (last < mid and (asof - fd.date()).days > 45) else "open"
    days = max((exit_date - entry_date).days, 1)
    ret = exit_px / entry - 1
    out.update({"result": res, "exit": exit_px, "exit_date": exit_date.date().isoformat(), "days": days, "ret": ret,
                "tbill": r * days / 365, "ann": (1 + ret) ** (365 / max(days, 14)) - 1 if ret > -1 else None})
    return out


def run(start: dt.date, end: dt.date, out_path: Path, ua: str, asof: dt.date | None = None) -> dict:
    http = Http(ua)
    sec = SEC(http)
    asof = asof or dt.date.today()
    deals = collect(sec, start, end)
    log.info("study: %d deals collected, pricing", len(deals))
    for i, d in enumerate(deals):
        try:
            d.update(outcome(http, sec, d, asof))
        except Exception as e:
            log.warning("outcome %s: %s", d["key"], e)
            d["result"] = f"error: {e}"
        if i % 25 == 0:
            log.info("study: priced %d/%d", i, len(deals))
    out = {"start": start.isoformat(), "end": end.isoformat(), "asof": asof.isoformat(), "deals": deals}
    out_path.write_text(json.dumps(out, default=str))
    log.info("study: wrote %s", out_path)
    return out
