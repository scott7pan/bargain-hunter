"""SEC EDGAR access: tickers, XBRL frames (whole-market fundamentals in a few calls),
per-company submissions/companyfacts, full-text search, and filing text."""
from __future__ import annotations

import datetime as dt
import html
import re
from dataclasses import dataclass
from typing import Any

import pandas as pd

from ..util import log
from .http import Http, HttpError

DAY = 86400

# Concept fallbacks: first tag present for a company wins.
ANNUAL = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenuesNetOfInterestExpense"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
}
INSTANT = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"],
    "st_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent"],
    "debt_total": ["LongTermDebt", "DebtAndCapitalLeaseObligations"],
    "debt_noncurrent": ["LongTermDebtNoncurrent"],
    "debt_current": ["LongTermDebtCurrent", "DebtCurrent"],
    # debt that the tags above can miss (converts, notes, short-term borrowings): used as an
    # alternative total, never added on top, so nothing is counted twice
    "debt_convertible": ["ConvertibleDebtNoncurrent", "ConvertibleNotesPayable", "ConvertibleDebt",
                         "ConvertibleSeniorNotesPayable"],
    "debt_notes": ["SeniorNotes", "LongTermNotesPayable", "NotesPayable", "UnsecuredDebt", "SecuredDebt"],
    "debt_short": ["ShortTermBorrowings", "NotesPayableCurrent", "LinesOfCreditCurrent", "CommercialPaper",
                   "ConvertibleNotesPayableCurrent"],
    "assets_current": ["AssetsCurrent"],
    "liabilities": ["Liabilities"],
    "liab_and_equity": ["LiabilitiesAndStockholdersEquity"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "goodwill": ["Goodwill"],
    "intangibles": ["IntangibleAssetsNetExcludingGoodwill"],
    "shares": ["CommonStockSharesOutstanding"],
    "nav_per_share": ["NetAssetValuePerShare"],
    "trust_assets": ["AssetsHeldInTrustNoncurrent", "AssetsHeldInTrust"],
    "temp_equity_shares": ["TemporaryEquitySharesOutstanding"],
    "redemption_per_share": ["TemporaryEquityRedemptionPricePerShare"],
}
QUARTERLY = {
    "revenue": ANNUAL["revenue"],
    "gross_profit": ["GrossProfit"],
    "op_income": ["OperatingIncomeLoss"],
}
UNITS = {"shares": "shares", "temp_equity_shares": "shares",
         "nav_per_share": "USD-per-shares", "redemption_per_share": "USD-per-shares"}


@dataclass
class Hit:
    adsh: str
    cik: str
    name: str
    tickers: list[str]
    form: str
    file_date: str
    file_type: str
    url: str
    all_ciks: list[str] | None = None
    items: list[str] | None = None        # 8-K item numbers, when the search index has them


