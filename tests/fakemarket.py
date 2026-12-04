"""A deterministic synthetic market behind a fake Http, for offline tests."""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import zlib

import numpy as np

from bargain_hunter.valuation import bs

ASOF = dt.date(2026, 12, 2)   # a Wednesday

# ticker, cik, name, exchange, price, shares, annual figures
COMPANIES = [
    # cheap cash generator, beaten down
    ("CHEAP", 1001, "Cheapco Industries", "NYSE", 20.0, 50e6,
     dict(revenue=800e6, revenue_prev=780e6, op_income=120e6, op_income_prev=110e6, net_income=80e6,
          cfo=120e6, cfo_prev=110e6, capex=20e6, capex_prev=18e6, interest=10e6,
          cash=150e6, debt_total=200e6, assets_current=400e6, liabilities=500e6, equity=600e6,
          goodwill=50e6, intangibles=20e6)),
    # expensive grower (should not pass value)
    ("GROW", 1002, "Growthy Inc", "Nasdaq", 300.0, 100e6,
     dict(revenue=2000e6, revenue_prev=1500e6, op_income=300e6, op_income_prev=200e6, net_income=250e6,
          cfo=400e6, cfo_prev=300e6, capex=100e6, capex_prev=80e6, interest=5e6,
          cash=1000e6, debt_total=100e6, assets_current=1500e6, liabilities=800e6, equity=3000e6,
          goodwill=0, intangibles=0)),
    # net-net
    ("NETNET", 1003, "Netnet Holdings", "NYSE", 5.0, 40e6,
     dict(revenue=150e6, revenue_prev=160e6, op_income=-2e6, op_income_prev=-1e6, net_income=-1e6,
          cfo=1e6, cfo_prev=-2e6, capex=1e6, capex_prev=1e6, interest=0,
          cash=180e6, debt_total=0, assets_current=320e6, liabilities=90e6, equity=260e6,
          goodwill=0, intangibles=0)),
    # merger target (events)
    ("TARGT", 1004, "Target Corp Plc", "Nasdaq", 47.0, 60e6,
     dict(revenue=500e6, revenue_prev=480e6, op_income=40e6, op_income_prev=35e6, net_income=25e6,
          cfo=50e6, cfo_prev=45e6, capex=10e6, capex_prev=10e6, interest=4e6,
          cash=60e6, debt_total=80e6, assets_current=200e6, liabilities=300e6, equity=400e6,
          goodwill=10e6, intangibles=5e6)),
    # fast grower: expensive on trailing P/E, cheap on FY2 earnings, accelerating revenue
    ("AIGRO", 1007, "Aigro Photonics", "Nasdaq", 80.0, 100e6,
     dict(revenue=1500e6, revenue_prev=900e6, op_income=300e6, op_income_prev=100e6, net_income=200e6,
          cfo=250e6, cfo_prev=120e6, capex=100e6, capex_prev=80e6, interest=5e6,
          cash=500e6, debt_total=100e6, assets_current=900e6, liabilities=600e6, equity=1500e6,
          goodwill=0, intangibles=0)),
    # BDC below NAV
    ("BDCX", 1005, "BDC Capital Corp", "Nasdaq", 9.0, 30e6, dict(nav_per_share=13.0)),
    # SPAC below trust
    ("SPAK", 1006, "Spak Acquisition Corp", "Nasdaq", 10.2, 20e6,
     dict(trust_assets=216e6, temp_equity_shares=20e6)),
]
PAIRS = [("GOOGL", 1652044, "Alphabet Inc.", 180.0), ("GOOG", 1652044, "Alphabet Inc.", 181.0)]


EARNINGS_DATES = [dt.date(2024, 12, 5) + dt.timedelta(days=91 * i) for i in range(8)]


def make_prices(ticker: str, last: float, days: int = 1300, vol: float = 0.35, seed: int = 0,
                drawdown: float = 0.0, jumps_on: list | None = None, noise_of: str | None = None,
                last_bump: float = 0.0) -> list[tuple]:
    rng = np.random.default_rng(zlib.crc32((noise_of or ticker).encode()) + seed)
    rets = rng.normal(0, vol / math.sqrt(252), days)
    if drawdown:
        rets[-250:] += math.log(1 - drawdown) / 250   # slide into the drawdown over the last year
    out, d = [], ASOF
    dates = []
    while len(dates) < days:
        if d.weekday() < 5:
            dates.append(d)
        d -= dt.timedelta(days=1)
    dates = dates[::-1]
    if noise_of:  # same path as another ticker plus tiny idiosyncratic noise (share classes)
        rets = rets + np.random.default_rng(7).normal(0, 0.002, days)
    for jd in jumps_on or []:
        if jd in dates:
            rets[dates.index(jd)] += 0.09 * (1 if jd.day % 2 else -1)
    if last_bump:
        rets[-1] += math.log(1 + last_bump)
    path = np.exp(np.cumsum(rets))
    path = path / path[-1] * last
    for day, c in zip(dates, path):
        o = c * (1 + rng.normal(0, 0.003))
        out.append((ticker, day.isoformat(), o, max(o, c) * 1.01, min(o, c) * 0.99, c, 2_000_000.0))
    return out


