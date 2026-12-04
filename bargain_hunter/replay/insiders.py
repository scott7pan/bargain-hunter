"""Insider purchases from Form 4 filings on EDGAR (works for any year, unlike the live feeds)."""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET

import pandas as pd

from ..data.sec import SEC
from ..util import log


def _txt(el, path: str) -> str | None:
    x = el.find(path)
    if x is None:
        return None
    v = x.find("value")
    s = (v.text if v is not None else x.text) or ""
    return s.strip() or None


def parse_form4(body: bytes) -> list[dict]:
    """Open-market (code P) and other non-derivative transactions from one Form 4 XML."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    owners = []
    for ro in root.findall("reportingOwner"):
        rel = ro.find("reportingOwnerRelationship")
        role = []
        if rel is not None:
            if (_txt(rel, "isDirector") or "") in ("1", "true"):
                role.append("director")
            if (_txt(rel, "isOfficer") or "") in ("1", "true"):
                role.append(_txt(rel, "officerTitle") or "officer")
            if (_txt(rel, "isTenPercentOwner") or "") in ("1", "true"):
                role.append("10% owner")
        owners.append({"name": _txt(ro, "reportingOwnerId/rptOwnerName") or "?", "role": ", ".join(role)})
    owner = owners[0] if owners else {"name": "?", "role": ""}
    out = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _txt(t, "transactionCoding/transactionCode")
        try:
            shares = float(_txt(t, "transactionAmounts/transactionShares") or 0)
            price = float(_txt(t, "transactionAmounts/transactionPricePerShare") or 0)
        except ValueError:
            continue
        after = _txt(t, "postTransactionAmounts/sharesOwnedFollowingTransaction")
        out.append({"date": _txt(t, "transactionDate"), "code": code, "shares": shares, "price": price,
                    "value": shares * price, "owned_after": float(after) if after else None,
                    "insider": owner["name"], "role": owner["role"]})
    return out


def form4_purchases(sec: SEC, cik: int, filings: pd.DataFrame, start: dt.date, end: dt.date,
                    max_filings: int = 400) -> pd.DataFrame:
    """Code-P purchases between start and end from the company's Form 4 filings."""
    if filings.empty:
        return pd.DataFrame()
    f = filings[filings["form"].isin(["4", "4/A"]) & (filings["filingDate"] >= start.isoformat())
                & (filings["filingDate"] <= (end + dt.timedelta(days=5)).isoformat())]
    rows = []
    for _, r in f.head(max_filings).iterrows():
        doc = re.sub(r"^xsl[^/]+/", "", str(r["primaryDocument"]))
        url = sec.filing_url(cik, r["accessionNumber"], doc)
        try:
            body = sec.http.get(url, ttl=365 * 86400)
        except Exception as e:  # one bad filing should not stop the replay
            log.debug("form4 %s: %s", url, e)
            continue
        for t in parse_form4(body or b""):
            if t["code"] == "P" and t["date"]:
                t["filed"] = r["filingDate"]
                t["url"] = url
                rows.append(t)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # amendments and joint filings repeat the same trade; keep the first filing of each
    df = df.sort_values(["filed", "date"]).drop_duplicates(["insider", "date", "shares", "price"], keep="first")
    return df[(df["date"] >= start.isoformat()) & (df["date"] <= end.isoformat())].sort_values("date")
