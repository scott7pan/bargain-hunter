"""Smaller market-data sources: CFTC Commitments of Traders, futures term
structure (Yahoo contract months), Kalshi markets, closed-end fund discounts."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd

from ..util import fnum, log
from .http import BROWSER_UA, Http, HttpError

# --- CFTC COT (legacy, futures only) ------------------------------------------------
COT_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"


def cot(http: Http, codes: list[str], since: dt.date) -> pd.DataFrame:
    codes_sql = ",".join(f"'{c}'" for c in codes)
    params = {
        "$where": f"cftc_contract_market_code in ({codes_sql}) AND "
                  f"report_date_as_yyyy_mm_dd >= '{since.isoformat()}T00:00:00'",
        "$limit": 50000, "$order": "report_date_as_yyyy_mm_dd",
        "$select": "report_date_as_yyyy_mm_dd,cftc_contract_market_code,market_and_exchange_names,"
                   "open_interest_all,comm_positions_long_all,comm_positions_short_all,"
                   "noncomm_positions_long_all,noncomm_positions_short_all",
    }
    rows = http.get_json(COT_URL, params, ttl=12 * 3600) or []
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    for c in df.columns:
        if c.endswith("_all"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["report_date_as_yyyy_mm_dd"]).dt.date
    df["comm_net"] = df["comm_positions_long_all"] - df["comm_positions_short_all"]
    df["spec_net"] = df["noncomm_positions_long_all"] - df["noncomm_positions_short_all"]
    df["comm_net_pct_oi"] = df["comm_net"] / df["open_interest_all"]
    return df


# --- Futures term structure from Yahoo contract-month tickers -------------------------
MONTH_CODES = "FGHJKMNQUVXZ"
LISTED = {  # actively traded contract months per root
    "CL": "FGHJKMNQUVXZ", "NG": "FGHJKMNQUVXZ", "GC": "GJMQVZ", "SI": "HKNUZ", "HG": "HKNUZ",
    "ZC": "HKNUZ", "ZS": "FHKNQUX", "ZW": "HKNUZ", "KC": "HKNUZ", "SB": "HKNV", "CC": "HKNUZ",
    "LE": "GJMQVZ", "HE": "GJKMNQVZ",
}


def contract_tickers(root: str, suffix: str, today: dt.date, n: int = 6) -> list[tuple[str, dt.date]]:
    months = LISTED.get(root, MONTH_CODES)
    out, y, m = [], today.year, today.month
    while len(out) < n:
        code = MONTH_CODES[m - 1]
        if code in months:
            approx_expiry = dt.date(y, m, 15)
            if approx_expiry > today + dt.timedelta(days=20):   # skip contracts about to roll
                out.append((f"{root}{code}{str(y)[2:]}.{suffix}", approx_expiry))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def term_structure(root: str, suffix: str, today: dt.date) -> pd.DataFrame:
    import yfinance as yf
    cts = contract_tickers(root, suffix, today)
    try:
        px = yf.download([t for t, _ in cts], period="10d", interval="1d",
                         auto_adjust=False, progress=False, group_by="ticker")
    except Exception as e:
        log.warning("futures %s download failed: %s", root, e)
        return pd.DataFrame()
    rows = []
    for t, exp in cts:
        try:
            s = px[t]["Close"].dropna() if isinstance(px.columns, pd.MultiIndex) else px["Close"].dropna()
        except KeyError:
            continue
        if not s.empty:
            rows.append({"contract": t, "approx_expiry": exp, "price": float(s.iloc[-1])})
    return pd.DataFrame(rows)


def roll_yield(ts: pd.DataFrame) -> float | None:
    """Annualised front-to-second carry: + = backwardation (longs earn roll)."""
    if len(ts) < 2:
        return None
    f1, f2 = ts.iloc[0], ts.iloc[1]
    years = max((f2["approx_expiry"] - f1["approx_expiry"]).days, 20) / 365
    if f1["price"] <= 0 or f2["price"] <= 0:
        return None
    return (f1["price"] / f2["price"] - 1) / years


# --- Kalshi -------------------------------------------------------------------------
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"


def kalshi_markets(http: Http, series: str, status: str = "open") -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    cursor = None
    for _ in range(10):
        params = {"series_ticker": series, "status": status, "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        try:
            j = http.get_json(f"{KALSHI}/markets", params, ttl=1800)
        except HttpError as e:
            log.warning("kalshi %s: %s", series, e)
            break
        for m in (j or {}).get("markets", []):
            rows.append({
                "ticker": m.get("ticker"), "event": m.get("event_ticker"), "title": m.get("title"),
                "strike_type": m.get("strike_type"), "floor": fnum(m.get("floor_strike")),
                "cap": fnum(m.get("cap_strike")),
                "yes_bid": fnum(m.get("yes_bid_dollars")), "yes_ask": fnum(m.get("yes_ask_dollars")),
                "close_time": m.get("close_time"), "volume": fnum(m.get("volume_fp")),
                "open_interest": fnum(m.get("open_interest_fp")),
            })
        cursor = (j or {}).get("cursor")
        if not cursor:
            break
    return pd.DataFrame(rows)


# --- Closed-end funds (CEFConnect, best effort) ---------------------------------------
CEF_URL = "https://www.cefconnect.com/api/v3/DailyPricing"
CEF_PROPS = ("Ticker,Name,CategoryName,Price,NAV,Discount,DiscountAvg52Wk,DiscountZScore1Y,"
             "DistributionRateNAV,LastUpdated")


def cef_discounts(http: Http) -> pd.DataFrame:
    try:
        j = http.get_json(CEF_URL, {"props": CEF_PROPS}, ttl=12 * 3600,
                          headers={"User-Agent": BROWSER_UA, "Accept": "application/json",
                                   "Referer": "https://www.cefconnect.com/closed-end-funds-daily-pricing"})
    except HttpError as e:
        log.warning("CEFConnect unavailable: %s", e)
        return pd.DataFrame()
    if not isinstance(j, list):
        return pd.DataFrame()
    df = pd.DataFrame(j)
    ren = {c: c.lower() for c in df.columns}
    df = df.rename(columns=ren)
    for c in ("price", "nav", "discount", "discountavg52wk", "discountzscore1y", "distributionratenav"):
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    if {"price", "nav"} <= set(df.columns):
        df["discount_calc"] = df["price"] / df["nav"] - 1
    return df


# --- CUSIP -> ticker (OpenFIGI, free without key: small batches) ------------------------
def openfigi_tickers(http: Http, cusips: list[str]) -> dict[str, str]:
    import json as _json
    import time

    import requests
    out: dict[str, str] = {}
    for i in range(0, len(cusips), 10):
        batch = cusips[i:i + 10]
        jobs = [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in batch]
        try:
            r = requests.post("https://api.openfigi.com/v3/mapping", json=jobs, timeout=30,
                              headers={"Content-Type": "application/json"})
            if r.status_code == 429:
                time.sleep(60)
                continue
            res = r.json() if r.ok else []
        except (requests.RequestException, _json.JSONDecodeError) as e:
            log.info("OpenFIGI unavailable: %s", e)
            break
        for c, item in zip(batch, res):
            data = (item or {}).get("data") or []
            if data and data[0].get("ticker"):
                out[c] = data[0]["ticker"].replace("/", "-").replace(".", "-")
        time.sleep(2.6)   # stay under 25 requests/minute
    return out


# --- FINRA consolidated short interest (best effort) ----------------------------------
FINRA_DEBUG: list[str] = []


def finra_short_interest(ticker: str, limit: int = 6) -> list[dict]:
    import requests
    end = dt.date.today()
    body = {"compareFilters": [{"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": ticker}],
            "dateRangeFilters": [{"fieldName": "settlementDate",
                                  "startDate": (end - dt.timedelta(days=120)).isoformat(),
                                  "endDate": end.isoformat()}],
            "limit": 50}
    rows: list = []
    try:
        r = requests.post("https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest",
                          json=body, timeout=30, headers={"Accept": "application/json"})
        FINRA_DEBUG.append(f"{r.status_code} {r.text[:300]}")
        if r.ok and r.text.strip():
            rows = r.json()
    except Exception as e:
        FINRA_DEBUG.append(str(e))
        return []
    if isinstance(rows, list):
        rows = sorted(rows, key=lambda x: x.get("settlementDate", ""), reverse=True)[:limit]
    keep = ("settlementDate", "currentShortPositionQuantity", "previousShortPositionQuantity",
            "averageDailyVolumeQuantity", "daysToCoverQuantity", "changePercent")
    return [{k: r.get(k) for k in keep if k in r} or r for r in rows] if isinstance(rows, list) else []
