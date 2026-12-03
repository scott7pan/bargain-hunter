"""Generate candidate positions from an option chain and rank them against a
value distribution. This is how one fair-value view turns into the best
instrument: stock, calls, LEAPS, cash-secured puts, spreads, collars, ..."""
from __future__ import annotations

import datetime as dt
from typing import Iterable

import numpy as np
import pandas as pd

from . import bs
from .instruments import Leg, Structure, evaluate, score, years_to

ALL = ["long_stock", "long_call", "leaps", "cash_secured_put", "covered_call", "call_vertical",
       "put_vertical", "collar", "risk_reversal", "long_straddle", "iron_fly", "long_put",
       "put_debit_spread"]


def _fill(row: pd.Series, side: str, slip: float) -> float:
    half = (row["ask"] - row["bid"]) / 2
    return float(row["mid"] + slip * half) if side == "buy" else float(max(row["mid"] - slip * half, 0.0))


def prepare_chain(chain: pd.DataFrame, spot: float, asof: dt.date, r: float) -> pd.DataFrame:
    df = chain.copy()
    df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
    if "mid" not in df:
        df["mid"] = (df["bid"] + df["ask"]) / 2
    df["T"] = [years_to(e, asof) for e in df["expiry"]]
    df = df[(df["T"] > 5 / 365) & (df["ask"] > 0) & (df["bid"] >= 0)]
    df = df[(df["ask"] - df["bid"]) <= np.maximum(0.6 * df["mid"], 0.10)]   # drop absurd spreads
    if "iv" not in df or df["iv"].isna().all():
        df["iv"] = [bs.implied_vol(m, spot, k, t, r, cp) for m, k, t, cp in
                    zip(df["mid"], df["strike"], df["T"], df["cp"])]
    df["iv"] = df["iv"].fillna(df.groupby("expiry")["iv"].transform("median")).fillna(0.4)
    return df.reset_index(drop=True)


def _pick_expiries(df: pd.DataFrame, targets: Iterable[int]) -> list[dt.date]:
    exps = sorted(df["expiry"].unique())
    days = {e: round(t * 365) for e, t in df.groupby("expiry")["T"].first().items()}
    out = []
    for tgt in targets:
        best = min(exps, key=lambda e: abs(days[e] - tgt))
        if best not in out and abs(days[best] - tgt) <= max(25, tgt * 0.5):
            out.append(best)
    return out


def _near(df: pd.DataFrame, expiry, cp: str, strike: float) -> pd.Series | None:
    s = df[(df["expiry"] == expiry) & (df["cp"] == cp)]
    if s.empty:
        return None
    return s.iloc[(s["strike"] - strike).abs().argsort().iloc[0]]


def _opt_leg(row: pd.Series, qty: float, side: str, slip: float) -> Leg:
    return Leg(kind="call" if row["cp"] == "C" else "put", qty=qty, price=_fill(row, side, slip),
               strike=float(row["strike"]), T=float(row["T"]), iv=float(row["iv"]),
               expiry=row["expiry"].isoformat())