class SEC:
    def __init__(self, http: Http):
        self.http = http

    # --- reference data -------------------------------------------------------
    def tickers(self) -> pd.DataFrame:
        j = self.http.get_json("https://www.sec.gov/files/company_tickers_exchange.json", ttl=DAY)
        df = pd.DataFrame(j["data"], columns=j["fields"])
        df["cik"] = df["cik"].astype(int)
        df["ticker"] = df["ticker"].str.upper().str.replace(".", "-", regex=False)
        return df

    # --- XBRL frames -----------------------------------------------------------
    def frame(self, tag: str, period: str, unit: str = "USD", taxonomy: str = "us-gaap",
              ttl: float = 20 * 3600) -> pd.DataFrame:
        url = f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json"
        try:
            j = self.http.get_json(url, ttl=ttl, allow_404=True)
        except HttpError as e:
            log.warning("frame %s %s failed: %s", tag, period, e)
            return pd.DataFrame()
        if not j or not j.get("data"):
            return pd.DataFrame()
        df = pd.DataFrame(j["data"])
        df["tag"] = tag
        return df

    def _latest_by_cik(self, tags: list[str], periods: list[str], unit: str) -> pd.DataFrame:
        """For each CIK, the most recent value across fallback tags and periods.
        Earlier tags in the list take priority at equal end dates."""
        parts = []
        for rank, tag in enumerate(tags):
            for p in periods:
                f = self.frame(tag, p, unit)
                if not f.empty:
                    f["rank"] = rank
                    parts.append(f)
        if not parts:
            return pd.DataFrame(columns=["cik", "val", "end"])
        df = pd.concat(parts, ignore_index=True)
        df = df.sort_values(["cik", "end", "rank"], ascending=[True, False, True])
        return df.drop_duplicates("cik")[["cik", "val", "end"] + (["start"] if "start" in df else [])]

    def fundamentals(self, today: dt.date | None = None) -> pd.DataFrame:
        """Whole-market fundamentals snapshot, one row per CIK.
        Annual flows use the latest fiscal year available; balance sheet uses the
        latest quarter-end. *_prev holds the prior fiscal year (for growth)."""
        today = today or dt.date.today()
        y = today.year
        annual_periods = [f"CY{y}", f"CY{y - 1}", f"CY{y - 2}"]
        qs = quarter_end_frames(today, 3)
        out: pd.DataFrame | None = None
        for name, tags in ANNUAL.items():
            parts = []
            for rank, tag in enumerate(tags):
                for p in annual_periods:
                    f = self.frame(tag, p, ttl=20 * 3600 if p == annual_periods[0] else 7 * DAY)
                    if not f.empty:
                        f["rank"] = rank
                        parts.append(f)
            if not parts:
                continue
            df = pd.concat(parts, ignore_index=True).sort_values(
                ["cik", "end", "rank"], ascending=[True, False, True])
            df = df.drop_duplicates(["cik", "end"])
            latest = df.drop_duplicates("cik")[["cik", "val", "end"]].rename(
                columns={"val": name, "end": f"{name}_end"})
            prev = df[~df.index.isin(df.drop_duplicates("cik").index)].drop_duplicates("cik")[
                ["cik", "val"]].rename(columns={"val": f"{name}_prev"})
            block = latest.merge(prev, on="cik", how="left")
            out = block if out is None else out.merge(block, on="cik", how="outer")
        for name, tags in INSTANT.items():
            df = self._latest_by_cik(tags, qs, UNITS.get(name, "USD"))
            if df.empty:
                continue
            block = df[["cik", "val", "end"]].rename(columns={"val": name, "end": f"{name}_end"})
            out = block if out is None else out.merge(block, on="cik", how="outer")
        if out is None:
            return pd.DataFrame()
        if "shares" in out:          # a zero share count is a tagging error, not a company with no shares
            out.loc[out["shares"] <= 0, "shares"] = float("nan")
        # Shares: many filers tag the count only on the cover page (dei), not the balance sheet. Cover
        # pages are dated after the period (and 20-F/40-F filers' at fiscal year-end), so look back further.
        dei_qs = quarter_end_frames(today, 5)
        dei = pd.concat([f for p in dei_qs for f in [self.frame("EntityCommonStockSharesOutstanding", p, "shares",
                                                                taxonomy="dei")] if not f.empty] or [pd.DataFrame()])
        if not dei.empty:
            dei = dei[dei["val"] > 0]
        if not dei.empty:
            dei = dei.sort_values(["cik", "end"], ascending=[True, False]).drop_duplicates("cik")
            if "shares" not in out:
                out["shares"] = float("nan")
            fill = out["cik"].map(dei.set_index("cik")["val"])
            missing = out["shares"].isna()
            out.loc[missing, "shares"] = fill[missing]
            log.info("shares: %d filled from cover-page counts", int((missing & fill.notna()).sum()))
        # Multi-class filers tag share counts per class (dimensional facts, absent from frames):
        # fall back to the diluted weighted-average count behind EPS, reported by nearly everyone.
        if "shares" in out and out["shares"].isna().any():
            wa = self._latest_by_cik(["WeightedAverageNumberOfDilutedSharesOutstanding",
                                      "WeightedAverageNumberOfSharesOutstandingBasic"],
                                     [p[:-1] for p in qs], "shares")
            if not wa.empty:
                fill = out["cik"].map(wa.set_index("cik")["val"])
                missing = out["shares"].isna()
                out.loc[missing, "shares"] = fill[missing]
                log.info("shares: %d filled from weighted-average EPS counts", int((missing & fill.notna()).sum()))
        # Derived balance-sheet items.
        if "liabilities" in out and "liab_and_equity" in out and "equity" in out:
            out["liabilities"] = out["liabilities"].fillna(out["liab_and_equity"] - out["equity"])
        parts = None
        for col in ("debt_noncurrent", "debt_current"):
            if col in out:
                parts = out[col].fillna(0) if parts is None else parts + out[col].fillna(0)
        alt = None
        for col in ("debt_convertible", "debt_notes", "debt_short"):
            if col in out:
                alt = out[col].fillna(0) if alt is None else alt + out[col].fillna(0)
        cands = [c for c in (out.get("debt_total"), parts, alt) if c is not None]
        if cands:
            out["debt"] = pd.concat(cands, axis=1).max(axis=1)
            out.loc[pd.concat(cands, axis=1).isna().all(axis=1), "debt"] = float("nan")
        else:
            out["debt"] = float("nan")
        # Trailing twelve months from quarterly filings: fresher than the last 10-K.
        try:
            ttm = self.ttm(self.quarterly(today, 8))
            if not ttm.empty:
                out = out.merge(ttm, on="cik", how="left")
        except Exception as e:  # TTM is an improvement, not a dependency
            log.warning("ttm skipped: %s", e)
        return out

    @staticmethod
    def ttm(q: pd.DataFrame) -> pd.DataFrame:
        """Sum of the latest four consecutive quarters per company for revenue and operating income."""
        if q.empty:
            return pd.DataFrame(columns=["cik"])
        q = q.copy()
        q["end_d"] = pd.to_datetime(q["end"], errors="coerce", format="%Y-%m-%d")
        out = None
        for concept, col in (("revenue", "ttm_revenue"), ("op_income", "ttm_op_income")):
            g = q[q["concept"] == concept].sort_values(["cik", "end_d"], ascending=[True, False])
            g = g.drop_duplicates(["cik", "end_d"]).groupby("cik").head(4)
            agg = g.groupby("cik").agg(n=("val", "size"), val=("val", "sum"), last=("end_d", "max"),
                                       first=("end_d", "min"))
            span = (agg["last"] - agg["first"]).dt.days
            agg = agg[(agg["n"] == 4) & span.between(240, 300)]
            block = agg[["val", "last"]].rename(columns={"val": col, "last": f"{col}_end"}).reset_index()
            block[f"{col}_end"] = block[f"{col}_end"].dt.date.astype(str)
            out = block if out is None else out.merge(block, on="cik", how="outer")
        return out if out is not None else pd.DataFrame(columns=["cik"])

    def quarterly(self, today: dt.date | None = None, n: int = 8) -> pd.DataFrame:
        """Whole-market quarterly flows (long format: cik, concept, period, end, val) for the
        last n calendar quarters. Q4 is often missing (only reported inside the 10-K)."""
        today = today or dt.date.today()
        periods = [p[:-1] for p in quarter_end_frames(today, n)]    # CY2026Q3I -> CY2026Q3
        parts = []
        for name, tags in QUARTERLY.items():
            for i, p in enumerate(periods):
                for rank, tag in enumerate(tags):
                    f = self.frame(tag, p, ttl=20 * 3600 if i < 2 else 7 * DAY)
                    if not f.empty:
                        if "start" not in f:
                            f["start"] = None
                        parts.append(f.assign(concept=name, period=p, rank=rank)[
                            ["cik", "concept", "period", "start", "end", "val", "rank"]])
        if not parts:
            return pd.DataFrame(columns=["cik", "concept", "period", "start", "end", "val"])
        df = pd.concat(parts, ignore_index=True).sort_values(["cik", "concept", "period", "rank"])
        df = df.drop_duplicates(["cik", "concept", "period"]).drop(columns="rank")
        years = sorted({int(p[2:6]) for p in periods})
        return self._with_q4(df, years)

    def _with_q4(self, q: pd.DataFrame, years: list[int]) -> pd.DataFrame:
        """Frames never contain a fiscal Q4 (it is only inside the 10-K): derive it as the fiscal
        year less the three quarters inside it, so the 'latest quarter' isn't stale after a 10-K."""
        ann = []
        for name, tags in QUARTERLY.items():
            for y in years:
                for rank, tag in enumerate(tags):
                    f = self.frame(tag, f"CY{y}", ttl=7 * DAY)
                    if not f.empty and "start" in f:
                        ann.append(f.assign(concept=name, rank=rank)[["cik", "concept", "start", "end", "val", "rank"]])
        if not ann or q.empty or q["start"].isna().all():
            return q
        a = pd.concat(ann, ignore_index=True).sort_values("rank").drop_duplicates(["cik", "concept", "start", "end"])
        a = a.rename(columns={"start": "fy_start", "end": "fy_end", "val": "fy_val"}).drop(columns="rank")
        m = q.dropna(subset=["start"]).merge(a, on=["cik", "concept"])
        m = m[(m["start"] >= m["fy_start"]) & (m["end"] <= m["fy_end"])]
        g = m.groupby(["cik", "concept", "fy_start", "fy_end", "fy_val"]).agg(n=("val", "size"), s=("val", "sum"),
                                                                              last=("end", "max")).reset_index()
        g = g[(g["n"] == 3) & (pd.to_datetime(g["fy_end"]) - pd.to_datetime(g["last"])).dt.days.between(60, 120)]
        if g.empty:
            return q
        def label(end: str) -> str:
            mid = dt.date.fromisoformat(end) - dt.timedelta(days=45)
            return f"CY{mid.year}Q{(mid.month - 1) // 3 + 1}"
        q4 = pd.DataFrame({"cik": g["cik"], "concept": g["concept"], "period": g["fy_end"].map(label),
                           "start": (pd.to_datetime(g["last"]) + pd.Timedelta(days=1)).dt.date.astype(str),
                           "end": g["fy_end"], "val": g["fy_val"] - g["s"]})
        out = pd.concat([q, q4], ignore_index=True)
        log.info("quarterly: derived %d fiscal-Q4 values from 10-K totals", len(q4))
        return out.drop_duplicates(["cik", "concept", "period"], keep="first")

    def rpo(self, today: dt.date | None = None) -> pd.DataFrame:
        """Remaining performance obligations (contracted backlog), latest and a year earlier."""
        today = today or dt.date.today()
        qs = quarter_end_frames(today, 7)
        cur = self._latest_by_cik(["RevenueRemainingPerformanceObligation"], qs[:3], "USD")
        old = self._latest_by_cik(["RevenueRemainingPerformanceObligation"], qs[4:7], "USD")
        if cur.empty:
            return pd.DataFrame(columns=["cik", "rpo", "rpo_prev"])
        return cur[["cik", "val"]].rename(columns={"val": "rpo"}).merge(
            old[["cik", "val"]].rename(columns={"val": "rpo_prev"}), on="cik", how="left")

    # --- per company -----------------------------------------------------------
    def submissions(self, cik: int) -> dict:
        return self.http.get_json(
            f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", ttl=6 * DAY) or {}

    def recent_filings(self, cik: int) -> pd.DataFrame:
        sub = self.submissions(cik)
        rec = (sub.get("filings") or {}).get("recent") or {}
        if not rec:
            return pd.DataFrame()
        df = pd.DataFrame(rec)
        df["url"] = [self.filing_url(cik, a, p) for a, p in zip(df["accessionNumber"], df["primaryDocument"])]
        return df

    def all_filings(self, cik: int, since: dt.date | None = None) -> pd.DataFrame:
        """Recent filings plus the older pages EDGAR splits off, back to `since`."""
        sub = self.submissions(cik)
        frames = []
        rec = (sub.get("filings") or {}).get("recent") or {}
        if rec:
            frames.append(pd.DataFrame(rec))
        for f in (sub.get("filings") or {}).get("files") or []:
            if since and f.get("filingTo", "9999") < since.isoformat():
                continue
            j = self.http.get_json(f"https://data.sec.gov/submissions/{f['name']}", ttl=30 * DAY) or {}
            if j:
                frames.append(pd.DataFrame(j))
        if not frames:
            return pd.DataFrame()
        df = pd.concat(frames, ignore_index=True).drop_duplicates("accessionNumber")
        if since is not None:
            df = df[df["filingDate"] >= since.isoformat()]
        df["url"] = [self.filing_url(cik, a, p) for a, p in zip(df["accessionNumber"], df["primaryDocument"])]
        return df.sort_values("filingDate").reset_index(drop=True)

    def earnings_dates(self, cik: int) -> list[dt.date]:
        """Dates of 8-K Item 2.02 (results of operations) filings = earnings releases."""
        df = self.recent_filings(cik)
        if df.empty or "items" not in df:
            return []
        m = (df["form"] == "8-K") & df["items"].fillna("").str.contains("2.02", regex=False)
        return sorted({dt.date.fromisoformat(d) for d in df.loc[m, "filingDate"]})

    def companyfacts(self, cik: int) -> dict:
        return self.http.get_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json", ttl=2 * DAY) or {}

    def annual_table(self, cik: int, years: int = 6) -> pd.DataFrame:
        """Fiscal-year table (10-K values) of the key concepts for a research pack."""
        facts = (self.companyfacts(cik).get("facts") or {}).get("us-gaap") or {}
        rows: dict[str, dict[str, float]] = {}
        for name, tags in {**ANNUAL, **{k: v for k, v in INSTANT.items()
                                        if k in ("cash", "debt_total", "equity", "shares")}}.items():
            for tag in tags:
                units = (facts.get(tag) or {}).get("units") or {}
                series = units.get(UNITS.get(name, "USD")) or []
                pts = [s for s in series if s.get("form") == "10-K" and s.get("fp") == "FY"]
                if name in ANNUAL:  # keep ~12-month durations only
                    pts = [s for s in pts if s.get("start") and
                           300 <= (dt.date.fromisoformat(s["end"]) - dt.date.fromisoformat(s["start"])).days <= 380]
                if not pts:
                    continue
                for s in pts:
                    rows.setdefault(s["end"], {})[name] = s["val"]
                break
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame.from_dict(rows, orient="index").sort_index().tail(years)
        df.index.name = "fiscal_year_end"
        return df

    # --- 13F holdings ------------------------------------------------------------------
    def latest_13f(self, cik: int, n: int = 2) -> list[dict]:
        """Most recent n original 13F-HR filings (one per report period), newest first."""
        df = self.recent_filings(cik)
        if df.empty:
            return []
        df = df[df["form"] == "13F-HR"].sort_values(["reportDate", "filingDate"], ascending=False)
        df = df.drop_duplicates("reportDate").head(n)
        return df[["accessionNumber", "filingDate", "reportDate"]].to_dict("records")

    def thirteenf_holdings(self, cik: int, accession: str) -> pd.DataFrame:
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
        idx = self.http.get_json(f"{base}/index.json", ttl=30 * DAY) or {}
        names = [i.get("name", "") for i in (idx.get("directory") or {}).get("item", [])]
        xmls = [n for n in names if n.lower().endswith(".xml") and "primary_doc" not in n.lower()]
        rows = []
        for name in xmls:
            body = self.http.get(f"{base}/{name}", ttl=30 * DAY)
            rows += parse_13f_xml(body or b"")
            if rows:
                break
        df = pd.DataFrame(rows)
        if df.empty:
            return df
        df = df[df["put_call"].isna()]   # stock positions only
        return df.groupby(["cusip"], as_index=False).agg(
            issuer=("issuer", "first"), title=("title", "first"), value=("value", "sum"), shares=("shares", "sum"))

    # --- full-text search --------------------------------------------------------
    def search(self, query: str, forms: list[str] | None, start: dt.date, end: dt.date,
               max_pages: int = 3, cik_filter: list[int] | None = None) -> list[Hit]:
        hits: list[Hit] = []
        for page in range(max_pages):
            params = {"q": query, "dateRange": "custom", "startdt": start.isoformat(),
                      "enddt": end.isoformat(), "from": page * 100}
            if forms:
                params["forms"] = ",".join(forms)
            if cik_filter:
                params["ciks"] = ",".join(f"{int(c):010d}" for c in cik_filter)
            try:
                j = self.http.get_json("https://efts.sec.gov/LATEST/search-index", params, ttl=6 * 3600)
            except HttpError as e:
                log.warning("EDGAR search failed (%s): %s", query, e)
                break
            batch = (j or {}).get("hits", {}).get("hits", [])
            for h in batch:
                src = h.get("_source", {})
                adsh, _, fname = h.get("_id", "").partition(":")
                ciks = src.get("ciks") or [""]
                names = src.get("display_names") or [""]
                cik = ciks[0].lstrip("0")
                hits.append(Hit(
                    adsh=src.get("adsh", adsh), cik=cik, name=_clean_name(names[0]),
                    tickers=_tickers_from_display(names[0]), form=src.get("form", ""),
                    file_date=src.get("file_date", ""), file_type=src.get("file_type", ""),
                    url=self.filing_url(cik, src.get("adsh", adsh), fname) if cik else "",
                    all_ciks=[c.lstrip("0") for c in ciks if c], items=src.get("items") or None))
            if len(batch) < 100:
                break
        return hits

    # --- filings -------------------------------------------------------------------
    @staticmethod
    def filing_url(cik: int | str, accession: str, doc: str) -> str:
        return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                f"{accession.replace('-', '')}/{doc}")

    def filing_documents(self, cik: int | str, accession: str) -> list[dict]:
        """Documents of one filing from its EDGAR index page: seq, description, document, type, url."""
        nodash = accession.replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{nodash}/{accession}-index.htm"
        try:
            body = self.http.get(url, ttl=30 * DAY)
        except HttpError as e:
            log.debug("filing index %s: %s", url, e)
            return []
        html = body.decode("utf-8", "ignore") if body else ""
        table = html.split("Document Format Files", 1)[-1].split("Data Files", 1)[0]
        out = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.S | re.I):
            cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
            href = re.search(r'href="([^"]+)"', row)
            if len(cells) >= 4 and href:
                doc = href.group(1).split("/")[-1].replace("ix?doc=", "")
                out.append({"seq": cells[0], "description": cells[1], "document": doc, "type": cells[3],
                            "url": self.filing_url(cik, accession, doc)})
        return out

    def filing_text(self, url: str, max_chars: int = 60_000) -> str:
        body = self.http.get(url, ttl=30 * DAY)
        return html_to_text(body.decode("utf-8", "ignore") if body else "")[:max_chars]


