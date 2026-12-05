"""Corporate events from EDGAR full-text search: tender offers (odd-lot,
Dutch auction, third-party), merger agreements, liquidations, spin-offs,
bankruptcy emergences, activist 13Ds. Where a per-share price appears in the
filing, the screen computes the spread to the current price."""
from __future__ import annotations

import datetime as dt

from ..deals import book
from ..deals import terms as dt_terms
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
    # litigation outcomes large relative to the company (jury verdicts, awards, judgments, PTAB, appeals)
    ("litigation", '"jury verdict"', ["8-K"], 0.55, False),
    ("litigation", '"returned a verdict"', ["8-K"], 0.55, False),
    ("litigation", '"arbitration award"', ["8-K"], 0.55, False),
    ("litigation", '"arbitral award"', ["8-K"], 0.55, False),
    ("litigation", '"final judgment"', ["8-K"], 0.55, False),
    ("litigation", '"final written decision"', ["8-K"], 0.55, False),
    ("litigation", '"Court of Appeals for the Federal Circuit"', ["8-K"], 0.55, False),
    ("litigation", '"specific performance"', ["8-K"], 0.60, False),          # targets suing to force a deal to close
    ("litigation", '"purported termination"', ["8-K"], 0.60, False),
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
    "litigation": ["Who won what: the ruling, the amount (compensatory, enhanced, interest), and what is still open "
                   "(post-trial motions, appeal, remand, collection).",
                   "Decision tree: probability each stage holds, time to cash, the counterparty's ability to pay, the "
                   "share going to a funder or contingency lawyers, tax; compare the expected value per share with "
                   "the price move since the ruling."],
}

DEAL_SUBS = {"odd_lot_tender", "dutch_tender", "third_party_tender", "merger_agreement", "liquidation"}


def deal_texts(sec, h, max_docs: int = 5, include_hit: bool = True) -> tuple[list[str], int]:
    """Main document and press releases first (their count is returned), then the merger
    agreement or offer document, then the matching document itself if not already read."""
    docs = sec.filing_documents(h.cik, h.adsh) if h.cik and h.adsh else []
    base = h.form.split("/")[0].upper()
    main = [d for d in docs if d["type"].upper().split("/")[0] == base][:1]
    press = [d for d in docs if d["type"].upper().startswith("EX-99") and "(A)(1)" not in d["type"].upper()][:2]
    other = [d for d in docs if d["type"].upper().startswith(("EX-2.1", "EX-99.(A)(1)(A)", "EX-99.(A)(1)(I)"))][:1]
    chosen = [d for d in main + press + other if d["document"].lower().endswith((".htm", ".html", ".txt"))]
    texts = []
    for d in chosen[:max_docs]:
        cap = 150_000 if d in other else 60_000
        try:
            texts.append(sec.filing_text(d["url"], cap))
        except Exception as e:  # best effort
            log.debug("doc %s: %s", d["url"], e)
    n_main = min(len(texts), len(main) + len(press))
    if include_hit and h.url and h.url not in {d["url"] for d in chosen}:
        try:
            texts.append(sec.filing_text(h.url, 150_000))
        except Exception as e:
            log.debug("hit doc %s: %s", h.url, e)
    if not chosen and texts:
        n_main = 1
    return texts, max(n_main, 1)


def _unaffected(ctx: Context, ticker: str, file_date: str, sessions_before: int = 5) -> float | None:
    """Close a week before the filing: announcements precede the 8-K by up to four business days."""
    store = getattr(ctx, "store", None)
    if store is None:
        return None
    try:
        start = (dt.date.fromisoformat(file_date) - dt.timedelta(days=30)).isoformat()
        hist = store.history(ticker, start=start)
    except Exception:
        return None
    if hist is None or hist.empty:
        return None
    before = hist[hist.index.strftime("%Y-%m-%d") < file_date]
    if len(before) < sessions_before:
        return None
    return float(before["close"].iloc[-sessions_before])


def _next_open(ctx: Context, ticker: str, after: str) -> tuple[str, float] | None:
    store = getattr(ctx, "store", None)
    if store is None:
        return None
    try:
        hist = store.history(ticker, start=after)
    except Exception:
        return None
    if hist is None or hist.empty:
        return None
    later = hist[hist.index.strftime("%Y-%m-%d") > after]
    if later.empty:
        return None
    o = later["open"].iloc[0] if "open" in later and later["open"].iloc[0] == later["open"].iloc[0] else later["close"].iloc[0]
    return later.index[0].strftime("%Y-%m-%d"), float(o)


