"""`python -m bargain_hunter value` — used by the research agent.

Input: a distribution JSON (see research/PROTOCOL.md) and optionally a chain CSV
(columns: expiry, cp, strike, bid, ask[, mid, iv, oi, volume]).
Output: ranked structures with expected return, P(loss), tail risk, capital.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

from ..config import load_config
from ..util import dump_json
from . import distribution, structurer


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bargain_hunter value")
    ap.add_argument("--dist", required=True, help="distribution JSON file")
    ap.add_argument("--chain", help="option chain CSV")
    ap.add_argument("--asof", default=dt.date.today().isoformat())
    ap.add_argument("--rate", type=float, help="risk-free rate (default from config)")
    ap.add_argument("--allowed", help="comma list of structures (default: config)")
    ap.add_argument("--implied-move", type=float)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--out", help="write JSON here (default stdout)")
    a = ap.parse_args(argv)

    cfg = load_config()
    with open(a.dist) as fh:
        d = json.load(fh)
    chain_path = Path(a.chain) if a.chain else _find_chain(Path(a.dist))
    chain = pd.read_csv(chain_path) if chain_path else None
    asof = dt.date.fromisoformat(a.asof)
    horizon = float(d.get("horizon_months", 12)) / 12
    r = a.rate if a.rate is not None else float(cfg.get_path("valuation.risk_free", 0.04))
    warnings = []
    spot = float(d["spot"])
    close = _pack_close(Path(a.dist))
    if close and abs(spot / close - 1) > 0.03:
        warnings.append(f"dist spot {spot:.2f} differs from the pack's last close {close:.2f} by "
                        f"{spot / close - 1:+.1%}: verify the live quote (pre-market prices are often stale)")
    if chain is not None:
        s_chain = _parity_spot(chain, asof, r)
        if s_chain and abs(s_chain / spot - 1) > 0.03:
            warnings.append(f"option prices imply a stock price of {s_chain:.2f} (put-call parity) vs spot "
                            f"{spot:.2f}: the market expects a payout before expiry (dividend or spin-off "
                            f"distribution, about {spot - s_chain:.2f}/share), a high borrow cost, or the quotes "
                            f"are stale. Research which: it can be the catalyst. Chain ignored (stock only).")
            chain, chain_path = None, None
    iv_h = _atm_iv(chain, float(d["spot"]), asof, horizon, r) if chain is not None else None
    written_vol = d.get("market_vol")
    if iv_h and d.get("type", "scenario") != "lognormal":
        # The price path between now and the horizon uses the option market's own vol: a scenario
        # view should earn its edge from the scenario values, not from a vol guess that makes every
        # short-dated option look cheap (or rich).
        d = {**d, "market_vol": iv_h}
    dist = distribution.from_dict(d, floor=float(cfg.get_path("valuation.dispersion_floor", 0.8)),
                                  floor_vol=iv_h or 0.0, r=r)
    allowed = a.allowed.split(",") if a.allowed else cfg.get_path("valuation.allowed_structures")
    allowed = [x for x in allowed if x != "future"] + (["long_put", "put_debit_spread"]
                                                      if d.get("allow_bearish") else [])
    res = structurer.rank(dist, chain, float(d["spot"]), asof, r, allowed,
                          slip=float(cfg.get_path("valuation.slippage_fraction", 0.25)), top=a.top,
                          implied_move=a.implied_move)
    res["chain_source"] = str(chain_path) if chain_path else None
    res["option_iv_at_horizon"] = iv_h
    res["market_vol_written"] = written_vol
    if hasattr(dist, "effective_log_sd"):
        res["horizon_log_sd"] = round(dist.effective_log_sd(), 4)
    if chain is None and not any("chain" in w for w in warnings):
        warnings.append("no option chain: stock only. Pass --chain, or put chain_live.csv / chain.csv "
                        "next to the distribution file (the pack's chain.csv has the prior close).")
    if warnings:
        res["warning"] = " | ".join(warnings)
        print("WARNING: " + res["warning"], file=sys.stderr)
    if a.out:
        dump_json(res, Path(a.out))
    else:
        json.dump(res, sys.stdout, indent=2, default=str)
        print()
    return 0


def _find_chain(dist_file: Path) -> Path | None:
    """Live chain first (IBKR, written by the research agent), else the pack's chain at the close."""
    for d in (dist_file.parent, dist_file.parent.parent):
        for name in ("chain_live.csv", "chain.csv"):
            p = d / name
            if p.exists() and p.stat().st_size > 50:
                return p
    return None


