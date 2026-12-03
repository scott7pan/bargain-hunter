"""Option chains (Cboe delayed JSON, yfinance fallback) and chain analytics:
constant-maturity ATM IV, 25-delta skew, implied move, smile interpolation."""
from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..util import fnum, log
from ..valuation import bs
from .http import Http, HttpError

OCC = re.compile(r"^(?P<root>[A-Z0-9]+?)(?P<date>\d{6})(?P<cp>[CP])(?P<strike>\d{8})$")


@dataclass
class Chain:
    symbol: str
    spot: float
    asof: dt.date
    df: pd.DataFrame                     # expiry, cp, strike, bid, ask, mid, volume, oi, iv
    source: str = "cboe"
    meta: dict = field(default_factory=dict)

    @property
    def total_volume(self) -> float:
        return float(self.df["volume"].fillna(0).sum()) if not self.df.empty else 0.0


def cboe_chain(http: Http, symbol: str, asof: dt.date) -> Chain | None:
    sym = symbol.upper().replace("-", ".")
    url = f"https://cdn.cboe.com/api/global/delayed_quotes/options/{sym}.json"
    try:
        j = http.get_json(url, ttl=6 * 3600, allow_404=True,
                          headers={"Referer": "https://www.cboe.com/"})
    except HttpError as e:
        log.debug("cboe %s: %s", symbol, e)
        return None
    if not j or "data" not in j:
        return None
    data = j["data"]
    spot = fnum(data.get("current_price")) or fnum(data.get("close")) or fnum(data.get("prev_day_close"))
    rows = []
    for o in data.get("options") or []:
        m = OCC.match(o.get("option", ""))
        if not m:
            continue
        exp = dt.datetime.strptime(m["date"], "%y%m%d").date()
        bid, ask = fnum(o.get("bid")), fnum(o.get("ask"))
        rows.append({
            "root": m["root"], "expiry": exp, "cp": m["cp"], "strike": int(m["strike"]) / 1000,
            "bid": bid, "ask": ask, "last": fnum(o.get("last_trade_price")),
            "volume": fnum(o.get("volume")) or 0.0, "oi": fnum(o.get("open_interest")) or 0.0,
            "iv_src": fnum(o.get("iv")), "delta_src": fnum(o.get("delta")),
        })
    if not rows or not spot:
        return None
    df = _finish(pd.DataFrame(rows))
    return Chain(symbol, spot, asof, df, "cboe", {"iv30": fnum(data.get("iv30"))})


def yf_chain(symbol: str, asof: dt.date, max_expiries: int = 12) -> Chain | None:
    try:
        import yfinance as yf
        tk = yf.Ticker(symbol)
        spot = fnum(tk.fast_info.get("lastPrice"))
        rows = []
        for e in list(tk.options)[:max_expiries]:
            oc = tk.option_chain(e)
            for cp, frame in (("C", oc.calls), ("P", oc.puts)):
                for _, r in frame.iterrows():
                    rows.append({"root": symbol, "expiry": dt.date.fromisoformat(e), "cp": cp,
                                 "strike": float(r["strike"]), "bid": fnum(r.get("bid")),
                                 "ask": fnum(r.get("ask")), "last": fnum(r.get("lastPrice")),
                                 "volume": fnum(r.get("volume")) or 0.0,
                                 "oi": fnum(r.get("openInterest")) or 0.0,
                                 "iv_src": fnum(r.get("impliedVolatility")), "delta_src": None})
    except Exception as e:
        log.debug("yfinance chain %s failed: %s", symbol, e)
        return None
    if not rows or not spot:
        return None
    return Chain(symbol, spot, asof, _finish(pd.DataFrame(rows)), "yfinance")


def get_chain(http: Http, symbol: str, asof: dt.date, fallback: bool = True) -> Chain | None:
    ch = cboe_chain(http, symbol, asof)
    if ch is None and fallback:
        ch = yf_chain(symbol, asof)
    return ch


def _finish(df: pd.DataFrame) -> pd.DataFrame:
    df = df[(df["bid"].notna()) & (df["ask"].notna()) & (df["ask"] > 0)].copy()
    df = df[df["ask"] >= df["bid"]]
    df["mid"] = (df["bid"] + df["ask"]) / 2
    df["spread_pct"] = (df["ask"] - df["bid"]) / df["mid"].where(df["mid"] > 0)
    return df.sort_values(["expiry", "strike", "cp"]).reset_index(drop=True)


# --- analytics ---------------------------------------------------------------------
def add_iv(chain: Chain, r: float, q: float = 0.0) -> pd.DataFrame:
    """Our own IV from mids (consistent across sources) for OTM/ATM options."""
    df = chain.df.copy()
    S, asof = chain.spot, chain.asof
    df["T"] = [max((e - asof).days, 0) / 365.0 for e in df["expiry"]]
    otm = ((df["cp"] == "C") & (df["strike"] >= S * 0.97)) | ((df["cp"] == "P") & (df["strike"] <= S * 1.03))
    keep = otm & (df["T"] > 2 / 365) & (df["T"] < 2.3) & (df["mid"] > 0) & \
        df["strike"].between(S * 0.4, S * 2.0)
    df = df[keep].copy()
    df["iv"] = [bs.implied_vol(m, S, k, t, r, cp, q)
                for m, k, t, cp in zip(df["mid"], df["strike"], df["T"], df["cp"])]
    return df.dropna(subset=["iv"])