def _target_ticker(ctx: Context, sub: str, h, tm: dt_terms.Terms) -> tuple[str | None, str | None]:
    """(ticker of the security to own, acquirer ticker for stock deals)."""
    own = h.tickers[0] if h.tickers else (ctx.ticker_for(h.cik) or (tm.trading_symbols[0] if tm.trading_symbols else None))
    listed_others = [t for t in tm.counter_tickers if t != own and ctx.close(t) is not None]
    if sub == "merger_agreement":
        if tm.role == "acquirer":
            target, acq = (listed_others[0] if listed_others else None), own
        else:
            target, acq = own, (listed_others[0] if listed_others else None)
        # stock deals: arbitrage pins the target near ratio x acquirer price, so prices tell
        # which side is which when the text was ambiguous
        if tm.ratio and target and acq:
            pt, pa = ctx.close(target), ctx.close(acq)
            if pt and pa:
                fit = abs((tm.cash or 0) + tm.ratio * pa - pt) / pt
                swapped = abs((tm.cash or 0) + tm.ratio * pt - pa) / pa
                if swapped < fit and swapped < 0.25:
                    target, acq = acq, target
        return target, acq
    if sub == "third_party_tender" and ctx.close(own or "") is None:
        for c in h.all_ciks or []:
            t = ctx.ticker_for(c)
            if t and ctx.close(t) is not None:
                return t, None
    return own, None


# deal value / price inside these bands counts as a firm spread; outside, the research checks it
HARD_BAND = {"merger": (0.8, 1.35), "tender": (0.8, 1.5), "liquidation": (0.5, 3.0)}
TENDER_DEFAULT_DAYS = 35         # an offer runs at least 20 business days; most close within 5 weeks


def _deal_score(prior: float, econ: dict, tm: dt_terms.Terms, mcap: float | None) -> float:
    sp, xs = econ.get("spread"), econ.get("excess_vs_tbill")
    if sp is None:
        return prior * 0.8
    s = prior
    if sp < 0.005:
        s *= 0.4                                   # nothing left to earn
    elif xs is not None and 0.02 <= xs <= 0.6:
        s = s + 0.2 + min(xs, 0.3)                 # annualised excess over T-bills
    elif xs is not None and xs > 0.6:
        s = s + 0.1                                # the market doubts the deal: research the risk
    if tm.kind == "tender" and tm.odd_lot and econ.get("spread_high", 0) > 0.01:
        s += 0.15                                  # odd-lot holders are not prorated
    if mcap and mcap < 1e9:
        s += 0.05                                  # small deals: less arbitrage capital
    return min(1.0, s)


def _deal_headline(d: dict, tm: dt_terms.Terms, econ: dict) -> str:
    bits = []
    if tm.kind == "tender" and tm.price_low:
        bits.append(f"${tm.price_low:g}-{tm.price_high:g} range" + (", odd-lot priority" if tm.odd_lot else ""))
    elif tm.kind == "liquidation" and tm.dist_low:
        bits.append(f"distributions ${tm.dist_low:g}" + (f"-{tm.dist_high:g}" if tm.dist_high and tm.dist_high != tm.dist_low else "") + "/sh")
    else:
        terms = []
        if tm.cash:
            terms.append(f"${tm.cash:g} cash")
        if tm.ratio:
            terms.append(f"{tm.ratio:g}x {d.get('acq_ticker') or 'acquirer'}")
        if tm.cvr:
            terms.append("CVR")
        if terms:
            bits.append(" + ".join(terms))
    if d.get("last_close"):
        bits.append(f"vs ${d['last_close']:.2f}")
    if econ.get("spread") is not None:
        bits.append(f"spread {pct(econ['spread'], 1)}")
        if econ.get("ann_return") is not None:
            bits.append(f"{pct(econ['ann_return'], 0)}/yr over {econ['days']}d" + (" (timing assumed)" if econ.get("days_assumed") else ""))
    if tm.kind == "tender" and econ.get("deal_value") and d.get("last_close"):
        gain = 99 * (econ["deal_value"] - d["last_close"])
        if tm.odd_lot and gain > 0:
            bits.append(f"odd lot: 99 shares accepted in full, about ${gain:,.0f} per account at the low end")
        elif tm.price_low:
            bits.append("larger holdings are prorated")
    if econ.get("downside") is not None:
        bits.append(f"downside to pre-deal price {pct(econ['downside'], 0)}")
    if econ.get("implied_p_complete") is not None:
        bits.append(f"market-implied completion {pct(econ['implied_p_complete'], 0)}")
    return "; ".join(bits)


