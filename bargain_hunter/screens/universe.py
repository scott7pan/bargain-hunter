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
    exclusion_log(listed, stats, df, mc_min, dv_min, asof)
    return df.reset_index(drop=True)


def exclusion_log(listed: pd.DataFrame, stats: pd.DataFrame, df: pd.DataFrame, mc_min: float,
                  dv_min: float, asof: dt.date) -> None:
    """ledger/universe.json: how many listed companies were dropped and why, plus the most liquid
    names dropped for missing data (a silent data gap shows up here, not as a missed idea)."""
    from ..util import LEDGER, dump_json
    try:
        liquid = df["dollar_vol_20d"] >= dv_min
        no_shares = df["market_cap"].isna() & liquid
        reasons = {
            "listed_common": int(listed["cik"].nunique()),
            "no_recent_price": int(listed["cik"].nunique() - df["cik"].nunique()),
            "no_share_count": int(df["market_cap"].isna().sum()),
            "below_market_cap": int((df["market_cap"] < mc_min).sum()),
            "below_dollar_volume": int((df["market_cap"] >= mc_min).sum() - df["in_universe"].sum()),
            "in_universe": int(df["in_universe"].sum()),
            "no_revenue_tag_in_universe": int((df["in_universe"] & _col(df, "revenue").isna()).sum()),
        }
        top = df[no_shares].sort_values("dollar_vol_20d", ascending=False).head(25)
        dump_json({"date": asof.isoformat(), "counts": reasons,
                   "liquid_without_share_count": [
                       {"ticker": r["ticker"], "cik": int(r["cik"]), "dollar_vol_20d": float(r["dollar_vol_20d"])}
                       for _, r in top.iterrows()]}, LEDGER / "universe.json")
    except Exception as e:  # diagnostics must never break the scan
        log.warning("exclusion log skipped: %s", e)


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
    # operating income and revenue: trailing twelve months when fresher than the last fiscal year
    ttm_fresh = pd.to_datetime(_col(df, "ttm_op_income_end"), errors="coerce") > \
        pd.to_datetime(_col(df, "op_income_end"), errors="coerce").fillna(pd.Timestamp("1900-01-01"))
    ebit = _col(df, "ttm_op_income").where(ttm_fresh & _col(df, "ttm_op_income").notna(), _col(df, "op_income"))
    fcf = _col(df, "cfo") - _col(df, "capex").fillna(0)
    fcf_prev = _col(df, "cfo_prev") - _col(df, "capex_prev").fillna(0)
    df["ebit"] = ebit
    df["fcf"] = fcf
    df["fcf_prev"] = fcf_prev
    df["fcf_yield"] = fcf / df["market_cap"]
    df["ev_ebit"] = np.where(ebit > 0, df["ev"] / ebit, np.nan)
    df["earnings_yield"] = _col(df, "net_income") / df["market_cap"]
    rev, rev_prev = _col(df, "revenue"), _col(df, "revenue_prev")
    df["rev_growth"] = np.where(rev_prev > 0, rev / rev_prev - 1, np.nan)
    rev_m = _col(df, "ttm_revenue").where(ttm_fresh & _col(df, "ttm_revenue").notna(), rev)
    df["op_margin"] = np.where(rev_m > 0, ebit / rev_m, np.nan)
    df["ebit_source"] = np.where(ttm_fresh & _col(df, "ttm_op_income").notna(), "ttm", "annual")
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
