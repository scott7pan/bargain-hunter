"""Price any position (stock, options, futures, combinations) against a value distribution.

Every structure is a list of legs. At the evaluation date (the first option
expiry, or the distribution horizon if there are no options) expiring legs pay
intrinsic value and longer-dated legs are marked with Black-Scholes at their
entry IV. P&L is per one unit of underlying (one share); multiply by 100 for a
listed equity option contract.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from . import bs


@dataclass
class Leg:
    kind: str                  # stock | call | put | future | cash
    qty: float                 # + long / - short, in units of underlying
    price: float               # entry price per unit (premium for options)
    strike: float | None = None
    T: float | None = None     # years to expiry (options)
    iv: float | None = None    # used to mark legs that outlive the evaluation date
    expiry: str | None = None  # ISO date, informational

    def value_at(self, S: np.ndarray, t: float, r: float, q: float) -> np.ndarray:
        if self.kind in ("stock", "future"):
            return self.qty * S
        if self.kind == "cash":
            return np.full_like(S, self.qty * self.price * math.exp(r * t))
        cp = "C" if self.kind == "call" else "P"
        remaining = (self.T or 0) - t
        if remaining <= 1e-9:
            intrinsic = np.maximum(S - self.strike, 0) if cp == "C" else np.maximum(self.strike - S, 0)
            return self.qty * intrinsic
        return self.qty * bs.vec_price(S, self.strike, remaining, r, self.iv or 0.3, cp, q)


@dataclass
class Structure:
    name: str
    legs: list[Leg]
    note: str = ""
    tags: list[str] = field(default_factory=list)

    @property
    def entry_cost(self) -> float:
        """Cash paid (+) or received (-) to open, per unit."""
        return sum(l.qty * l.price for l in self.legs if l.kind not in ("future", "cash"))

    @property
    def eval_time(self) -> float | None:
        ts = [l.T for l in self.legs if l.kind in ("call", "put") and l.T]
        return min(ts) if ts else None

    def undefined_risk(self) -> bool:
        """Short calls not covered by long stock/calls, short stock, or futures."""
        short_calls = -sum(l.qty for l in self.legs if l.kind == "call" and l.qty < 0)
        cover = sum(l.qty for l in self.legs if l.kind in ("stock", "call") and l.qty > 0)
        if any(l.kind == "future" for l in self.legs):
            return True
        if any(l.kind == "stock" and l.qty < 0 for l in self.legs):
            return True
        return short_calls > cover + 1e-9

    def to_dict(self) -> dict:
        return {"name": self.name, "note": self.note, "tags": self.tags,
                "legs": [asdict(l) for l in self.legs]}


def evaluate(st: Structure, dist, r: float, spot: float, t_eval: float | None = None) -> dict:
    t = t_eval or st.eval_time or dist.horizon_years
    q = getattr(dist, "div_yield", 0.0)
    S, w = dist.nodes(t)
    value = sum(l.value_at(S, t, r, q) for l in st.legs)
    # Dividends shrink with the share price: in a scenario where the price falls, the payout is
    # assumed cut in proportion (a 25% yield on a value trap is not paid in the bad cases).
    divs = sum(l.qty for l in st.legs if l.kind == "stock") * np.minimum(S, spot) * q * t
    fut_basis = sum(l.qty * l.price for l in st.legs if l.kind == "future")
    cost = st.entry_cost
    # Cash outlays earn/forgo the risk-free rate.
    pnl = value + divs - fut_basis - cost * math.exp(r * t)

    # Worst case on a deterministic grid (captures max loss of defined-risk combos).
    grid = np.linspace(0, spot * 4, 401)
    gval = sum(l.value_at(grid, t, r, q) for l in st.legs) - fut_basis - cost * math.exp(r * t)
    grid_max_loss = float(max(0.0, -gval.min()))

    undefined = st.undefined_risk()
    order = np.argsort(pnl)
    cw = np.cumsum(w[order])
    tail = order[cw <= 0.05] if (cw <= 0.05).any() else order[:1]
    cvar5 = float((pnl[tail] * w[tail]).sum() / max(w[tail].sum(), 1e-12))
    if undefined:
        # margin proxy: the larger of 99% loss and 20% of notional
        var99 = -float(pnl[order][np.searchsorted(cw, 0.01)])
        capital = max(var99, 0.2 * spot * sum(abs(l.qty) for l in st.legs if l.kind in ("stock", "future", "call")), 1e-6)
    else:
        capital = max(grid_max_loss, cost if cost > 0 else 0.0, 1e-6)
    exp_pnl = float(pnl @ w)
    var = float(((pnl - exp_pnl) ** 2) @ w)
    exp_ret = exp_pnl / capital
    ann = (1 + exp_ret) ** (1 / max(t, 1 / 52)) - 1 if exp_ret > -1 else -1.0
    return {
        "structure": st.name, "note": st.note, "tags": st.tags,
        "eval_years": round(t, 4),
        "entry_cost": round(cost, 4),
        "capital_at_risk": round(capital, 4),
        "expected_pnl": round(exp_pnl, 4),
        "expected_return": round(exp_ret, 4),
        "annualized_return": round(ann, 4),
        "prob_profit": round(float(w[pnl > 0].sum()), 4),
        "prob_loss": round(float(w[pnl < 0].sum()), 4),
        "cvar5_return": round(cvar5 / capital, 4),
        "max_loss_return": None if undefined else round(-grid_max_loss / capital, 4),
        "undefined_risk": undefined,
        # quarter-Kelly, capped at 1: full Kelly on research-written distributions overbets badly
        "quarter_kelly": (round(min(max(0.25 * exp_pnl / var * capital, 0.0), 1.0), 4) if var > 0 else None),
        "legs": [asdict(l) for l in st.legs],
    }


def score(res: dict) -> float:
    """Ranking metric: expected return per year (simple, horizon floored at 6 months so short-dated
    trades can't win by annualising) per unit of tail risk (CVaR 5% of capital at risk), scaled down
    for structures that win less than 35% of the time and for those that lose more often than they
    win. Leverage gets no free pass: an option's capital at risk is its premium, and its CVaR is
    usually close to -100%. Negative edge scores below zero."""
    er = res["expected_return"]
    per_year = er / max(res.get("eval_years") or 1.0, 0.5)
    tail = max(0.15, -res["cvar5_return"])
    if er <= 0:
        return per_year / tail
    hit = min(1.0, res["prob_profit"] / 0.35)
    loss_penalty = 1.0 - max(0.0, res.get("prob_loss", 0.0) - 0.5)
    return per_year / tail * hit * loss_penalty


def years_to(expiry: dt.date, asof: dt.date) -> float:
    return max((expiry - asof).days, 0) / 365.0