def _market_cap(ctx: Context, ticker: str) -> float | None:
    u = getattr(ctx, "universe", None)
    if u is None or "market_cap" not in u:
        return None
    m = u.loc[u["ticker"] == ticker, "market_cap"]
    return float(m.iloc[0]) if len(m) and m.iloc[0] == m.iloc[0] else None


def _original_deal_price(ctx: Context, ticker: str, cik, before: str, bk: dict | None = None) -> float | None:
    """Cash price of the merger a target is suing to enforce: from the deal book, else from the
    company's own earlier merger 8-Ks (enforcement filings rarely restate it)."""
    for d in (bk or {}).values():
        if d.get("ticker") == ticker and d.get("kind") == "merger" and d.get("terms", {}).get("cash"):
            return float(d["terms"]["cash"])
    if not cik:
        return None
    try:
        end = dt.date.fromisoformat(before)
        hits = ctx.sec.search('"Agreement and Plan of Merger"', ["8-K"], end - dt.timedelta(days=730), end,
                              max_pages=1, cik_filter=[int(cik)])
    except Exception as e:
        log.debug("original deal %s: %s", ticker, e)
        return None
    for h in sorted(hits, key=lambda h: h.file_date)[:4]:
        texts, n = deal_texts(ctx.sec, h)
        tm = dt_terms.parse_merger(texts, h.name, n) if texts else None
        if tm and tm.cash and tm.status in ("announced", "amended") and tm.role != "acquirer":
            return tm.cash
    return None


def _universe_set(ctx: Context, p: dict) -> set | None:
    u = getattr(ctx, "universe", None)
    if not p.get("deal_universe", True) or u is None or "in_universe" not in u:
        return None
    return set(u.loc[u["in_universe"].fillna(False).astype(bool), "ticker"])


def _litigation_candidate(ctx: Context, h, p: dict, prior: float, universe: set | None = None,
                          bk: dict | None = None) -> Candidate | None:
    ticker = h.tickers[0] if h.tickers else ctx.ticker_for(h.cik)
    close = ctx.close(ticker) if ticker else None
    if not ticker or close is None or (universe is not None and ticker not in universe):
        return None
    try:
        texts, n = deal_texts(ctx.sec, h)
    except Exception as e:
        log.debug("litigation texts %s: %s", h.url, e)
        return None
    lit = dt_terms.parse_litigation(texts, h.name, n)
    if not lit.fresh:
        return None
    mcap = _market_cap(ctx, ticker)
    if lit.event == "deal enforcement suit":
        lit.deal_price = lit.deal_price or _original_deal_price(ctx, ticker, h.cik, h.file_date, bk)
        if not lit.deal_price or lit.deal_price / close - 1 < 0.15:
            return None
        ratio = lit.deal_price / close - 1           # upside if the deal is enforced at its price
    else:
        ratio = lit.amount_usd / mcap if lit.amount_usd and mcap else None
    if ratio is None or ratio < float(p.get("litigation_min_ratio", 0.10)):
        return None
    pre = _unaffected(ctx, ticker, h.file_date, sessions_before=1)
    move = close / pre - 1 if pre else None
    if lit.event == "deal enforcement suit":
        bits = [lit.event, f"deal price ${lit.deal_price:g} vs ${close:.2f} ({pct(ratio, 0)} upside if enforced)"]
    else:
        bits = [f"{lit.event} ({lit.direction.replace('_', ' ')})", f"${lit.amount_usd / 1e6:,.0f}M = {pct(ratio, 0)} of market cap"]
    if move is not None:
        bits.append(f"stock {pct(move, 0)} since the day before the filing")
    if lit.funder:
        bits.append("litigation funding mentioned")
    if lit.appeal:
        bits.append("appeal or post-trial motions pending")
    return Candidate(
        module="events", key=f"litigation-{ticker}", tickers=[ticker], name=h.name, cik=int(h.cik) if h.cik else None,
        subtype="litigation", headline=f"litigation: {h.form} {h.file_date}; " + "; ".join(bits),
        score=min(1.0, prior + min(0.35, ratio)), metrics={"close": close, "market_cap": mcap, "amount_to_mcap": ratio,
                                                           "move_since_ruling": move, "filing": h.url, **lit.to_dict()},
        hard_fv=False, links=[h.url] if h.url else [], questions=QUESTIONS["litigation"],
        instruments=["stock", "leaps", "cash_secured_put"])