def parse_13f_xml(body: bytes) -> list[dict]:
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []

    def child(el, name):
        for c in el.iter():
            if c.tag.split("}")[-1] == name:
                return c.text
        return None

    rows = []
    for el in root.iter():
        if el.tag.split("}")[-1] != "infoTable":
            continue
        try:
            rows.append({"issuer": (child(el, "nameOfIssuer") or "").strip(),
                         "title": (child(el, "titleOfClass") or "").strip(),
                         "cusip": (child(el, "cusip") or "").strip().upper(),
                         "value": float(child(el, "value") or 0),
                         "shares": float(child(el, "sshPrnamt") or 0),
                         "put_call": child(el, "putCall")})
        except ValueError:
            continue
    return rows


NAME_STOP = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "HOLDINGS", "HLDGS", "HOLDING",
             "GROUP", "GRP", "THE", "CLASS", "CL", "NV", "SA", "AG", "LP", "LLC", "COM", "NEW", "DEL", "TR", "TRUST",
             "INTL", "INTERNATIONAL", "ORD", "SHS", "ADR", "SPONSORED", "A", "B", "C", "DE", "MD", "NY", "NV"}


def norm_company(name: str) -> str:
    toks = re.sub(r"[^A-Z0-9 ]", " ", (name or "").upper().replace("&", " AND ")).split()
    return " ".join(t for t in toks if t not in NAME_STOP)


