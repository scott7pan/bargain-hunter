"""Nightly pipeline: data -> screens -> shortlist -> research packs."""
from __future__ import annotations

import datetime as dt
import time
from typing import Any

import pandas as pd

from ..config import Config
from ..data import prices
from ..data.http import Http, HttpError
from ..data.sec import SEC
from ..data.store import Store
from ..screens import base, universe
from ..util import LEDGER, QUEUE, STATE, dump_json, last_trading_day, load_json, log
from . import packs

INSIDER_URL = "https://scott7pan.github.io/insider-monitor/data.json"


def build_context(cfg: Config, asof: dt.date | None = None, update: bool = True) -> base.Context:
    http = Http(cfg.sec_user_agent)
    sec = SEC(http)
    store = Store()
    asof = last_trading_day(asof)
    tick = sec.tickers()
    listed = universe.listed_tickers(tick, cfg)
    if update:
        st = prices.update_prices(store, http, list(listed["ticker"]) + universe.EXTRA_TICKERS,
                                  cfg.massive_key, asof)
        log.info("prices: %s", st)
    stats = store.snapshot_stats((asof - dt.timedelta(days=5 * 365 + 10)).isoformat())
    fund = sec.fundamentals(asof)
    fund = yahoo_shares(store, listed, stats, fund, cfg)
    uni = universe.build(tick, stats, fund, cfg, asof)
    r = prices.risk_free_rate(float(cfg.get_path("valuation.risk_free", 0.04)))
    ctx = base.Context(cfg=cfg, http=http, sec=sec, store=store, asof=asof, r=r, tickers=tick,
                       stats=stats, fundamentals=fund, universe=uni)
    ctx.shared["insider_scores"] = insider_scores(http, asof)
    return ctx


def yahoo_shares(store: Store, listed: pd.DataFrame, stats: pd.DataFrame, fund: pd.DataFrame,
                 cfg: Config) -> pd.DataFrame:
    """Last-resort share counts from Yahoo for liquid listed names that SEC data can't size:
    multi-class filers (V, BRK-B, HSY tag shares per class) and IFRS foreign filers (TSM, ASML).
    Cached 30 days; a nightly budget fills the backlog over a few nights."""
    budget = int(cfg.get_path("universe.yahoo_shares_budget", 300))
    if budget <= 0 or fund.empty:
        return fund
    dv_min = float(cfg.get_path("universe.min_dollar_volume", 5e5))
    have = set(fund.loc[fund["shares"].notna(), "cik"]) if "shares" in fund else set()
    liq = listed.merge(stats[["dollar_vol_20d"]], left_on="ticker", right_index=True, how="inner")
    liq = liq[(liq["dollar_vol_20d"] >= dv_min) & ~liq["cik"].isin(have)]
    if "name" in liq:   # funds and ETFs (SPY, DIA, commodity trusts) are not companies to screen
        liq = liq[~liq["name"].astype(str).str.contains(r"\bETF\b|\bFUND\b|\bTRUST\b|SPDR|ISHARES|INDEX|PROSHARES",
                                                         case=False, regex=True)]
    liq = liq.sort_values("dollar_vol_20d", ascending=False).drop_duplicates("cik")
    fills: dict[int, float] = {}
    fetched = 0
    for _, r in liq.iterrows():
        key = f"yahoo_shares:{r['ticker']}"
        v = store.kv_get(key, max_age_days=30)
        if v is None:
            if fetched >= budget:
                continue
            fetched += 1
            try:
                import yfinance as yf
                v = float(yf.Ticker(r["ticker"]).fast_info.get("shares") or 0)
            except Exception:
                v = 0.0
            store.kv_set(key, v)
        if v and v > 0:
            fills[int(r["cik"])] = float(v)
    if fills:
        fund = fund.copy()
        if "shares" not in fund:
            fund["shares"] = float("nan")
        m = fund["shares"].isna() & fund["cik"].isin(fills)
        fund.loc[m, "shares"] = fund.loc[m, "cik"].map(fills)
        missing = [c for c in fills if c not in set(fund["cik"])]
        if missing:   # filers with no SEC fundamentals row at all (foreign IFRS filers)
            fund = pd.concat([fund, pd.DataFrame({"cik": missing, "shares": [fills[c] for c in missing]})],
                             ignore_index=True)
    log.info("shares: %d filled from Yahoo (%d fetched tonight, %d still to fetch)", len(fills), fetched,
             max(len(liq) - len(fills) - fetched, 0))
    return fund


