"""Deal book: every hard-fair-value deal the events screen has seen (merger targets, tenders,
liquidations), re-priced each night until it resolves. Stored in ledger/deals.json, which the
nightly scan commits, so the scorecard can report realised returns on resolved deals including
breaks: the review's test for whether the special-situations edge is real.

Entry is the next session's open after the deal is first seen, the same rule the tracker uses.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable

from ..util import LEDGER, dump_json, load_json
from .terms import Terms, deal_value, economics

KIND = {"merger_agreement": "merger", "odd_lot_tender": "tender", "dutch_tender": "tender",
        "third_party_tender": "tender", "liquidation": "liquidation"}
MISSING_RUNS_TO_RESOLVE = 5      # nights without a price before a deal counts as delisted


def path() -> Path:
    return LEDGER / "deals.json"


def load(p: Path | None = None) -> dict:
    return load_json(p or path(), {})


def save(book: dict, p: Path | None = None) -> None:
    (p or path()).parent.mkdir(parents=True, exist_ok=True)
    dump_json(book, p or path())


def key(sub: str, ticker: str) -> str:
    return f"{KIND.get(sub, sub)}-{ticker}"


def _merge_terms(old: dict, new: dict) -> dict:
    """Newer filings win where they state a term; amended prices replace old ones."""
    out = dict(old)
    for k, v in new.items():
        if v not in (None, [], False, ""):
            out[k] = v
    return out


def upsert(book: dict, *, sub: str, ticker: str, cik, name: str, tm: Terms, filing: dict, asof: dt.date,
           acq_ticker: str | None = None, unaffected: float | None = None, r: float | None = None) -> dict:
    k = key(sub, ticker)
    d = book.get(k)
    if d is None or d.get("status") == "resolved" and d.get("resolved", {}).get("date", "") < filing.get("file_date", ""):
        if d is not None:   # a new deal for a name whose earlier deal resolved: keep the old one under a dated key
            book[f"{k}-{d['first_seen']}"] = d
        d = book[k] = {"ticker": ticker, "cik": cik, "name": name, "kind": KIND.get(sub, sub), "sub": sub,
                       "first_seen": asof.isoformat(), "status": "open", "filings": [], "terms": {},
                       "acq_ticker": acq_ticker, "unaffected": unaffected, "r": r, "missing_runs": 0}
    if filing.get("adsh") and filing["adsh"] not in {f.get("adsh") for f in d["filings"]}:
        d["filings"].append(filing)
        d["filings"] = sorted(d["filings"], key=lambda f: f.get("file_date", ""))[-12:]
    if not d["filings"] or filing.get("file_date", "") >= d["filings"][-1].get("file_date", ""):
        d["terms"] = _merge_terms(d["terms"], tm.to_dict())
    else:
        d["terms"] = _merge_terms(tm.to_dict(), d["terms"])
    d["acq_ticker"] = d.get("acq_ticker") or acq_ticker
    if d.get("unaffected") is None and unaffected:
        d["unaffected"] = unaffected
    return d


def signal(book: dict, sub: str, ticker: str, status: str, file_date: str) -> None:
    """A completion or termination filing for a deal in the book."""
    d = book.get(key(sub, ticker))
    if d is None or d.get("status") != "open":
        return
    d["signal"] = {"status": status, "file_date": file_date}


def terms_of(d: dict) -> Terms:
    t = d.get("terms", {})
    allowed = Terms.__dataclass_fields__
    return Terms(**{k: v for k, v in t.items() if k in allowed})


def _launched(d: dict) -> str:
    return (d.get("filings") or [{}])[0].get("file_date") or d["first_seen"]


def _resolve(d: dict, when: str, exit_px: float | None, outcome: str, note: str = "") -> None:
    d["status"] = "resolved"
    res = {"date": when, "exit": exit_px, "outcome": outcome}
    if note:
        res["note"] = note
    entry, e_date = d.get("entry"), d.get("entry_date")
    if entry and exit_px and e_date:
        days = max((dt.date.fromisoformat(when) - dt.date.fromisoformat(e_date)).days, 1)
        ret = exit_px / entry - 1
        res.update({"ret": ret, "days": days, "tbill": (d.get("r") or 0.04) * days / 365})
    d["resolved"] = res


def reprice(book: dict, asof: dt.date, close: Callable[[str], float | None],
            next_open: Callable[[str, str], tuple[str, float] | None], r: float) -> None:
    """Nightly update of every open deal: entry fill, price, economics, resolution."""
    for d in book.values():
        if d.get("status") != "open":
            continue
        t = d["ticker"]
        if not d.get("entry"):
            nx = next_open(t, d["first_seen"])
            if nx:
                d["entry_date"], d["entry"] = nx[0], nx[1]
        px = close(t)
        tm = terms_of(d)
        acq_px = close(d["acq_ticker"]) if d.get("acq_ticker") else None
        if px:
            d["missing_runs"] = 0
            d["last_close"], d["last_date"] = px, asof.isoformat()
            if d.get("entry"):
                d["low_since_entry"] = min(px, d.get("low_since_entry", px))
            d["econ"] = {k: v for k, v in economics(tm, px, asof, d.get("unaffected"), acq_px, r).items() if v is not None}
        else:
            d["missing_runs"] = d.get("missing_runs", 0) + 1
        sig = d.get("signal")
        v = deal_value(tm, acq_px)
        if sig and sig["status"] == "completed":
            cash_only = tm.cash and not tm.ratio
            _resolve(d, sig["file_date"], tm.cash if cash_only else d.get("last_close"), "completed",
                     "exit at the cash consideration" if cash_only else "exit at the last close")
        elif sig and sig["status"] == "terminated":
            if px and asof.isoformat() > sig["file_date"]:
                _resolve(d, asof.isoformat(), px, "broken", "exit at the first close after the termination filing")
        elif d["kind"] == "tender" and asof > dt.date.fromisoformat(
                tm.expires or (dt.date.fromisoformat(_launched(d)) + dt.timedelta(days=35)).isoformat()) + dt.timedelta(days=10):
            final = tm.cash if tm.status == "completed" else None
            if tm.odd_lot and final:
                _resolve(d, asof.isoformat(), final, "tendered", "odd-lot holder paid the final price in full")
            else:
                _resolve(d, asof.isoformat(), d.get("last_close"), "expired",
                         "exit at the close after expiry (proration not modelled)")
        elif d["missing_runs"] >= MISSING_RUNS_TO_RESOLVE:
            last = d.get("last_close")
            done = bool(v and last and last >= 0.97 * v)
            _resolve(d, d.get("last_date") or asof.isoformat(), v if done and tm.cash and not tm.ratio else last,
                     "completed" if done else "delisted",
                     "no price for 5 runs" + ("; exit at the cash consideration" if done and tm.cash and not tm.ratio else ""))


def realised(book: dict, kinds: tuple[str, ...] = ("merger", "tender")) -> dict:
    """Realised results of resolved deals: count, breaks, mean return, time-weighted annualised
    return and the T-bill return over the same days."""
    rs = [d["resolved"] for d in book.values()
          if d.get("status") == "resolved" and d.get("kind") in kinds and "ret" in d.get("resolved", {})]
    if not rs:
        return {"n": 0, "open": sum(1 for d in book.values() if d.get("status") == "open")}
    days = sum(x["days"] for x in rs)
    return {"n": len(rs), "breaks": sum(1 for x in rs if x["outcome"] == "broken"),
            "losses": sum(1 for x in rs if x["ret"] < 0),
            "mean_ret": sum(x["ret"] for x in rs) / len(rs),
            "ann_time_weighted": sum(x["ret"] for x in rs) / days * 365,
            "tbill_ann": sum(x["tbill"] for x in rs) / days * 365,
            "open": sum(1 for d in book.values() if d.get("status") == "open")}
