"""Build the screening universe: listed tickers + price stats + fundamentals."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from ..config import Config
from ..util import log

EXTRA_TICKERS = ["SPY", "QQQ", "IWM", "HYG", "TLT"]


def listed_tickers(tickers: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    ex = set(cfg.get_path("universe.exchanges", ["NYSE", "Nasdaq", "CBOE"]))
    df = tickers[tickers["exchange"].isin(ex)].copy()
    # drop preferreds/units/warrants/rights (e.g. ABC-PA, ABCU, ABCW) by suffix heuristics
    bad = df["ticker"].str.contains(r"-P[A-Z]?$|-W[S]?$|-U$|-R[T]?$", regex=True)
    return df[~bad]


def build(tickers: pd.DataFrame, stats: pd.DataFrame, fundamentals: pd.DataFrame,
          cfg: Config, asof: dt.date) -> pd.DataFrame:
    """One row per CIK: the most liquid class, with valuation metrics."""
    listed = listed_tickers(tickers, cfg)
    df = listed.merge(stats, left_on="ticker", right_index=True, how="inner")
    df = df[pd.to_datetime(df["last_date"]) >= pd.Timestamp(asof - dt.timedelta(days=7))]
    df = df.sort_values("dollar_vol_20d", ascending=False).drop_duplicates("cik")
    if not fundamentals.empty:
        df = df.merge(fundamentals, on="cik", how="left")
    df = add_metrics(df, asof)
    mc_min = float(cfg.get_path("universe.min_market_cap", 1e8))
    dv_min = float(cfg.get_path("universe.min_dollar_volume", 5e5))
    df["in_universe"] = (df["market_cap"] >= mc_min) & (df["dollar_vol_20d"] >= dv_min)
    log.info("universe: %d listed with prices, %d pass size/liquidity", len(df), int(df["in_universe"].sum()))
    return df.reset_index(drop=True)


def _col(df: pd.DataFrame, c: str) -> pd.Series:
    return df[c] if c in df else pd.Series(np.nan, index=df.index)


def add_metrics(df: pd.DataFrame, asof: dt.date) -> pd.DataFrame:
    df = df.copy()
    shares = _col(df, "shares")
    df["market_cap"] = df["close"] * shares
    cash = _col(df, "cash").fillna(0) + _col(df, "st_investments").fillna(0)
    debt = _col(df, "debt").fillna(0)
    df["net_cash"] = cash - debt
    df["ev"] = df["market_cap"] - df["net_cash"]
    ebit = _col(df, "op_income")
    fcf = _col(df, "cfo") - _col(df, "capex").fillna(0)
    fcf_prev = _col(df, "cfo_prev") - _col(df, "capex_prev").fillna(0)
    df["fcf"] = fcf
    df["fcf_prev"] = fcf_prev
    df["fcf_yield"] = fcf / df["market_cap"]
    df["ev_ebit"] = np.where(ebit > 0, df["ev"] / ebit, np.nan)
    df["earnings_yield"] = _col(df, "net_income") / df["market_cap"]
    rev, rev_prev = _col(df, "revenue"), _col(df, "revenue_prev")
    df["rev_growth"] = np.where(rev_prev > 0, rev / rev_prev - 1, np.nan)
    df["op_margin"] = np.where(rev > 0, ebit / rev, np.nan)
    df["op_margin_prev"] = np.where(rev_prev > 0, _col(df, "op_income_prev") / rev_prev, np.nan)
    interest = _col(df, "interest").abs()
    df["interest_cover"] = np.where(interest > 0, ebit / interest, np.where(debt <= 0, 99.0, np.nan))
    liabilities = _col(df, "liabilities")
    df["ncav"] = _col(df, "assets_current") - liabilities
    df["ncav_ratio"] = df["ncav"] / df["market_cap"]
    tangible = _col(df, "equity") - _col(df, "goodwill").fillna(0) - _col(df, "intangibles").fillna(0)
    df["p_tbv"] = np.where(tangible > 0, df["market_cap"] / tangible, np.nan)
    df["drawdown_5y"] = 1 - df["close"] / df["high_5y"]
    # staleness: fundamentals older than ~15 months are unreliable
    end = pd.to_datetime(_col(df, "revenue_end"), errors="coerce")
    df["fund_age_days"] = (pd.Timestamp(asof) - end).dt.days
    # absurd values usually mean a units/share-count error in XBRL
    df["data_suspect"] = (df["fcf_yield"].abs() > 0.6) | (df["market_cap"] <= 0) | (shares <= 0)
    return df