def generate(df: pd.DataFrame, spot: float, allowed: list[str], slip: float = 0.25,
             fair_value: float | None = None, implied_move: float | None = None) -> list[Structure]:
    out: list[Structure] = []
    fv = fair_value or spot * 1.3
    stock = Leg("stock", 1, spot)
    if "long_stock" in allowed:
        out.append(Structure("long_stock", [stock], "buy shares"))
    if df.empty:
        return out
    mid_exps = _pick_expiries(df, [30, 60, 120, 240])
    leaps = [e for e in _pick_expiries(df, [365, 540, 730])
             if df.loc[df["expiry"] == e, "T"].iloc[0] >= 0.8]
    mid_exps = [e for e in mid_exps if e not in leaps]
    upper = max(fv, spot * 1.05)

    def ladder(lo: float, hi: float, n: int = 6) -> list[float]:
        return list(np.linspace(lo, hi, n))

    for e in mid_exps + leaps:
        is_leap = e in leaps
        kind = "leaps" if is_leap else "long_call"
        if kind in allowed:
            for k in ladder(spot * 0.8, upper * 1.05):
                row = _near(df, e, "C", k)
                if row is not None:
                    out.append(Structure(kind, [_opt_leg(row, 1, "buy", slip)],
                                         f"buy {row['expiry']} {row['strike']:g}C"))
        if "call_vertical" in allowed:
            for k1 in ladder(spot * 0.9, spot * 1.1, 3):
                for k2 in ladder(spot * 1.1, upper * 1.1, 3):
                    a, b = _near(df, e, "C", k1), _near(df, e, "C", k2)
                    if a is not None and b is not None and b["strike"] > a["strike"]:
                        out.append(Structure("call_vertical",
                                             [_opt_leg(a, 1, "buy", slip), _opt_leg(b, -1, "sell", slip)],
                                             f"{e} {a['strike']:g}/{b['strike']:g} call spread"))
        if is_leap:
            continue
        days = round(df.loc[df["expiry"] == e, "T"].iloc[0] * 365)
        if "cash_secured_put" in allowed and days <= 130:
            for k in ladder(spot * 0.7, spot * 1.0, 5):
                row = _near(df, e, "P", k)
                if row is not None:
                    out.append(Structure("cash_secured_put", [_opt_leg(row, -1, "sell", slip)],
                                         f"sell {e} {row['strike']:g}P, cash secured"))
        if "put_vertical" in allowed and days <= 130:
            for k2 in ladder(spot * 0.85, spot * 1.0, 3):
                b = _near(df, e, "P", k2)
                a = _near(df, e, "P", k2 * 0.9)
                if a is not None and b is not None and a["strike"] < b["strike"]:
                    out.append(Structure("put_vertical",
                                         [_opt_leg(b, -1, "sell", slip), _opt_leg(a, 1, "buy", slip)],
                                         f"{e} {b['strike']:g}/{a['strike']:g} bull put spread"))
        if "covered_call" in allowed and days <= 100:
            for k in ladder(spot * 1.02, spot * 1.2, 3):
                row = _near(df, e, "C", k)
                if row is not None:
                    out.append(Structure("covered_call", [stock, _opt_leg(row, -1, "sell", slip)],
                                         f"buy shares, sell {e} {row['strike']:g}C"))
        if "collar" in allowed and days >= 50:
            p, c = _near(df, e, "P", spot * 0.88), _near(df, e, "C", spot * 1.15)
            if p is not None and c is not None:
                out.append(Structure("collar", [stock, _opt_leg(p, 1, "buy", slip), _opt_leg(c, -1, "sell", slip)],
                                     f"shares + {e} {p['strike']:g}P / {c['strike']:g}C collar"))
        if "risk_reversal" in allowed and days >= 50:
            p, c = _near(df, e, "P", spot * 0.88), _near(df, e, "C", spot * 1.1)
            if p is not None and c is not None:
                out.append(Structure("risk_reversal", [_opt_leg(c, 1, "buy", slip), _opt_leg(p, -1, "sell", slip)],
                                     f"{e} buy {c['strike']:g}C / sell {p['strike']:g}P"))
        if "long_put" in allowed:
            for k in ladder(spot * 0.8, spot * 1.0, 3):
                row = _near(df, e, "P", k)
                if row is not None:
                    out.append(Structure("long_put", [_opt_leg(row, 1, "buy", slip)], f"buy {e} {row['strike']:g}P"))
        if "put_debit_spread" in allowed:
            a, b = _near(df, e, "P", spot), _near(df, e, "P", spot * 0.85)
            if a is not None and b is not None and b["strike"] < a["strike"]:
                out.append(Structure("put_debit_spread", [_opt_leg(a, 1, "buy", slip), _opt_leg(b, -1, "sell", slip)],
                                     f"{e} {a['strike']:g}/{b['strike']:g} put spread"))
        if "long_straddle" in allowed and days <= 70:
            c, p = _near(df, e, "C", spot), _near(df, e, "P", spot)
            if c is not None and p is not None:
                out.append(Structure("long_straddle", [_opt_leg(c, 1, "buy", slip), _opt_leg(p, 1, "buy", slip)],
                                     f"buy {e} {c['strike']:g} straddle", ["volatility"]))
        if "iron_fly" in allowed and days <= 70:
            wing = spot * max(implied_move or 0.08, 0.04) * 1.5
            c, p = _near(df, e, "C", spot), _near(df, e, "P", spot)
            cw, pw = _near(df, e, "C", spot + wing), _near(df, e, "P", spot - wing)
            if all(x is not None for x in (c, p, cw, pw)) and cw["strike"] > c["strike"] and pw["strike"] < p["strike"]:
                out.append(Structure("iron_fly", [_opt_leg(c, -1, "sell", slip), _opt_leg(p, -1, "sell", slip),
                                                  _opt_leg(cw, 1, "buy", slip), _opt_leg(pw, 1, "buy", slip)],
                                     f"{e} iron fly {pw['strike']:g}/{p['strike']:g}/{cw['strike']:g}", ["volatility"]))
    return out


def rank(dist, chain: pd.DataFrame | None, spot: float, asof: dt.date, r: float,
         allowed: list[str] | None = None, slip: float = 0.25, top: int = 8,
         implied_move: float | None = None) -> dict:
    allowed = allowed or ALL
    df = prepare_chain(chain, spot, asof, r) if chain is not None and not chain.empty else pd.DataFrame()
    fv = dist.expected() if hasattr(dist, "expected") else None
    structures = generate(df, spot, allowed, slip, fair_value=fv, implied_move=implied_move)
    seen, unique = set(), []
    for st in structures:
        sig = (st.name, tuple((l.kind, l.qty, l.strike, l.expiry) for l in st.legs))
        if sig not in seen:
            seen.add(sig)
            unique.append(st)
    results = []
    for st in unique:
        try:
            res = evaluate(st, dist, r, spot)
        except (ValueError, FloatingPointError):
            continue
        res["score"] = round(score(res), 4)
        results.append(res)
    results.sort(key=lambda x: x["score"], reverse=True)
    best_by_type: dict[str, dict] = {}
    for res in results:
        best_by_type.setdefault(res["structure"], res)
    return {
        "spot": spot, "asof": asof.isoformat(), "risk_free": r,
        "distribution": dist.summary(),
        "n_evaluated": len(results),
        "top": results[:top],
        "best_by_type": best_by_type,
    }
