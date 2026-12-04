"""Point-in-time company facts from SEC companyfacts: every value is used only from the day its
filing was made, so a replay never sees a number before the market could have."""
from __future__ import annotations

import datetime as dt
from typing import Any

from ..data.sec import ANNUAL, INSTANT, UNITS

# Quarterly profit for the inflection rule: continuing operations first, so a deconsolidation
# or disposal gain booked in discontinued operations never passes for operating profit.
INCOME_Q = ["IncomeLossFromContinuingOperations",
            "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest",
            "NetIncomeLoss", "ProfitLoss"]
# When a period only has a net figure, discontinued operations are subtracted from it.
DISC_Q = ["IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity",
          "IncomeLossFromDiscontinuedOperationsNetOfTax",
          "DiscontinuedOperationIncomeLossFromDiscontinuedOperationNetOfTax"]
NET_TAGS = {"NetIncomeLoss", "ProfitLoss"}
REVENUE_Q = ANNUAL["revenue"]
GROSS_Q = ["GrossProfit"]
SHARES = [("dei", "EntityCommonStockSharesOutstanding"), ("us-gaap", "CommonStockSharesOutstanding")]
WEIGHTED_SHARES = ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"]


def _d(s: str) -> dt.date:
    return dt.date.fromisoformat(s[:10])


def _days(p: dict) -> int | None:
    if not p.get("start"):
        return None
    return (_d(p["end"]) - _d(p["start"])).days