def insider_scores(http: Http, asof: dt.date, days: int = 45) -> dict[str, float]:
    """Best recent CEO/CFO own-cash purchase score per ticker from insider-monitor."""
    try:
        j = http.get_json(INSIDER_URL, ttl=6 * 3600)
    except HttpError as e:
        log.info("insider overlay unavailable: %s", e)
        return {}
    if not j or j.get("demo"):
        return {}
    cut = (asof - dt.timedelta(days=days)).isoformat()
    best: dict[str, float] = {}
    for e in j.get("events", []):
        if (e.get("filed") or "") >= cut and e.get("ticker"):
            best[e["ticker"]] = max(best.get(e["ticker"], 0), float(e.get("score") or 0))
    return best


def _neglect(c: base.Candidate) -> float:
    """Lower traded value = more neglected. Unknown sorts last."""
    v = (c.metrics or {}).get("dollar_vol_20d") or (c.metrics or {}).get("market_cap")
    try:
        return float(v) if v is not None else float("inf")
    except (TypeError, ValueError):
        return float("inf")


def percentiles(cands: list[base.Candidate]) -> dict[str, float]:
    """Within-module percentile of each candidate's raw score (1.0 = the module's best)."""
    out: dict[str, float] = {}
    by_mod: dict[str, list[base.Candidate]] = {}
    for c in cands:
        by_mod.setdefault(c.module, []).append(c)
    for mod, cs in by_mod.items():
        # rank by score, ties to the more neglected name, so saturated modules still get an order
        ranked = sorted(cs, key=lambda c: (-c.score, _neglect(c)))
        n = len(ranked)
        for i, c in enumerate(ranked):
            out[c.id] = 1.0 - i / n
    return out


def shortlist(cands: list[base.Candidate], cfg: Config, asof: dt.date) -> list[base.Candidate]:
    """Diverse, de-duplicated shortlist with cooldown for recently researched ideas.

    Ranking: within-module percentile x module prior (+ confluence and hard-FV bonuses), ties broken
    toward neglected names. A few slots are reserved for hard-fair-value events with a positive
    spread, and the low-edge modules share a single slot."""
    sl = cfg.get_path("shortlist", {})
    hist = load_json(LEDGER / "researched.json", {})
    cooldown = int(sl.get("cooldown_days", 20))
    jump = float(sl.get("rescore_jump", 0.2))
    min_score = float(sl.get("min_score", 0.35))
    priors = sl.get("module_priors", {}) or {}
    max_packs = int(sl.get("max_packs", 12))
    cap = int(sl.get("per_module_cap", 4))
    shared = sl.get("shared_slot", {}) or {}
    shared_members = set(shared.get("members", []))
    shared_cap = int(shared.get("cap", 1))
    reserved = int(sl.get("reserved_hard_fv", 0))

    mods_by_ticker: dict[str, set[str]] = {}
    for c in cands:
        if c.tickers:
            mods_by_ticker.setdefault(c.tickers[0], set()).add(c.module)
    boost = float(sl.get("confluence_boost", 0.07))
    pct = percentiles(cands)

    def eff(c: base.Candidate) -> float:
        n = len(mods_by_ticker.get(c.tickers[0], ())) if c.tickers else 1
        return (float(priors.get(c.module, 0.8)) * pct.get(c.id, 0.5) + min(boost * (n - 1), 0.2)
                + (0.05 if c.hard_fv else 0))

    def in_shared(c: base.Candidate) -> bool:
        return c.module in shared_members or f"{c.module}:{c.subtype}" in shared_members

    def eligible(c: base.Candidate) -> bool:
        if c.score < min_score:
            return False
        prev = hist.get(c.id)
        if prev:
            age = (asof - dt.date.fromisoformat(prev["date"])).days
            if age < cooldown and c.score < prev.get("score", 0) + jump:
                return False
        return True

    order = sorted((c for c in cands if eligible(c)), key=lambda c: (-eff(c), _neglect(c)))
    picked: list[base.Candidate] = []
    per_mod: dict[str, int] = {}
    seen: set[str] = set()
    n_shared = 0

    def take(c: base.Candidate) -> bool:
        nonlocal n_shared
        tk = c.tickers[0] if c.tickers else c.key
        if tk in seen or per_mod.get(c.module, 0) >= cap:
            return False
        if in_shared(c) and n_shared >= shared_cap:
            return False
        picked.append(c)
        per_mod[c.module] = per_mod.get(c.module, 0) + 1
        seen.add(tk)
        n_shared += in_shared(c)
        return True

    # 1. reserved slots: hard-fair-value events whose spread to fair value is positive
    hard = [c for c in order if c.hard_fv and c.module == "events"
            and float((c.metrics or {}).get("spread") or 0) > 0]
    for c in hard:
        if sum(1 for p in picked if p.hard_fv) >= reserved:
            break
        take(c)
    # 2. everything else on the blended rank
    for c in order:
        if len(picked) >= max_packs:
            break
        if c in picked:
            continue
        take(c)
    return picked


