"""Daily price history: Massive grouped-daily (one call = whole market) with a
yfinance fallback, seeding and split repair."""
from __future__ import annotations

import datetime as dt
import math
import time

import pandas as pd

from ..util import is_trading_day, last_trading_day, log
from .http import Http, HttpError
from .store import Store

SEED_YEARS = 5


def _yf():
    import yfinance as yf  # imported lazily: slow import, optional in tests
    return yf


def norm_ticker(t: str) -> str:
    return t.upper().replace(".", "-").replace("/", "-")


def yf_history(tickers: list[str], period: str = "5y", chunk: int = 150) -> list[tuple]:
    """Download OHLCV for many tickers via yfinance in chunks. Returns store rows."""
    yf = _yf()
    rows: list[tuple] = []
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        try:
            df = yf.download(batch, period=period, interval="1d", auto_adjust=True,
                             group_by="ticker", threads=True, progress=False)
        except Exception as e:  # yfinance raises a zoo of exceptions
            log.warning("yfinance batch %d failed: %s", i, e)
            time.sleep(10)
            continue
        if df is None or df.empty:
            continue
        for t in batch:
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            except KeyError:
                continue
            sub = sub.dropna(subset=["Close"])
            for d, r in sub.iterrows():
                rows.append((t, d.date().isoformat(), _f(r.get("Open")), _f(r.get("High")),
                             _f(r.get("Low")), _f(r["Close"]), _f(r.get("Volume"))))
        time.sleep(1.5)
    return rows


def _f(x) -> float | None:
    try:
        v = float(x)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def massive_grouped(http: Http, key: str, day: dt.date) -> list[tuple]:
    url = f"https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/{day.isoformat()}"
    j = http.get_json(url, {"adjusted": "true", "apiKey": key}, ttl=0)
    rows = []
    for r in (j or {}).get("results") or []:
        t = r.get("T")
        if not t or r.get("c") is None:
            continue
        rows.append((norm_ticker(t), day.isoformat(), r.get("o"), r.get("h"), r.get("l"),
                     r.get("c"), r.get("v")))
    return rows


def update_prices(store: Store, http: Http, tickers: list[str], massive_key: str | None,
                  today: dt.date | None = None) -> dict:
    """Bring the store up to the last completed trading day. Returns a status dict."""
    target = last_trading_day(today)
    tickers = sorted({norm_ticker(t) for t in tickers} | {"SPY"})
    seeded = set(store.kv_get("seeded_tickers", []))
    status = {"target": target.isoformat(), "seeded_new": 0, "days_added": 0, "source": None}

    # 1) Seed history for tickers we've never downloaded (first run, new listings).
    new = [t for t in tickers if t not in seeded]
    if new:
        log.info("seeding %d tickers via yfinance (%dy)", len(new), SEED_YEARS)
        rows = yf_history(new, period=f"{SEED_YEARS}y")
        store.upsert_prices(rows)
        got = {r[0] for r in rows}
        store.kv_set("seeded_tickers", sorted(seeded | got))
        if not store.kv_get("first_seed_date") and rows:
            # dates before this are just the seed horizon, not a listing date
            store.kv_set("first_seed_date", (min(r[1] for r in rows)))
        status["seeded_new"] = len(got)

    # 2) Daily increments.
    last = store.latest_price_date()
    start = dt.date.fromisoformat(last) + dt.timedelta(days=1) if last else target
    missing = [start + dt.timedelta(days=i) for i in range((target - start).days + 1)]
    missing = [d for d in missing if is_trading_day(d)]
    if not missing:
        return status
    remaining = list(missing)
    if massive_key:
        # The free plan serves a day only after it has fully ended, so tonight's bars
        # usually come from yfinance and Massive fills any older gaps.
        for d in missing[-10:]:
            try:
                store.upsert_prices(massive_grouped(http, massive_key, d))
            except HttpError as e:
                log.info("Massive has no data for %s yet (%s)", d, str(e)[:120])
                break
            remaining.remove(d)
            status["days_added"] += 1
            status["source"] = "massive"
    if remaining:
        rows = yf_history(tickers, period="1mo" if len(remaining) > 4 else "5d")
        store.upsert_prices(rows)
        status["days_added"] += len(remaining)
        status["source"] = "yfinance" if not status["source"] else "massive+yfinance"
    status["split_repairs"] = repair_splits(store, target)
    status["outlier_repairs"] = repair_outliers(store, target)
    return status