def smile(iv_df: pd.DataFrame, expiry: dt.date) -> pd.DataFrame:
    s = iv_df[iv_df["expiry"] == expiry].sort_values("strike")
    # one IV per strike: prefer OTM side (already filtered), average duplicates
    return s.groupby("strike", as_index=False)["iv"].mean()


def iv_at(iv_df: pd.DataFrame, expiry: dt.date, strike: float) -> float | None:
    s = smile(iv_df, expiry)
    if len(s) < 2:
        return None
    k, v = s["strike"].to_numpy(), s["iv"].to_numpy()
    return float(np.interp(strike, k, v))  # flat extrapolation beyond quoted strikes


def atm_term(iv_df: pd.DataFrame, spot: float) -> pd.DataFrame:
    rows = []
    for e, g in iv_df.groupby("expiry"):
        v = iv_at(iv_df, e, spot)
        if v is not None:
            rows.append({"expiry": e, "T": float(g["T"].iloc[0]), "atm_iv": v})
    return pd.DataFrame(rows).sort_values("T") if rows else pd.DataFrame(columns=["expiry", "T", "atm_iv"])


def constant_maturity_iv(term: pd.DataFrame, days: int) -> float | None:
    """Interpolate ATM IV at a fixed maturity in total-variance space."""
    if term.empty:
        return None
    T = days / 365
    ts, ivs = term["T"].to_numpy(), term["atm_iv"].to_numpy()
    if T <= ts[0]:
        return float(ivs[0])
    if T >= ts[-1]:
        return float(ivs[-1])
    w = np.interp(T, ts, ivs ** 2 * ts)
    return float(math.sqrt(w / T))


def skew25(iv_df: pd.DataFrame, spot: float, r: float, days: int = 30) -> float | None:
    """25-delta put IV minus 25-delta call IV at the expiry nearest `days`."""
    if iv_df.empty:
        return None
    t_by_exp = iv_df.groupby("expiry")["T"].first()
    target = min(t_by_exp.index, key=lambda e: abs(t_by_exp[e] * 365 - days))
    T = float(t_by_exp[target])
    atm = iv_at(iv_df, target, spot)
    if not atm:
        return None
    kp = bs.strike_for_delta(spot, T, r, atm, -0.25, "P")
    kc = bs.strike_for_delta(spot, T, r, atm, 0.25, "C")
    vp, vc = iv_at(iv_df, target, kp), iv_at(iv_df, target, kc)
    return None if vp is None or vc is None else vp - vc


def implied_move(chain: Chain, expiry: dt.date) -> float | None:
    """ATM straddle mid / spot for an expiry (expected absolute move to expiry)."""
    df = chain.df[chain.df["expiry"] == expiry]
    if df.empty:
        return None
    k = df.iloc[(df["strike"] - chain.spot).abs().argsort()]["strike"].iloc[0]
    c = df[(df["strike"] == k) & (df["cp"] == "C")]["mid"]
    p = df[(df["strike"] == k) & (df["cp"] == "P")]["mid"]
    if c.empty or p.empty:
        return None
    return float((c.iloc[0] + p.iloc[0]) / chain.spot)


def summarize(chain: Chain, r: float) -> dict:
    """Compact chain analytics used by screens and research packs."""
    iv_df = add_iv(chain, r)
    term = atm_term(iv_df, chain.spot)
    out = {
        "symbol": chain.symbol, "spot": chain.spot, "source": chain.source,
        "n_contracts": int(len(chain.df)), "total_volume": chain.total_volume,
        "total_oi": float(chain.df["oi"].sum()) if not chain.df.empty else 0.0,
        "iv30": constant_maturity_iv(term, 30), "iv90": constant_maturity_iv(term, 90),
        "skew25_30d": skew25(iv_df, chain.spot, r, 30) if not iv_df.empty else None,
        "term": [{"expiry": e.isoformat(), "days": round(t * 365), "atm_iv": round(v, 4)}
                 for e, t, v in zip(term["expiry"], term["T"], term["atm_iv"])][:12],
        "median_spread_pct_atm": None,
    }
    near = chain.df[(chain.df["strike"].between(chain.spot * 0.9, chain.spot * 1.1))]
    if not near.empty:
        out["median_spread_pct_atm"] = float(near["spread_pct"].median())
    return out


def prob_above(iv_df: pd.DataFrame, expiry: dt.date, spot: float, K: float, T: float, r: float) -> float | None:
    """Risk-neutral P(S_T > K) from the smile (Breeden-Litzenberger digital):
    -dC/dK * e^{rT}, with C priced off the interpolated smile so skew is included."""
    h = max(spot * 0.002, 0.01)
    v1, v2 = iv_at(iv_df, expiry, K - h), iv_at(iv_df, expiry, K + h)
    if v1 is None or v2 is None or T <= 0:
        return None
    c1 = bs.price(spot, K - h, T, r, v1, "C")
    c2 = bs.price(spot, K + h, T, r, v2, "C")
    p = (c1 - c2) / (2 * h) * math.exp(r * T)
    return float(min(1.0, max(0.0, p)))
