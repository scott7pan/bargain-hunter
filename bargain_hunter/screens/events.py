"""Corporate events from EDGAR full-text search: tender offers (odd-lot,
Dutch auction, third-party), merger agreements, liquidations, spin-offs,
bankruptcy emergences, activist 13Ds. Where a per-share price appears in the
filing, the screen computes the spread to the current price."""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter

from ..util import log, pct
from .base import Candidate, Context, screen

SEARCHES = [
    # subtype, query, forms, prior score, hard fair value?
    ("odd_lot_tender", '"odd lot"', ["SC TO-I", "SC TO-I/A"], 0.80, True),
    ("dutch_tender", '"modified Dutch auction"', ["SC TO-I"], 0.50, True),
    ("third_party_tender", '"offer to purchase"', ["SC TO-T"], 0.60, True),
    ("merger_agreement", '"Agreement and Plan of Merger"', ["8-K"], 0.55, True),
    # 8-Ks only with the full phrase: "plan of liquidation" alone matches debt indentures and
    # subsidiaries' wind-downs (a false MARA hit on 3 Dec 2026); proxies asking holders to approve
    # a liquidation are specific enough with the short phrase.
    ("liquidation", '"plan of complete liquidation"', ["8-K", "PRE 14A", "DEF 14A"], 0.70, True),
    ("liquidation", '"plan of liquidation and dissolution"', ["8-K", "PRE 14A", "DEF 14A"], 0.70, True),
    ("liquidation", '"plan of liquidation"', ["PRE 14A", "DEF 14A"], 0.70, True),
    ("liquidation", '"plan of dissolution"', ["PRE 14A", "DEF 14A"], 0.70, True),
    ("spinoff", '"spin-off"', ["10-12B", "10-12B/A"], 0.60, False),
    ("reorg_emergence", '"emerged from chapter 11"', ["8-K"], 0.60, False),
    ("activist_13d", '"strategic alternatives"', ["SCHEDULE 13D", "SC 13D"], 0.50, False),
]

QUESTIONS = {
    "odd_lot_tender": ["Price range, expiry date, conditions; can a holder of <100 shares tender at the max price?",
                       "Expected return per odd lot after commissions; is buying 99 shares today worth it?"],
    "dutch_tender": ["Price range and size vs float; likely clearing price; proration risk."],
    "third_party_tender": ["Offer price, financing, conditions, minimum tender, regulatory approvals, expiry.",
                           "Spread vs probability of completion and time to close; annualised return."],
    "merger_agreement": ["Consideration (cash/stock/CVR), expected close, approvals (HSR, CFIUS, EU), "
                         "termination fees, financing.", "Spread, annualised return and downside if it breaks."],
    "liquidation": ["Estimated distributions per share, timing, wind-down costs and contingent liabilities.",
                    "Price vs expected distributions; IRR under base and slow cases."],
    "spinoff": ["Which shareholders will be forced sellers (index/size mismatch)? Spin-co leverage and "
                "management incentives.", "When-issued trading date and parent/spin-co valuation."],
    "reorg_emergence": ["New capital structure, share count, post-reorg equity value vs EV of peers; "
                        "who received the shares (creditors likely to sell)?"],
    "activist_13d": ["Who is the activist, track record, stake size, demands; likelihood of a sale or breakup."],
}

PRICE_RE = re.compile(r"\$\s?(\d{1,4}(?:,\d{3})*(?:\.\d{1,4})?)\s+(?:in cash\s+)?per\s+(?:share|Share)")


def _offer_price(text: str) -> float | None:
    vals = [float(v.replace(",", "")) for v in PRICE_RE.findall(text[:120_000])]
    vals = [v for v in vals if 0.05 <= v <= 5000]
    if not vals:
        return None
    return Counter(vals).most_common(1)[0][0]


@screen("events")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("events")
    end = ctx.asof + dt.timedelta(days=1)
    start = ctx.asof - dt.timedelta(days=int(p.get("lookback_days", 4)))
    seen: set[tuple[str, str]] = set()
    out: list[Candidate] = []
    for sub, query, forms, prior, hard_search in SEARCHES:
        hits = ctx.sec.search(query, forms, start, end, max_pages=2)
        for h in hits:
            hard = hard_search  # per filing: the price guard below can turn it off for this hit only
            if (sub, h.adsh) in seen or (sub, h.cik) in seen:
                continue
            seen.update({(sub, h.adsh), (sub, h.cik)})
            ticker = h.tickers[0] if h.tickers else ctx.ticker_for(h.cik)
            if sub == "activist_13d":
                # ciks holds both filer and subject company; keep the listed one
                listed = [c for c in (h.all_ciks or []) if ctx.ticker_for(c)]
                if listed:
                    ticker = ctx.ticker_for(listed[0])
            close = ctx.close(ticker) if ticker else None
            if ticker is None or close is None:
                if sub != "spinoff":  # spin-cos are often not trading yet
                    continue
            metrics = {"form": h.form, "file_date": h.file_date, "close": close, "filing": h.url}
            headline = f"{h.form} filed {h.file_date}"
            score = prior
            quick_fv = None
            if hard and h.url and sub != "liquidation":
                try:
                    px = _offer_price(ctx.sec.filing_text(h.url, 150_000))
                except Exception as e:  # filing fetch is best effort
                    log.debug("filing text %s: %s", h.url, e)
                    px = None
                if px and close and not (0.7 <= px / close <= 2.0):
                    # an offer 30% below or 2x above the price is usually the other party's price
                    # (an acquirer's 8-K quoting the target's deal price): don't call it a spread
                    metrics.update({"offer_price_found": px, "spread_suspect": True})
                    headline += f"; ${px:g}/sh in the filing vs ${close:.2f} (likely the other party's price)"
                    hard = False
                elif px and close:
                    spread = px / close - 1
                    metrics.update({"offer_price": px, "spread": spread})
                    headline += f"; ${px:g}/sh vs ${close:.2f} ({pct(spread, 1)} spread)"
                    quick_fv = px
                    if sub in ("odd_lot_tender", "third_party_tender", "merger_agreement", "dutch_tender"):
                        if spread < 0.005:
                            score *= 0.4   # no spread left (or price is a premium already captured)
                        elif spread > 0.04:
                            score = min(1.0, score + 0.2)
            out.append(Candidate(
                module="events", key=f"{sub}-{ticker or h.cik}", tickers=[ticker] if ticker else [],
                name=h.name, cik=int(h.cik) if h.cik else None, subtype=sub,
                headline=f"{sub.replace('_', ' ')}: {headline}", score=score, metrics=metrics,
                hard_fv=hard, quick_fv=quick_fv, links=[h.url] if h.url else [],
                questions=QUESTIONS.get(sub, []),
                instruments=["stock"] if hard else ["stock", "leaps", "cash_secured_put"]))
    out.sort(key=lambda c: c.score, reverse=True)
    return out[: int(p.get("top_n", 15))]