class Facts:
    """Wraps one company's companyfacts JSON."""

    def __init__(self, companyfacts: dict):
        self.raw = companyfacts or {}
        self.name = self.raw.get("entityName", "")
        f = self.raw.get("facts") or {}
        self.gaap: dict = f.get("us-gaap") or {}
        self.dei: dict = f.get("dei") or {}

    # --- raw access -------------------------------------------------------------------
    def points(self, tag: str, unit: str = "USD", taxonomy: str = "us-gaap") -> list[dict]:
        src = self.dei if taxonomy == "dei" else self.gaap
        return list(((src.get(tag) or {}).get("units") or {}).get(unit) or [])

    def filing_dates(self) -> list[dt.date]:
        """Every date on which a filing added XBRL facts (when fundamentals can change)."""
        out: set[str] = set()
        for src in (self.gaap, self.dei):
            for tag in src.values():
                for pts in (tag.get("units") or {}).values():
                    out.update(p["filed"] for p in pts if p.get("filed"))
        return sorted(_d(x) for x in out)

    @staticmethod
    def _known(points: list[dict], d: dt.date) -> list[dict]:
        iso = d.isoformat()
        return [p for p in points if p.get("filed", "9999") <= iso]

    @staticmethod
    def _latest_per_period(points: list[dict]) -> dict[tuple, dict]:
        """One value per (start, end): the most recently filed (restatements win)."""
        best: dict[tuple, dict] = {}
        for p in points:
            k = (p.get("start"), p["end"])
            if k not in best or p["filed"] > best[k]["filed"]:
                best[k] = p
        return best

    # --- annual flows -------------------------------------------------------------------
    def annual(self, tags: list[str], d: dt.date) -> dict[str, Any]:
        """Latest and previous fiscal-year values known on day d (tag order breaks ties)."""
        cands = []
        for rank, tag in enumerate(tags):
            pts = [p for p in self._known(self.points(tag), d) if (_days(p) or 0) in range(300, 381)]
            for p in self._latest_per_period(pts).values():
                cands.append((p["end"], rank, p))
        if not cands:
            return {}
        cands.sort(key=lambda x: (x[0], -x[1]), reverse=True)
        by_end: dict[str, dict] = {}
        for end, _, p in cands:
            by_end.setdefault(end, p)
        ends = sorted(by_end, reverse=True)
        out = {"val": by_end[ends[0]]["val"], "end": ends[0], "filed": by_end[ends[0]]["filed"]}
        for e in ends[1:]:
            if 300 <= (_d(ends[0]) - _d(e)).days <= 430:
                out["prev"] = by_end[e]["val"]
                break
        return out

    # --- balance sheet -------------------------------------------------------------------
    def instant(self, tags: list[str], d: dt.date, unit: str = "USD", max_age_days: int = 280,
                taxonomy: str = "us-gaap") -> dict[str, Any]:
        cands = []
        for rank, tag in enumerate(tags):
            for p in self._known(self.points(tag, unit, taxonomy), d):
                if p.get("start"):
                    continue
                if (d - _d(p["end"])).days > max_age_days:
                    continue
                cands.append((p["end"], -rank, p["filed"], p))
        if not cands:
            return {}
        cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        p = cands[0][3]
        return {"val": p["val"], "end": p["end"], "filed": p["filed"]}

    def shares(self, d: dt.date) -> dict[str, Any]:
        """Shares outstanding known on day d: cover-page count first (most current)."""
        best = None
        for taxonomy, tag in SHARES:
            for p in self._known(self.points(tag, "shares", taxonomy), d):
                if (d - _d(p["end"])).days > 280 or not p.get("val") or p["val"] <= 0:
                    continue
                key = (p["filed"], p["end"])
                if best is None or key > best[0]:
                    best = (key, p)
            if best:
                break
        if best:
            return {"val": best[1]["val"], "end": best[1]["end"], "filed": best[1]["filed"]}
        # multi-class filers: per-class counts are dimensional and missing here; use the EPS count
        for tag in WEIGHTED_SHARES:
            pts = [p for p in self._known(self.points(tag, "shares"), d)
                   if (_days(p) or 0) in range(80, 101) and (d - _d(p["end"])).days <= 280]
            if pts:
                p = max(pts, key=lambda x: (x["end"], x["filed"]))
                return {"val": p["val"], "end": p["end"], "filed": p["filed"], "source": tag}
        return {}

    # --- quarterly flows --------------------------------------------------------------------
    def quarters(self, tags: list[str], d: dt.date) -> dict[str, dict]:
        """3-month values known on day d keyed by quarter end (ISO). Q4 is derived as the fiscal
        year less the nine-month year-to-date when only the 10-K reports it. Tag priority is per
        quarter, so a recast continuing-operations figure beats net income for the same period.
        For profit tags, net income has discontinued operations taken out when the filing reports
        them, so a disposal or deconsolidation gain never counts as profit."""
        out = self._quarters_raw(tags, d)
        if any(t in NET_TAGS for t in tags):
            disc = self._quarters_raw(DISC_Q, d)
            for end, v in out.items():
                base = v["tag"].split(" ")[0]
                if base in NET_TAGS and end in disc and disc[end]["val"]:
                    v["val"] -= disc[end]["val"]
                    v["tag"] = f"{v['tag']} less discontinued ops"
        return out

    def _quarters_raw(self, tags: list[str], d: dt.date) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for rank, tag in enumerate(tags):
            pts = self._latest_per_period(self._known(self.points(tag), d))
            q3m = {k: p for k, p in pts.items() if (_days(p) or 0) in range(80, 101)}
            for (_, end), p in q3m.items():
                if end not in out or out[end]["rank"] > rank:
                    out[end] = {"val": p["val"], "filed": p["filed"], "tag": tag, "rank": rank}
            fys = {k: p for k, p in pts.items() if (_days(p) or 0) in range(300, 381)}
            nines = {k: p for k, p in pts.items() if (_days(p) or 0) in range(260, 291)}
            for (start, end), fy in fys.items():
                if end in out and out[end]["rank"] <= rank:
                    continue
                nine = next((p for (s, _), p in nines.items() if s == start), None)
                if nine is None:
                    continue
                out[end] = {"val": fy["val"] - nine["val"], "filed": max(fy["filed"], nine["filed"]),
                            "tag": tag + " (FY less 9M)", "rank": rank}
        return dict(sorted(out.items(), reverse=True))

    @staticmethod
    def year_ago(qs: dict[str, dict], end: str) -> dict | None:
        e = _d(end)
        for k, v in qs.items():
            if 350 <= (e - _d(k)).days <= 380:
                return v
        return None

    # --- the row the live screens see ----------------------------------------------------------
    def fundamentals_row(self, d: dt.date) -> dict[str, Any]:
        """Same columns as SEC.fundamentals() for one company, as known on day d."""
        row: dict[str, Any] = {}
        for name, tags in ANNUAL.items():
            a = self.annual(tags, d)
            if a:
                row[name], row[f"{name}_end"] = a["val"], a["end"]
                if "prev" in a:
                    row[f"{name}_prev"] = a["prev"]
        for name, tags in INSTANT.items():
            unit = UNITS.get(name, "USD")
            v = self.shares(d) if name == "shares" else self.instant(tags, d, unit)
            if v:
                row[name], row[f"{name}_end"] = v["val"], v["end"]
        if "liabilities" not in row and {"liab_and_equity", "equity"} <= row.keys():
            row["liabilities"] = row["liab_and_equity"] - row["equity"]
        parts = [row[c] for c in ("debt_noncurrent", "debt_current") if c in row]
        if "debt_total" in row:
            row["debt"] = max([row["debt_total"]] + ([sum(parts)] if parts else []))
        elif parts:
            row["debt"] = sum(parts)
        return row