def synthetic_chain(symbol: str, spot: float, iv: float = 0.4) -> dict:
    opts = []
    for days in (9, 16, 44, 72, 135, 226, 408, 590):
        e = ASOF + dt.timedelta(days=days)
        T = days / 365
        for k in np.arange(round(spot * 0.5), round(spot * 1.8), max(1, round(spot * 0.05))):
            for cp in "CP":
                v = iv + 0.1 * max(0, (spot - k) / spot)
                p = bs.price(spot, float(k), T, 0.04, v, cp)
                if p < 0.05:
                    continue
                code = f"{symbol.lstrip('_')}{e:%y%m%d}{cp}{int(round(k * 1000)):08d}"
                opts.append({"option": code, "bid": round(p * 0.97, 2), "ask": round(p * 1.03 + 0.02, 2),
                             "iv": v, "open_interest": 500, "volume": 120, "delta": 0.5,
                             "last_trade_price": round(p, 2)})
    return {"timestamp": "2026-12-02 16:15:00", "data": {"symbol": symbol, "current_price": spot,
                                                         "iv30": iv, "options": opts}}


AIGRO_Q = {  # quarterly revenue / gross profit (USD m)
    "CY2025Q1": (200, 80), "CY2025Q2": (220, 88), "CY2025Q3": (240, 96),
    "CY2026Q1": (240, 108), "CY2026Q2": (300, 141), "CY2026Q3": (360, 180),
}


def frame_json(tag: str, period: str) -> dict | None:
    if re.fullmatch(r"CY\d{4}Q\d", period):           # quarterly duration frames
        v = AIGRO_Q.get(period)
        if v is None or tag not in ("Revenues", "GrossProfit"):
            return None
        val = (v[0] if tag == "Revenues" else v[1]) * 1e6
        return {"data": [{"accn": "x", "cik": 1007, "entityName": "Aigro Photonics", "end": "x",
                          "start": "x", "val": val}]}
    if tag == "RevenueRemainingPerformanceObligation":
        val = {"CY2026Q3I": 2000e6, "CY2025Q3I": 1000e6}.get(period)
        return {"data": [{"accn": "x", "cik": 1007, "entityName": "Aigro Photonics",
                          "end": period[2:6] + "-09-30", "val": val}]} if val else None
    if period.startswith("CY") and "Q" not in period:  # annual duration frame
        year = int(period[2:])
        if year not in (2025, 2024):
            return None
        rows = []
        for t, cik, name, _, _, _, f in COMPANIES:
            key = {"Revenues": "revenue", "OperatingIncomeLoss": "op_income", "NetIncomeLoss": "net_income",
                   "NetCashProvidedByUsedInOperatingActivities": "cfo",
                   "PaymentsToAcquirePropertyPlantAndEquipment": "capex", "InterestExpense": "interest"}.get(tag)
            if not key or key not in f:
                continue
            val = f[key] if year == 2025 else f.get(key + "_prev", f[key] * 0.95)
            rows.append({"accn": "x", "cik": cik, "entityName": name, "loc": "US",
                         "start": f"{year}-01-01", "end": f"{year}-12-31", "val": val})
        return {"data": rows} if rows else None
    if period == "CY2026Q3I":
        rows = []
        for t, cik, name, _, px, shares, f in COMPANIES:
            m = {"CashAndCashEquivalentsAtCarryingValue": f.get("cash"), "LongTermDebt": f.get("debt_total"),
                 "AssetsCurrent": f.get("assets_current"), "Liabilities": f.get("liabilities"),
                 "StockholdersEquity": f.get("equity"), "Goodwill": f.get("goodwill"),
                 "IntangibleAssetsNetExcludingGoodwill": f.get("intangibles"),
                 "CommonStockSharesOutstanding": shares, "NetAssetValuePerShare": f.get("nav_per_share"),
                 "AssetsHeldInTrustNoncurrent": f.get("trust_assets"),
                 "TemporaryEquitySharesOutstanding": f.get("temp_equity_shares")}
            v = m.get(tag)
            if v is not None:
                rows.append({"accn": "x", "cik": cik, "entityName": name, "loc": "US", "end": "2026-09-30", "val": v})
        if tag == "CommonStockSharesOutstanding":
            rows.append({"accn": "x", "cik": 1652044, "entityName": "Alphabet Inc.", "end": "2026-09-30", "val": 12e9})
        return {"data": rows} if rows else None
    return None


