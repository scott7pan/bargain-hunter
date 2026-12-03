"""Live probe of every data source. Writes ledger/smoke.json so the result can
be read back from the repo (GitHub Actions is the only place with full network)."""
from __future__ import annotations

import datetime as dt
import time
import traceback
from typing import Any, Callable

from ..config import Config
from ..data import markets, options, prices
from ..data.http import Http
from ..data.sec import SEC, quarter_end_frames
from ..util import LEDGER, dump_json, last_trading_day, log


def _probe(name: str, fn: Callable[[], Any], results: dict) -> None:
    t0 = time.time()
    try:
        info = fn()
        results[name] = {"ok": True, "seconds": round(time.time() - t0, 1), **(info or {})}
    except Exception as e:
        results[name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:400],
                         "trace": traceback.format_exc()[-800:]}
    log.info("smoke %-22s %s", name, "OK" if results[name]["ok"] else results[name]["error"])


def run(cfg: Config) -> dict:
    http = Http(cfg.sec_user_agent)
    sec = SEC(http)
    asof = last_trading_day()
    res: dict[str, Any] = {"asof": asof.isoformat(), "utc": dt.datetime.now(dt.timezone.utc).isoformat()}

    _probe("sec_tickers", lambda: {"rows": len(t := sec.tickers()),
                                   "exchanges": t["exchange"].value_counts().head(6).to_dict()}, res)
    _probe("sec_frame_annual", lambda: {"rows": len(f := sec.frame("Revenues", f"CY{asof.year - 1}")),
                                        "cols": list(f.columns)}, res)
    q = quarter_end_frames(asof, 1)[0]
    _probe("sec_frame_instant", lambda: {"frame": q, "rows": len(sec.frame("CommonStockSharesOutstanding", q, "shares"))}, res)
    _probe("sec_frame_nav", lambda: {"rows": len(sec.frame("NetAssetValuePerShare", q, "USD-per-shares"))}, res)
    _probe("sec_frame_trust", lambda: {"rows": len(sec.frame("AssetsHeldInTrustNoncurrent", q))}, res)
    _probe("sec_submissions", lambda: {"recent": len(sec.recent_filings(320193)),
                                       "earnings_dates": [d.isoformat() for d in sec.earnings_dates(320193)[-4:]]}, res)
    _probe("sec_companyfacts", lambda: {"annual_rows": len(sec.annual_table(320193))}, res)
    _probe("sec_search", lambda: {"hits": len(h := sec.search('"odd lot"', ["SC TO-I"], asof - dt.timedelta(days=60), asof)),
                                  "sample": h[0].__dict__ if h else None}, res)

    def cboe():
        ch = options.cboe_chain(http, "AAPL", asof)
        if ch is None:
            raise RuntimeError("no chain")
        s = options.summarize(ch, 0.04)
        return {"contracts": len(ch.df), "spot": ch.spot, "iv30": s.get("iv30"), "skew": s.get("skew25_30d"),
                "meta": ch.meta}
    _probe("cboe_chain", cboe, res)
    _probe("cboe_spx", lambda: {"contracts": len((options.cboe_chain(http, "_SPX", asof) or options.Chain("x", 1, asof, __import__("pandas").DataFrame())).df)}, res)
    _probe("yf_chain", lambda: {"contracts": len((options.yf_chain("MSFT", asof, 2) or options.Chain("x", 1, asof, __import__("pandas").DataFrame())).df)}, res)
    _probe("yf_history", lambda: {"rows": len(prices.yf_history(["SPY", "BRK-B"], period="5d"))}, res)
    _probe("risk_free", lambda: {"rate": prices.risk_free_rate(-1)}, res)
    if cfg.massive_key:
        _probe("massive_grouped", lambda: {"rows": len(prices.massive_grouped(http, cfg.massive_key, asof))}, res)
    else:
        res["massive_grouped"] = {"ok": None, "note": "MASSIVE_API_KEY not set (yfinance fallback used)"}
    _probe("cftc_cot", lambda: {"rows": len(c := markets.cot(http, ["067651"], asof - dt.timedelta(days=60))),
                                "cols": list(c.columns)[:12]}, res)
    _probe("futures_term", lambda: {"contracts": markets.term_structure("CL", "NYM", asof).to_dict("records")}, res)
    _probe("kalshi", lambda: {"markets": len(k := markets.kalshi_markets(http, "KXINX")),
                              "sample": k.head(2).to_dict("records")}, res)
    _probe("cefconnect", lambda: {"rows": len(c := markets.cef_discounts(http)), "cols": list(c.columns)[:12]}, res)
    _probe("insider_overlay", lambda: {"tickers": len(__import__("bargain_hunter.pipeline.run", fromlist=["x"])
                                                      .insider_scores(http, asof))}, res)
    # --- smart money / idea flow ---------------------------------------------------
    from ..data import feeds
    from ..screens.smart_money import load_watchlist
    wl = load_watchlist()
    def substack():
        from ..data.http import BROWSER_UA
        import requests
        r = requests.get(f"https://substack.com/api/v1/user/{(wl.get('substack') or {}).get('handle', '')}"
                         "/public_profile", headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
                         timeout=30)
        info = {"status": r.status_code, "snippet": r.text[:200]}
        try:
            info["n_subscriptions"] = len(r.json().get("subscriptions") or [])
        except ValueError:
            pass
        info["extra_feeds"] = {u: len(feeds.fetch_feed(http, u, u))
                               for u in (wl.get("substack") or {}).get("extra_feeds") or []}
        return info
    _probe("substack_profile", substack, res)

    def short_feeds():
        st = {}
        for s in wl.get("short_sellers") or []:
            if not s.get("feed"):
                continue
            items = feeds.fetch_feed(http, s["feed"], s["name"])
            st[s["name"]] = {"items": len(items), "latest": str(max((i.published for i in items if i.published),
                                                                    default=None))}
        return {"feeds": st}
    _probe("short_seller_feeds", short_feeds, res)
    _probe("activist_13d_search", lambda: {"hits": len(h := sec.search('"Starboard Value"', [
        "SCHEDULE 13D", "SCHEDULE 13D/A", "SC 13D", "SC 13D/A"], asof - dt.timedelta(days=60), asof)),
        "sample": h[0].__dict__ if h else None}, res)

    def thirteenf():
        hits = sec.search('"Baupost Group"', ["13F-HR"], asof - dt.timedelta(days=150), asof)
        if not hits:
            raise RuntimeError("no 13F hits")
        cik = int(hits[0].cik)
        fl = sec.latest_13f(cik, 2)
        h = sec.thirteenf_holdings(cik, fl[0]["accessionNumber"]) if fl else None
        return {"cik": cik, "filings": fl, "positions": 0 if h is None else len(h),
                "top": [] if h is None or h.empty else h.nlargest(3, "value")[["issuer", "cusip"]].to_dict("records")}
    _probe("fund_13f", thirteenf, res)
    _probe("openfigi", lambda: {"map": markets.openfigi_tickers(http, ["037833100"])}, res)   # Apple CUSIP
    _probe("finra_short_interest", lambda: {"rows": markets.finra_short_interest("AAPL", 2),
                                            "debug": markets.FINRA_DEBUG[-2:]}, res)
    # --- growth track --------------------------------------------------------------
    from ..data import estimates
    _probe("yf_estimates", lambda: {"NVDA": estimates.yf_estimates("NVDA")}, res)
    _probe("sec_quarterly", lambda: {"rows": len(q := sec.quarterly(asof, 8)),
                                     "periods": sorted(q["period"].unique().tolist()) if len(q) else []}, res)
    _probe("sec_rpo", lambda: {"rows": len(sec.rpo(asof))}, res)
    dump_json(res, LEDGER / "smoke.json")
    return res
