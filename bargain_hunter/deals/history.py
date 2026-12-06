"""Merger deal history from EDGAR alone, for the break-risk test (research/studies/break_model_PREREG.md).

For each target-side merger announcement: terms and risk features from the 8-K, the outcome
from the target's later filings, and prices from its merger proxy or offer documents.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import re
from pathlib import Path

from ..data.http import Http
from ..data.sec import SEC
from ..screens.events import deal_texts
from ..util import log
from . import terms as T

CLOSE_FORMS = {"25-NSE", "25", "15-12B", "15-12G", "15-15D", "15F-12B", "15F-12G"}
PROXY_FORMS = ["DEFM14A", "PREM14A", "DEFM14C", "PREM14C", "SC 14D9", "SC TO-T", "SC 13E3", "DEFA14A", "S-4", "424B3"]
TERM_RE = T.TERMINATED_RE
SUPERIOR_RE = re.compile(r"Superior (?:Company )?Proposal|superior proposal", re.I)


def announcements(sec: SEC, start: dt.date, end: dt.date, pages: int = 3) -> list[dict]:
    """New merger agreements announced by the target itself, one per target."""
    out: dict[str, dict] = {}
    d0 = start
    while d0 <= end:
        d1 = min(d0 + dt.timedelta(days=6), end)
        hits = sorted(sec.search('"Agreement and Plan of Merger"', ["8-K"], d0, d1, max_pages=pages), key=lambda h: h.file_date)
        seen = set()
        for h in hits:
            if h.adsh in seen or not h.cik or h.cik in out:
                continue
            if h.items and not any(str(i).startswith("1.01") for i in h.items):
                continue                        # new agreements are Item 1.01; skip completions and the rest
            seen.add(h.adsh)
            try:
                texts, n = deal_texts(sec, h, max_docs=2, include_hit=False)
            except Exception as e:
                log.debug("texts %s: %s", h.url, e)
                continue
            if not texts:
                continue
            tm = T.parse_merger(texts, h.name, n)
            if tm.status != "announced" or tm.role != "target" or (tm.cash is None and tm.ratio is None):
                continue
            out[h.cik] = {"cik": h.cik, "name": h.name, "adsh": h.adsh, "file_date": h.file_date, "url": h.url,
                          "tickers": tm.trading_symbols or h.tickers, "terms": tm.to_dict(),
                          "features": T.deal_features(texts, h.name, n)}
        log.info("history: %s..%s, %d announcements", d0, d1, len(out))
        d0 = d1 + dt.timedelta(days=1)
    return list(out.values())


def outcome(sec: SEC, cik: str, file_date: str, asof: dt.date) -> dict:
    """closed | topped | broken | broken_silent | pending, from the target's own later filings."""
    start = dt.date.fromisoformat(file_date)
    df = sec.all_filings(int(cik), since=start)
    if df.empty:
        return {"label": "unknown", "why": "no filings"}
    df = df[df["filingDate"] > file_date]
    items = df["items"].fillna("") if "items" in df else ""
    closing = df[(df["form"].isin(CLOSE_FORMS)) | ((df["form"] == "8-K") & items.str.contains("5.01", regex=False))]
    close_date = closing["filingDate"].min() if len(closing) else None
    terms_8k = df[(df["form"] == "8-K") & items.str.contains("1.02", regex=False)
                  & ~items.str.contains("2.01|5.01")]   # a closing 8-K also ends credit agreements
    if close_date:
        # a termination filed within days of the closing is the closing itself ending credit
        # agreements (TeamHealth, Feb 2017), not a broken deal
        cutoff = (dt.date.fromisoformat(close_date) - dt.timedelta(days=5)).isoformat()
        terms_8k = terms_8k[terms_8k["filingDate"] < cutoff]
    for _, r in terms_8k.iterrows():
        try:
            txt = T._flat(sec.filing_text(r["url"], 60_000))
        except Exception:
            continue
        if TERM_RE.search(txt):
            label = "topped" if SUPERIOR_RE.search(txt) and close_date else "broken"
            return {"label": label, "date": r["filingDate"], "close_date": close_date, "evidence": r["url"]}
    if close_date:
        return {"label": "closed", "date": close_date, "days": (dt.date.fromisoformat(close_date) - start).days,
                "evidence": closing["url"].iloc[0]}
    last = df["filingDate"].max() if len(df) else None
    periodic = df[df["form"].isin(["10-K", "10-Q"])]
    if len(periodic) and (dt.date.fromisoformat(periodic["filingDate"].max()) - start).days > 540:
        # no termination filing found: an unparsed break, or the filer was really the acquirer
        return {"label": "unclear", "date": periodic["filingDate"].max(), "why": "still filing 18 months later"}
    if (asof - start).days < 540:
        return {"label": "pending", "last_filing": last}
    return {"label": "unknown", "last_filing": last}


def proxy_prices(sec: SEC, cik: str, file_date: str, deal_value: float | None = None) -> dict:
    start = dt.date.fromisoformat(file_date)
    hits = sec.search('"practicable"', PROXY_FORMS, start, start + dt.timedelta(days=270), max_pages=1,
                      cik_filter=[int(cik)])
    hits += sec.search('"last trading day"', PROXY_FORMS, start, start + dt.timedelta(days=270), max_pages=1,
                       cik_filter=[int(cik)])
    best: dict = {}
    for h in sorted({h.url: h for h in hits}.values(), key=lambda h: h.file_date):
        try:
            p = T.proxy_prices(sec.filing_text(h.url, 400_000), deal_value)
        except Exception as e:
            log.debug("proxy %s: %s", h.url, e)
            continue
        ok_u = p.get("unaffected_date") and abs((dt.date.fromisoformat(p["unaffected_date"]) - start).days) <= 15
        if ok_u and "unaffected" not in best:
            best.update({"unaffected": p["unaffected"], "unaffected_date": p["unaffected_date"]})
        if p.get("latest_date") and p["latest_date"] > file_date and "latest" not in best:
            best.update({"latest": p["latest"], "latest_date": p["latest_date"]})
        if "proxy_date" not in best and h.form.startswith(("DEFM14", "SC TO-T", "SC 14D9", "PREM14")):
            best.update({"proxy_date": h.file_date, "proxy_form": h.form, "proxy_url": h.url})
        if "unaffected" in best and "latest" in best and "proxy_date" in best:
            break
    return best


def run(start: dt.date, end: dt.date, out_path: Path, ua: str, asof: dt.date | None = None,
        relabel: Path | None = None) -> int:
    """Collect announcements (or reuse a file of them with `relabel`), then label outcomes and prices."""
    sec = SEC(Http(ua))
    asof = asof or dt.date.today()
    if relabel:
        deals = [json.loads(line) for line in gzip.open(relabel, "rt")]
    else:
        deals = announcements(sec, start, end)
    log.info("history: %d announcements %s..%s; labelling", len(deals), start, end)
    with gzip.open(out_path, "wt") as f:
        for i, d in enumerate(deals):
            try:
                d["outcome"] = outcome(sec, d["cik"], d["file_date"], asof)
            except Exception as e:
                d["outcome"] = {"label": "error", "why": str(e)[:200]}
            try:
                d["prices"] = proxy_prices(sec, d["cik"], d["file_date"], d["terms"].get("cash"))
            except Exception as e:
                d["prices"] = {"error": str(e)[:200]}
            f.write(json.dumps(d, default=str) + "\n")
            if i % 20 == 0:
                log.info("history: %d/%d labelled", i, len(deals))
    log.info("history: wrote %s", out_path)
    return len(deals)