@screen("events")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("events")
    end = ctx.asof + dt.timedelta(days=1)
    start = ctx.asof - dt.timedelta(days=int(p.get("lookback_days", 4)))
    out: list[Candidate] = []
    use_book = bool(p.get("deal_book", True)) and getattr(ctx, "store", None) is not None
    bk = book.load() if use_book else {}
    pages = 2
    if use_book and not bk:   # first run: seed the book with deals announced over the last few months
        start = ctx.asof - dt.timedelta(days=int(p.get("seed_lookback_days", 90)))
        pages = 4
        log.info("events: seeding the deal book from %s", start)
    hits = []
    for sub, query, forms, prior, hard_search in SEARCHES:
        for h in ctx.sec.search(query, forms, start, end, max_pages=pages):
            hits.append((sub, prior, hard_search, h))
    hits.sort(key=lambda x: x[3].file_date, reverse=True)       # newest first: a completion beats the announcement
    universe = _universe_set(ctx, p)
    seen: set[tuple[str, str]] = set()
    decided: set[str] = set()
    fresh: dict[str, dict] = {}
    per_ticker: dict[str, int] = {}
    priors = {sub: prior for sub, _, _, prior, _ in SEARCHES}
    for sub, prior, hard_search, h in hits:
        if sub in DEAL_SUBS:
            if (sub, h.adsh) in seen or per_ticker.get(f"{sub}-{h.cik}", 0) >= 3:
                continue
            seen.add((sub, h.adsh))
            per_ticker[f"{sub}-{h.cik}"] = per_ticker.get(f"{sub}-{h.cik}", 0) + 1
            try:
                texts, n_main = deal_texts(ctx.sec, h)
            except Exception as e:
                log.debug("deal texts %s: %s", h.url, e)
                texts, n_main = [], 1
            tm = dt_terms.parse(sub, texts, h.name, n_main) if texts else dt_terms.Terms(kind=book.KIND[sub], status="unverified")
            ticker, acq = _target_ticker(ctx, sub, h, tm)
            if not ticker:
                log.info("events: %s %s skipped (%s, role %s, no listed target)", sub, h.name, tm.status, tm.role)
                continue
            if tm.status in ("completed", "terminated"):
                book.signal(bk, sub, ticker, tm.status, h.file_date)
                decided.add(ticker)
                continue
            if not tm.live or ticker in decided or ctx.close(ticker) is None:
                why = tm.status if not tm.live else "a newer filing completed or ended it" if ticker in decided else "no price"
                log.info("events: %s %s skipped (%s)", sub, ticker, why)
                continue
            filing = {"form": h.form, "file_date": h.file_date, "adsh": h.adsh, "url": h.url}
            d = book.upsert(bk, sub=sub, ticker=ticker, cik=int(h.cik) if h.cik else None, name=h.name, tm=tm,
                            filing=filing, asof=ctx.asof, acq_ticker=acq,
                            unaffected=_unaffected(ctx, ticker, h.file_date), r=ctx.r)
            fresh[book.key(sub, ticker)] = d
            continue
        if sub == "litigation":
            if (sub, h.adsh) in seen or (sub, h.cik) in seen:
                continue
            seen.update({(sub, h.adsh), (sub, h.cik)})
            c = _litigation_candidate(ctx, h, p, prior, universe, bk)
            if c:
                out.append(c)
            continue
        # soft events: spin-offs, emergences, activist 13Ds
        if (sub, h.adsh) in seen or (sub, h.cik) in seen:
            continue
        seen.update({(sub, h.adsh), (sub, h.cik)})
        ticker = h.tickers[0] if h.tickers else ctx.ticker_for(h.cik)
        if sub == "activist_13d":
            listed = [c for c in (h.all_ciks or []) if ctx.ticker_for(c)]
            if listed:
                ticker = ctx.ticker_for(listed[0])
        close = ctx.close(ticker) if ticker else None
        if (ticker is None or close is None) and sub != "spinoff":   # spin-cos are often not trading yet
            continue
        out.append(Candidate(
            module="events", key=f"{sub}-{ticker or h.cik}", tickers=[ticker] if ticker else [],
            name=h.name, cik=int(h.cik) if h.cik else None, subtype=sub,
            headline=f"{sub.replace('_', ' ')}: {h.form} filed {h.file_date}", score=prior,
            metrics={"form": h.form, "file_date": h.file_date, "close": close, "filing": h.url},
            hard_fv=False, links=[h.url] if h.url else [], questions=QUESTIONS.get(sub, []),
            instruments=["stock", "leaps", "cash_secured_put"]))

    # every open deal in the book (new tonight or carried from earlier nights), priced tonight
    if use_book:
        book.reprice(bk, ctx.asof, ctx.close, lambda t, after: _next_open(ctx, t, after), ctx.r)
        book.save(bk)
        deals = [d for d in bk.values() if d.get("status") == "open"]
    else:
        for d in fresh.values():
            tm = book.terms_of(d)
            px = ctx.close(d["ticker"])
            if px:
                d["last_close"] = px
                d["econ"] = {k: v for k, v in dt_terms.economics(
                    tm, px, ctx.asof, d.get("unaffected"), ctx.close(d["acq_ticker"]) if d.get("acq_ticker") else None,
                    ctx.r).items() if v is not None}
        deals = list(fresh.values())
    in_universe = universe
    for d in deals:
        tm, econ = book.terms_of(d), d.get("econ", {})
        if not tm.live or not d.get("last_close"):
            continue
        if in_universe is not None and d["ticker"] not in in_universe:
            continue                                # kept in the book for the statistics, not researched
        sub = d["sub"]
        launched = d["filings"][0].get("file_date", d["first_seen"]) if d.get("filings") else d["first_seen"]
        if tm.kind == "tender" and not tm.expires and launched < (ctx.asof - dt.timedelta(days=TENDER_DEFAULT_DAYS)).isoformat():
            continue                                # no stated expiry and older than a normal offer period
        v, px = econ.get("deal_value"), d["last_close"]
        lo, hi = HARD_BAND.get(tm.kind, (0.7, 2.0))
        hard = bool(v) and lo <= v / px <= hi and (tm.kind != "liquidation" or tm.dist_low is not None)
        metrics = {"close": px, **{k: v_ for k, v_ in econ.items()}, "terms": tm.to_dict(),
                   "first_seen": d["first_seen"], "filings": d["filings"][-3:], "book_key": book.key(sub, d["ticker"])}
        if v:
            metrics["offer_price"] = v
        if v and not hard:
            metrics["spread_suspect"] = True        # e.g. an acquirer's 8-K quoting another price
        new = book.key(sub, d["ticker"]) in fresh
        last = d["filings"][-1] if d["filings"] else {}
        head = _deal_headline(d, tm, econ)
        score = _deal_score(priors.get(sub, 0.55), econ, tm, None) if hard else priors.get(sub, 0.55) * 0.8
        if not new:
            score *= 0.9                            # carried deals already had their first look
        out.append(Candidate(
            module="events", key=f"{sub}-{d['ticker']}", tickers=[d["ticker"]], name=d["name"],
            cik=d.get("cik"), subtype=sub,
            headline=f"{sub.replace('_', ' ')}: {last.get('form', '')} {last.get('file_date', '')}"
                     + ("" if new else f" (in book since {d['first_seen']})") + (f"; {head}" if head else ""),
            score=score, metrics=metrics, hard_fv=hard, quick_fv=v if hard else None,
            links=[f["url"] for f in d["filings"][-3:] if f.get("url")], questions=QUESTIONS.get(sub, []),
            instruments=["stock"] if hard else ["stock", "leaps", "cash_secured_put"]))
    # one candidate per security: a two-step deal files both a tender offer and a merger agreement
    out.sort(key=lambda c: c.score, reverse=True)
    best, seen_t = [], set()
    for c in out:
        t = c.tickers[0] if c.tickers else c.key
        if c.subtype in DEAL_SUBS and t in seen_t:
            continue
        if c.subtype in DEAL_SUBS:
            seen_t.add(t)
        best.append(c)
    return best[: int(p.get("top_n", 15))]