def nightly(cfg: Config, asof: dt.date | None = None, only: list[str] | None = None,
            no_packs: bool = False) -> dict[str, Any]:
    t0 = time.time()
    ctx = build_context(cfg, asof)
    cands, report = base.run_all(ctx, only)
    day = ctx.asof.isoformat()
    qdir = QUEUE / day
    # all candidates (compact) for transparency and the watchdog digest
    dump_json({"date": day, "risk_free": ctx.r, "modules": report,
               "candidates": [c.to_dict() for c in sorted(cands, key=lambda c: c.score, reverse=True)]},
              qdir / "candidates.json")
    picks = shortlist(cands, cfg, ctx.asof)
    # other modules that flagged the same ticker become context for the pack
    by_ticker: dict[str, list[dict]] = {}
    for c in cands:
        for t in c.tickers[:1]:
            by_ticker.setdefault(t, []).append({"module": c.module, "subtype": c.subtype,
                                                "headline": c.headline, "score": c.score})
    index = []
    if not no_packs:
        for c in picks:
            try:
                path = packs.build(ctx, c, by_ticker.get(c.tickers[0] if c.tickers else "", []), qdir)
                index.append({"id": c.id, "slug": c.slug, "module": c.module, "subtype": c.subtype,
                              "tickers": c.tickers, "name": c.name, "score": c.score,
                              "headline": c.headline, "pack": str(path.relative_to(qdir.parent.parent.parent)),
                              "status": "pending"})
            except Exception as e:
                log.exception("pack %s failed: %s", c.id, e)
    dump_json({"date": day, "generated": dt.datetime.now(dt.timezone.utc).isoformat(),
               "risk_free": ctx.r, "items": index}, qdir / "index.json")
    hist = load_json(LEDGER / "researched.json", {})
    for c in picks:
        hist[c.id] = {"date": day, "score": c.score}
    dump_json(hist, LEDGER / "researched.json")
    dump_json({"date": day, "modules": report, "n_candidates": len(cands), "n_packs": len(index),
               "seconds": round(time.time() - t0)}, LEDGER / "last_run.json")
    ctx.store.close()
    prune_queue(keep_days=30)
    return {"date": day, "candidates": len(cands), "packs": len(index), "modules": report}


def prune_queue(keep_days: int = 30) -> None:
    import shutil
    cut = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
    for d in QUEUE.glob("*"):
        if d.is_dir() and d.name < cut:
            shutil.rmtree(d, ignore_errors=True)
