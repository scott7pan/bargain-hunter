"""Screen framework: Candidate model, module registry, shared context."""
from __future__ import annotations

import datetime as dt
import re
import traceback
from dataclasses import asdict, dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from ..config import Config
from ..data import options as opt
from ..data.http import Http
from ..data.sec import SEC
from ..data.store import Store
from ..util import log


@dataclass
class Candidate:
    module: str
    key: str                       # unique within module (ticker, deal id, ...)
    tickers: list[str]
    name: str
    headline: str                  # one line: why it was flagged
    score: float                   # 0..1 module-relative strength
    subtype: str = ""
    metrics: dict = field(default_factory=dict)
    hard_fv: bool = False          # fair value computable almost exactly (NAV, trust, tender price)
    quick_fv: float | None = None  # screen-level fair value estimate, if any
    links: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    instruments: list[str] = field(default_factory=lambda: ["stock"])
    cik: int | None = None

    @property
    def id(self) -> str:
        return f"{self.module}:{self.key}"

    @property
    def slug(self) -> str:
        return re.sub(r"[^A-Za-z0-9_-]+", "-", f"{self.module}-{self.key}")[:80]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        d["slug"] = self.slug
        return d


@dataclass
class Context:
    cfg: Config
    http: Http
    sec: SEC
    store: Store
    asof: dt.date                   # last completed trading day
    r: float                        # risk-free rate
    tickers: pd.DataFrame           # all SEC exchange-listed tickers
    stats: pd.DataFrame             # per-ticker price stats (index ticker)
    fundamentals: pd.DataFrame      # per-CIK fundamentals snapshot
    universe: pd.DataFrame          # liquid operating companies, one row per CIK
    _chains: dict = field(default_factory=dict)
    _summaries: dict = field(default_factory=dict)
    shared: dict = field(default_factory=dict)  # cross-module data (e.g. insider overlay)

    def chain(self, ticker: str) -> opt.Chain | None:
        if ticker not in self._chains:
            self._chains[ticker] = opt.get_chain(self.http, ticker, self.asof)
        return self._chains[ticker]

    def chain_summary(self, ticker: str) -> dict | None:
        if ticker not in self._summaries:
            ch = self.chain(ticker)
            self._summaries[ticker] = opt.summarize(ch, self.r) if ch else None
        return self._summaries[ticker]

    def history(self, ticker: str, years: float = 5) -> pd.DataFrame:
        start = (self.asof - dt.timedelta(days=int(365 * years) + 10)).isoformat()
        return self.store.history(ticker, start)

    def cik_for(self, ticker: str) -> int | None:
        m = self.tickers[self.tickers["ticker"] == ticker]
        return int(m["cik"].iloc[0]) if not m.empty else None

    def ticker_for(self, cik: int | str) -> str | None:
        try:
            cik = int(cik)
        except (TypeError, ValueError):
            return None
        m = self.tickers[self.tickers["cik"] == cik]
        if m.empty:
            return None
        # prefer the most liquid listed class
        if not self.stats.empty:
            liq = self.stats.reindex(m["ticker"])["dollar_vol_20d"].fillna(0)
            return str(liq.idxmax()) if liq.max() > 0 else str(m["ticker"].iloc[0])
        return str(m["ticker"].iloc[0])

    def close(self, ticker: str) -> float | None:
        if ticker in self.stats.index:
            v = self.stats.at[ticker, "close"]
            return None if pd.isna(v) else float(v)
        return None


ScreenFn = Callable[[Context], list[Candidate]]
REGISTRY: dict[str, ScreenFn] = {}


def screen(name: str) -> Callable[[ScreenFn], ScreenFn]:
    def deco(fn: ScreenFn) -> ScreenFn:
        REGISTRY[name] = fn
        return fn
    return deco


def run_all(ctx: Context, only: list[str] | None = None) -> tuple[list[Candidate], dict]:
    """Run every enabled screen; one failing module never stops the others."""
    from . import (dual_class, earnings_move, events, forced_selling, funds, futures,  # noqa: F401
                   growth, idea_flow, kalshi_xmarket, smart_money, value, vol)
    out: list[Candidate] = []
    report: dict[str, dict] = {}
    for name, fn in REGISTRY.items():
        if only and name not in only:
            continue
        if not ctx.cfg.module(name).get("enabled", True):
            report[name] = {"status": "disabled"}
            continue
        t0 = dt.datetime.now()
        try:
            cands = fn(ctx)
            out.extend(cands)
            report[name] = {"status": "ok", "candidates": len(cands),
                            "seconds": (dt.datetime.now() - t0).seconds}
            log.info("screen %-15s -> %d candidates", name, len(cands))
        except Exception as e:  # isolate module failures
            report[name] = {"status": "error", "error": f"{type(e).__name__}: {e}",
                            "trace": traceback.format_exc()[-1500:]}
            log.exception("screen %s failed", name)
    return out, report


def rank01(s: pd.Series, ascending: bool = True) -> pd.Series:
    """Percentile rank in [0,1]; NaN stays NaN."""
    return s.rank(pct=True, ascending=ascending)


def clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x))) if x is not None and not np.isnan(x) else 0.0
