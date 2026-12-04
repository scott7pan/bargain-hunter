"""Collect raw deal filings (main document + press releases) for parser development and tests."""
from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path

from ..data.sec import SEC
from ..util import log

# phrases that identify hard-fair-value events; shared with the events screen
DEAL_SEARCHES = [
    ("odd_lot_tender", '"odd lot"', ["SC TO-I", "SC TO-I/A"]),
    ("dutch_tender", '"modified Dutch auction"', ["SC TO-I"]),
    ("third_party_tender", '"offer to purchase"', ["SC TO-T"]),
    ("merger_agreement", '"Agreement and Plan of Merger"', ["8-K"]),
    ("liquidation", '"plan of complete liquidation"', ["8-K", "PRE 14A", "DEF 14A"]),
    ("liquidation", '"plan of liquidation and dissolution"', ["8-K", "PRE 14A", "DEF 14A"]),
    ("liquidation", '"plan of liquidation"', ["PRE 14A", "DEF 14A"]),
    ("liquidation", '"plan of dissolution"', ["PRE 14A", "DEF 14A"]),
]

LITIGATION_SEARCHES = [
    ("litigation", '"jury verdict"', ["8-K"]),
    ("litigation", '"jury returned a verdict"', ["8-K"]),
    ("litigation", '"arbitration award"', ["8-K"]),
    ("litigation", '"arbitral award"', ["8-K"]),
    ("litigation", '"final written decision"', ["8-K"]),
    ("litigation", '"entered final judgment"', ["8-K"]),
    ("litigation", '"Court of Appeals for the Federal Circuit"', ["8-K"]),
    ("litigation", '"specific performance"', ["8-K"]),
    ("litigation", '"purported termination"', ["8-K"]),
]


def filing_bundle(sec: SEC, cik: str, adsh: str, form: str, max_chars: int = 60_000) -> dict:
    """Main document plus press-release and offer-document exhibits of one filing, as text."""
    docs = sec.filing_documents(cik, adsh)
    texts = {}
    for d in docs:
        t = d["type"].upper()
        if t == form.upper() or t.startswith("EX-99") or t.startswith("EX-(A)(1)") or t.startswith("EX-2"):
            if d["document"].lower().endswith((".htm", ".html", ".txt")):
                cap = 150_000 if t.startswith("EX-2") or t.startswith("EX-(A)(1)(A)") else max_chars
                try:
                    texts[f"{t}|{d['document']}"] = sec.filing_text(d["url"], cap)
                except Exception as e:  # best effort
                    log.debug("doc %s: %s", d["url"], e)
    return {"documents": [{k: d[k] for k in ("type", "document", "description")} for d in docs], "texts": texts}


def collect(sec: SEC, start: dt.date, end: dt.date, out: Path, limit_per_search: int = 200,
            kind: str = "deals") -> int:
    seen: set[str] = set()
    n = 0
    searches = LITIGATION_SEARCHES if kind == "litigation" else DEAL_SEARCHES
    with gzip.open(out, "wt") as f:
        for sub, query, forms in searches:
            hits = sec.search(query, forms, start, end, max_pages=max(1, limit_per_search // 100))
            for h in hits[:limit_per_search]:
                if h.adsh in seen or not h.cik:
                    continue
                seen.add(h.adsh)
                rec = {"sub": sub, "adsh": h.adsh, "cik": h.cik, "all_ciks": h.all_ciks, "name": h.name,
                       "tickers": h.tickers, "form": h.form, "file_date": h.file_date, "hit_url": h.url}
                rec.update(filing_bundle(sec, h.cik, h.adsh, h.form))
                f.write(json.dumps(rec) + "\n")
                n += 1
                if n % 25 == 0:
                    log.info("samples: %d filings", n)
    log.info("samples: %d filings written to %s", n, out)
    return n