def _pack_close(dist_file: Path) -> float | None:
    """The scan's last close for this name, if the distribution sits in a research pack."""
    for d in (dist_file.parent, dist_file.parent.parent):
        p = d / "pack.json"
        if p.exists():
            try:
                return float(json.loads(p.read_text()).get("price", {}).get("close") or 0) or None
            except (ValueError, TypeError, AttributeError):
                return None
    return None


def _parity_spot(chain: pd.DataFrame, asof: dt.date, r: float) -> float | None:
    """Stock price implied by put-call parity (C - P + K e^-rT) at strikes quoted on both sides;
    a chain far from the spot is stale or has adjusted deliverables."""
    import math
    c = chain.copy()
    if not {"expiry", "cp", "strike", "bid", "ask"} <= set(c.columns):
        return None
    c["mid"] = c["mid"] if "mid" in c else (c["bid"] + c["ask"]) / 2
    c["T"] = pd.to_datetime(c["expiry"]).dt.date.map(lambda e: (e - asof).days) / 365.0
    c = c[(c["bid"] > 0) & (c["T"] > 0.02) & (c["T"] < 1.0)]
    calls = c[c["cp"].astype(str).str.upper().str[0] == "C"].set_index(["expiry", "strike"])
    puts = c[c["cp"].astype(str).str.upper().str[0] == "P"].set_index(["expiry", "strike"])
    both = calls.join(puts, lsuffix="_c", rsuffix="_p", how="inner")
    if both.empty:
        return None
    implied = [row["mid_c"] - row["mid_p"] + k * math.exp(-r * row["T_c"]) for (_, k), row in both.iterrows()]
    s = pd.Series(implied)
    # keep strikes near the money (parity is most reliable there)
    ks = pd.Series([k for _, k in both.index])
    near = (ks / s.median() - 1).abs() < 0.15
    return float(s[near].median()) if near.any() else float(s.median())


def _atm_iv(chain: pd.DataFrame, spot: float, asof: dt.date, horizon: float, r: float = 0.04) -> float | None:
    """Median IV of near-the-money options at the expiry closest to the horizon (the longest
    available if the horizon is beyond the chain). IVs are backed out of mid prices when the
    chain has none (the pack's delayed chain carries prices only)."""
    if chain is None or chain.empty:
        return None
    c = chain.copy()
    c["T"] = (pd.to_datetime(c["expiry"]).dt.date.map(lambda e: (e - asof).days) / 365.0)
    if "iv" not in c or c["iv"].isna().all():
        from .bs import implied_vol
        mid = c["mid"] if "mid" in c else (c["bid"] + c["ask"]) / 2
        near = c["strike"].between(0.85 * spot, 1.15 * spot) & (c["T"] > 0.02) & (c["bid"] > 0)
        c["iv"] = float("nan")
        for i in c.index[near]:
            try:
                c.at[i, "iv"] = implied_vol(float(mid[i]), spot, float(c.at[i, "strike"]), float(c.at[i, "T"]), r,
                                            str(c.at[i, "cp"]).upper()[0])
            except Exception:
                pass
    c = c[(c["T"] > 0.02) & (c["strike"].between(0.85 * spot, 1.15 * spot)) & (c["iv"] > 0.01) & (c["iv"] < 5)]
    if c.empty:
        return None
    target = min(horizon, c["T"].max())
    best = c.loc[(c["T"] - target).abs().idxmin(), "T"]
    return float(c.loc[c["T"] == best, "iv"].median())


if __name__ == "__main__":
    raise SystemExit(main())