def quarter_end_frames(today: dt.date, n: int = 3) -> list[str]:
    """Frame ids of the last n completed quarter-ends, newest first (e.g. CY2026Q3I)."""
    y, q, out = today.year, (today.month - 1) // 3, []
    for _ in range(n):
        if q == 0:
            y, q = y - 1, 4
        out.append(f"CY{y}Q{q}I")
        q -= 1
    return out


def _clean_name(display: str) -> str:
    return re.sub(r"\s*\((CIK|[A-Z0-9.,\- ]+)[^)]*\)", "", display).strip()


def _tickers_from_display(display: str) -> list[str]:
    m = re.search(r"\(([A-Z0-9.\-, ]+)\)\s*\(CIK", display)
    if not m:
        return []
    return [t.strip().replace(".", "-") for t in m.group(1).split(",") if t.strip()]


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|ix:header)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", raw)
    txt = html.unescape(_TAG.sub(" ", raw))
    txt = _WS.sub(" ", txt)
    return re.sub(r"\n\s*\n+", "\n\n", txt).strip()


def extract_section(text: str, start_patterns: list[str], max_chars: int = 15_000) -> str:
    """Return text after the LAST match of any start pattern (skips the table of contents)."""
    best = -1
    for pat in start_patterns:
        for m in re.finditer(pat, text, flags=re.I):
            best = max(best, m.start())
    return text[best:best + max_chars] if best >= 0 else ""


def safe(d: dict, *keys: str, default: Any = None) -> Any:
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)  # type: ignore[assignment]
    return default if d is None else d