def repair_outliers(store: Store, day: dt.date, max_move: float = 0.5, tol: float = 0.10,
                    fetch=None) -> list[str]:
    """A one-day move of more than 50% (that is not a split) is checked against Yahoo; when
    Yahoo's close for the day differs by more than 10%, the ticker's last month is replaced with
    Yahoo's bars. Catches corrupt bars in the whole-market file (TPC printed $15.52 instead of
    $98.22 on 2026-12-04 and showed up as an 84% 'drop')."""
    q = """SELECT a.ticker, a.close, b.close FROM prices a JOIN prices b ON a.ticker=b.ticker
           WHERE a.date=? AND b.date=(SELECT MAX(date) FROM prices WHERE ticker=a.ticker AND date<?)"""
    movers = [t for t, c1, c0 in store.db.execute(q, (day.isoformat(), day.isoformat()))
              if c0 and c1 and abs(c1 / c0 - 1) > max_move]
    if not movers:
        return []
    rows = (fetch or yf_history)(movers[:60], period="1mo")
    ours = {(t, d): c for t, d, c in store.db.execute(
        f"SELECT ticker, date, close FROM prices WHERE ticker IN ({','.join('?' * len(movers[:60]))}) AND date>=?",
        (*movers[:60], (day - dt.timedelta(days=40)).isoformat()))}
    # a corrupt bar shows up either on the day itself or as the jump back to normal afterwards
    fixed = sorted({r[0] for r in rows if r[5] and ours.get((r[0], r[1])) and abs(ours[(r[0], r[1])] / r[5] - 1) > tol})
    if fixed:
        log.warning("replacing corrupt bars with Yahoo's for %s", fixed[:20])
        store.upsert_prices([r for r in rows if r[0] in fixed])
    return fixed


SPLIT_RATIOS = [2, 3, 4, 5, 8, 10, 15, 20, 25, 1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 8, 1 / 10,
                1 / 15, 1 / 20, 1 / 25, 1 / 30, 1 / 40, 1 / 50, 3 / 2, 2 / 3]


def repair_splits(store: Store, day: dt.date) -> list[str]:
    """Incremental bars are not back-adjusted. If yesterday->today looks like a split,
    re-download that ticker's full adjusted history."""
    q = """SELECT a.ticker, a.close, b.close FROM prices a JOIN prices b ON a.ticker=b.ticker
           WHERE a.date=? AND b.date=(SELECT MAX(date) FROM prices WHERE ticker=a.ticker AND date<?)"""
    suspects = []
    for t, c1, c0 in store.db.execute(q, (day.isoformat(), day.isoformat())):
        if not c0 or not c1:
            continue
        ratio = c0 / c1
        if any(abs(ratio / s - 1) < 0.04 for s in SPLIT_RATIOS) and abs(math.log(ratio)) > 0.35:
            suspects.append(t)
    if suspects:
        log.info("re-seeding possible splits: %s", suspects[:20])
        store.db.executemany("DELETE FROM prices WHERE ticker=?", [(t,) for t in suspects])
        store.upsert_prices(yf_history(suspects, period=f"{SEED_YEARS}y"))
    return suspects


def risk_free_rate(default: float = 0.04) -> float:
    """13-week T-bill yield (^IRX, in percent) as a decimal."""
    try:
        h = _yf().Ticker("^IRX").history(period="10d")
        v = float(h["Close"].dropna().iloc[-1]) / 100
        return v if 0 <= v < 0.2 else default
    except Exception:
        return default