class FakeHttp:
    """Routes URLs to synthetic payloads. Unknown URLs raise like a 404."""

    def __init__(self):
        self.calls: list[str] = []

    def get_json(self, url, params=None, **kw):
        self.calls.append(url)
        if url.endswith("company_tickers_exchange.json"):
            data = [[cik, name, t, ex] for t, cik, name, ex, *_ in COMPANIES]
            data += [[cik, name, t, "Nasdaq"] for t, cik, name, _ in PAIRS]
            data += [[884394, "SPDR S&P 500", "SPY", "NYSE"]]
            return {"fields": ["cik", "name", "ticker", "exchange"], "data": data}
        m = re.search(r"/frames/[\w-]+/(\w+)/[\w-]+/(CY\w+)\.json", url)
        if m:
            return frame_json(m.group(1), m.group(2))
        m = re.search(r"submissions/CIK(\d+)\.json", url)
        if m and int(m.group(1)) == 999002:
            return {"filings": {"recent": {
                "accessionNumber": ["0000999002-26-000002", "0000999002-26-000001"],
                "filingDate": ["2026-11-14", "2026-08-14"], "reportDate": ["2026-09-30", "2026-06-30"],
                "form": ["13F-HR", "13F-HR"], "primaryDocument": ["primary_doc.xml", "primary_doc.xml"],
                "items": ["", ""]}}}
        if "/Archives/edgar/data/999002/" in url and url.endswith("index.json"):
            return {"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "infotable.xml"}]}}
        if "substack.com/api/v1/user/kpanom" in url:
            return {"subscriptions": [{"publication": {"name": "Special Sits Weekly", "subdomain": "specialsits",
                                                       "custom_domain": None}}]}
        if m:
            cik = int(m.group(1))
            # quarterly earnings for CHEAP, next one projected inside the window
            dates = [dt.date(2024, 12, 5) + dt.timedelta(days=91 * i) for i in range(8)]
            return {"sic": "3550", "sicDescription": "Special Industry Machinery", "exchanges": ["NYSE"],
                    "fiscalYearEnd": "1231", "filings": {"recent": {
                        "accessionNumber": [f"0000000000-26-{i:06d}" for i in range(len(dates))] + ["0000000000-26-999999"],
                        "filingDate": [d.isoformat() for d in dates[::-1]] + ["2026-11-05"],
                        "form": ["8-K"] * len(dates) + ["10-Q"],
                        "primaryDocument": ["ex.htm"] * len(dates) + ["q.htm"],
                        "items": ["2.02,9.01"] * len(dates) + [""],
                    }}} if cik == 1001 else {"filings": {"recent": {}}}
        if "companyfacts" in url:
            return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
                {"start": f"{y}-01-01", "end": f"{y}-12-31", "val": 700e6 + 20e6 * (y - 2020), "form": "10-K",
                 "fp": "FY"} for y in range(2020, 2026)]}}}}}
        if "efts.sec.gov" in url:
            q = (params or {}).get("q", "")
            if "Starboard Value" in q:
                return {"hits": {"hits": [{"_id": "0000999001-26-000001:sc13d.htm", "_source": {
                    "ciks": ["0000999001", "0000001001"],
                    "display_names": ["Starboard Value LP  (CIK 0000999001)", "Cheapco Industries  (CHEAP)  (CIK 0000001001)"],
                    "form": "SCHEDULE 13D", "file_date": "2026-12-01", "adsh": "0000999001-26-000001",
                    "file_type": "SCHEDULE 13D"}}]}}
            if "Baupost Group" in q:
                return {"hits": {"hits": [{"_id": "0000999002-26-000002:primary_doc.xml", "_source": {
                    "ciks": ["0000999002"], "display_names": ["BAUPOST GROUP LLC/MA  (CIK 0000999002)"],
                    "form": "13F-HR", "file_date": "2026-11-14", "adsh": "0000999002-26-000002",
                    "file_type": "13F-HR"}}]}}
            if "Plan of Merger" in q:
                return {"hits": {"hits": [{"_id": "0000000000-26-123456:merger.htm", "_source": {
                    "ciks": ["0000001004"], "display_names": ["Target Corp Plc  (TARGT)  (CIK 0000001004)"],
                    "form": "8-K", "file_date": "2026-12-01", "adsh": "0000000000-26-123456",
                    "file_type": "8-K"}}]}}
            return {"hits": {"hits": []}}
        if "cdn.cboe.com" in url:
            sym = url.rsplit("/", 1)[1].replace(".json", "")
            spot = {"CHEAP": 20.0, "GROW": 300.0, "TARGT": 47.0}.get(sym)
            return synthetic_chain(sym, spot, 0.9 if sym == "GROW" else 0.4) if spot else None
        if "publicreporting.cftc.gov" in url:
            rows = []
            for w in range(160):
                d = ASOF - dt.timedelta(weeks=160 - w)
                comm = -200000 + w * 100 if w < 159 else 90000   # last print: extreme net long
                rows.append({"report_date_as_yyyy_mm_dd": d.isoformat() + "T00:00:00.000",
                             "cftc_contract_market_code": "067651", "market_and_exchange_names": "CRUDE OIL",
                             "open_interest_all": "1500000", "comm_positions_long_all": str(600000 + comm),
                             "comm_positions_short_all": "600000", "noncomm_positions_long_all": "300000",
                             "noncomm_positions_short_all": "200000"})
            return rows
        if "kalshi" in url:
            return {"cursor": "", "markets": []}
        if "cefconnect" in url:
            return [{"Ticker": "CEFX", "Name": "Wide Discount Fund", "Price": 8.0, "NAV": 10.0,
                     "Discount": -20.0, "DiscountZScore1Y": -2.6, "CategoryName": "Muni"}]
        if "insider-monitor" in url:
            return {"demo": False, "events": [{"ticker": "CHEAP", "filed": "2026-11-25", "score": 78}]}
        from bargain_hunter.data.http import HttpError
        raise HttpError(f"404 {url}")

    def get(self, url, params=None, **kw):
        self.calls.append(url)
        if url.endswith("infotable.xml"):
            latest = url.endswith("26000002/infotable.xml")
            rows = [("GROWTHY INC", "11111A101", 5_000_000, 10000)]
            if latest:
                rows.append(("CHEAPCO INDUSTRIES INC", "22222B202", 400_000, 20000))
            body = "".join(f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass>"
                           f"<cusip>{c}</cusip><value>{v}</value><shrsOrPrnAmt><sshPrnamt>{sh}</sshPrnamt>"
                           f"<sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>" for n, c, v, sh in rows)
            return (f'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">'
                    f"{body}</informationTable>").encode()
        if url.endswith("sc13d.htm"):
            return (b"<p>Item 4. Purpose of Transaction</p><p>Table</p><p>Item 4. Purpose of Transaction</p>"
                    b"<p>The Reporting Persons believe the shares are undervalued and intend to seek board seats.</p>")
        if "specialsits.substack.com/feed" in url:
            return (b'<?xml version="1.0"?><rss version="2.0"><channel><item>'
                    b"<title>Cheapco Industries (CHEAP): cheap and getting cheaper</title>"
                    b"<link>https://specialsits.substack.com/p/netnet</link>"
                    b"<pubDate>Tue, 01 Dec 2026 12:00:00 GMT</pubDate><description>Cash exceeds market cap."
                    b"</description></item></channel></rss>")
        if "grizzlyreports.com/feed" in url:
            return (b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                    b"<title>Growthy Inc (NASDAQ: GROW): the emperor has no revenue</title>"
                    b'<link href="https://grizzlyreports.com/grow/"/>'
                    b"<published>2026-12-01T13:00:00Z</published><summary>Short GROW.</summary></entry></feed>")
        if "/feed" in url:
            from bargain_hunter.data.http import HttpError
            raise HttpError(f"404 {url}")
        if url.endswith("merger.htm"):
            return (b"<html><body><p>Item 1.01 Entry into a Material Definitive Agreement.</p><p>On November 30, 2026,"
                    b" Target Corp Plc (the &quot;Company&quot;) entered into an Agreement and Plan of Merger with Buyer Inc."
                    b" (&quot;Parent&quot;) and Buyer Merger Sub. Merger Sub will merge with and into the Company, with the"
                    b" Company surviving as a wholly owned subsidiary of Parent. Each share of Company common stock, par"
                    b" value $0.01 per share, will be converted into the right to receive $52.00 in cash, without interest."
                    b" The transaction is expected to close in the first quarter of 2027.</p></body></html>")
        if url.endswith("q.htm"):
            return (b"<html><p>Table of contents Item 2. Management's Discussion</p>" + b"x" * 200 +
                    b"<p>Item 2. Management's Discussion and Analysis</p><p>Revenue grew on pricing.</p></html>")
        return json.dumps(self.get_json(url, params)).encode()
