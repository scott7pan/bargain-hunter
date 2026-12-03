"""SQLite store for price history, implied-vol history and small key/value state.

Lives in state/ (persisted between GitHub Actions runs via actions/cache).
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from ..util import STATE

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
  ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS iv_hist (
  ticker TEXT, date TEXT, iv30 REAL, iv90 REAL, skew25 REAL, rv20 REAL, spot REAL,
  PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, updated TEXT);
"""


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or (STATE / "bargain.sqlite")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # --- prices ---------------------------------------------------------------
    def upsert_prices(self, rows: Iterable[tuple]) -> int:
        rows = list(rows)
        self.db.executemany(
            "INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def latest_price_date(self) -> str | None:
        r = self.db.execute("SELECT MAX(date) FROM prices WHERE ticker='SPY'").fetchone()
        return r[0] if r else None

    def price_dates(self, ticker: str = "SPY") -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT date FROM prices WHERE ticker=? ORDER BY date", (ticker,))]

    def history(self, ticker: str, start: str | None = None) -> pd.DataFrame:
        q = "SELECT date, open, high, low, close, volume FROM prices WHERE ticker=?"
        args: list[Any] = [ticker]
        if start:
            q += " AND date>=?"
            args.append(start)
        df = pd.read_sql_query(q + " ORDER BY date", self.db, params=args)
        if not df.empty:
            df["date"] = pd.to_datetime(df["date"])
            df = df.set_index("date")
        return df

    def closes(self, tickers: list[str] | None = None, start: str | None = None) -> pd.DataFrame:
        """Wide frame of closes (index date, columns ticker)."""
        q = "SELECT ticker, date, close, volume FROM prices"
        cond, args = [], []
        if start:
            cond.append("date>=?")
            args.append(start)
        if tickers:
            cond.append(f"ticker IN ({','.join('?' * len(tickers))})")
            args.extend(tickers)
        if cond:
            q += " WHERE " + " AND ".join(cond)
        long = pd.read_sql_query(q, self.db, params=args)
        if long.empty:
            return pd.DataFrame()
        long["date"] = pd.to_datetime(long["date"])
        return long.pivot_table(index="date", columns="ticker", values="close")

    def snapshot_stats(self, start: str) -> pd.DataFrame:
        """Per-ticker last close, 5y high/low, 20-day median dollar volume (computed in SQL)."""
        agg = pd.read_sql_query(
            """SELECT p.ticker, a.last_date, p.close, a.high_5y, a.low_5y, a.n_days
               FROM (SELECT ticker, MAX(date) AS last_date, MAX(high) AS high_5y,
                            MIN(close) AS low_5y, COUNT(*) AS n_days
                     FROM prices WHERE date >= ? GROUP BY ticker) a
               JOIN prices p ON p.ticker = a.ticker AND p.date = a.last_date""",
            self.db, params=[start])
        if agg.empty:
            return pd.DataFrame()
        recent_start = (pd.Timestamp(agg["last_date"].max()) - pd.Timedelta(days=40)).date().isoformat()
        rec = pd.read_sql_query("SELECT ticker, date, close*volume AS dv FROM prices WHERE date >= ?",
                                self.db, params=[recent_start])
        rec = rec.sort_values(["ticker", "date"]).groupby("ticker").tail(20)
        agg = agg.set_index("ticker")
        agg["dollar_vol_20d"] = rec.groupby("ticker")["dv"].median()
        agg["high_5y"] = agg[["high_5y", "close"]].max(axis=1)
        return agg

    # --- implied vol history --------------------------------------------------
    def upsert_iv(self, rows: Iterable[tuple]) -> None:
        self.db.executemany("INSERT OR REPLACE INTO iv_hist VALUES (?,?,?,?,?,?,?)", list(rows))
        self.db.commit()

    def iv_history(self, ticker: str) -> pd.DataFrame:
        return pd.read_sql_query(
            "SELECT * FROM iv_hist WHERE ticker=? ORDER BY date", self.db, params=[ticker])

    # --- key/value --------------------------------------------------------------
    def kv_get(self, k: str, default: Any = None, max_age_days: float | None = None) -> Any:
        r = self.db.execute("SELECT v, updated FROM kv WHERE k=?", (k,)).fetchone()
        if not r:
            return default
        if max_age_days is not None:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(r[1])
            if age.total_seconds() > max_age_days * 86400:
                return default
        return json.loads(r[0])

    def kv_set(self, k: str, v: Any) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO kv VALUES (?,?,?)",
            (k, json.dumps(v, default=str), dt.datetime.now(dt.timezone.utc).isoformat()))
        self.db.commit()
