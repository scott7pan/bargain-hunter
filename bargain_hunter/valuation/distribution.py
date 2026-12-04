"""Value distributions for an underlying.

A distribution answers one question for the instrument pricer: "what are the
possible prices at time t, with what probabilities?" Two kinds:

* ScenarioDistribution: research output. Bear/base/bull (etc.) scenario values
  at a horizon H with probabilities, each with lognormal dispersion sigma.
  Before H the price converges along log-space: by t it has moved a fraction
  f=t/H of the way to the scenario value. Variance at t is
  market_vol^2 * t * (1-f) + sigma^2 * f^2, so short-dated outcomes look like the
  market's own diffusion and the scenario dispersion is revealed gradually
  (this avoids overstating near-term volatility versus option prices). A
  scenario value <= 0 is a point mass at zero (bankruptcy / worthless equity).
  Scenario values are means: E[S_H | scenario] = value.

  Dispersion floor: research scenarios tend to be narrower than reality. At any
  t, the mixture's log-variance is floored at (floor x vol)^2 x t, where vol is
  the larger of market_vol and floor_vol (the option market's IV at the horizon,
  when a chain is available). Scenario values (means) are unchanged; only the
  spread around them widens.

* LognormalDistribution: no fundamental view, just a drift and a volatility
  forecast (used by the volatility and earnings-move modules).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from scipy.stats import norm as _norm

DISPERSION_FLOOR = 0.8          # scenarios may claim at most 20% less volatility than the market

# Equal-weight normal quantile nodes: robust for kinked option payoffs.
_N = 300
GH_X = _norm.ppf((np.arange(_N) + 0.5) / _N)
GH_X = GH_X / GH_X.std()            # exact unit variance on the grid
GH_W = np.full(_N, 1.0 / _N)


@dataclass
class Scenario:
    name: str
    prob: float
    value: float
    sigma: float = 0.25        # lognormal dispersion of the outcome at the horizon


@dataclass
class ScenarioDistribution:
    spot: float
    horizon_years: float
    scenarios: list[Scenario]
    market_vol: float = 0.35   # day-to-day noise of the path before convergence
    div_yield: float = 0.0
    floor: float = DISPERSION_FLOOR
    floor_vol: float = 0.0     # option-implied vol at the horizon, if known
    kind: str = field(default="scenario", init=False)

    def __post_init__(self) -> None:
        total = sum(s.prob for s in self.scenarios)
        if not self.scenarios or total <= 0:
            raise ValueError("need at least one scenario with positive probability")
        if abs(total - 1) > 0.02:
            raise ValueError(f"scenario probabilities sum to {total:.3f}, expected 1")
        for s in self.scenarios:
            s.prob /= total
        if self.spot <= 0 or self.horizon_years <= 0:
            raise ValueError("spot and horizon must be positive")

    def _parts(self, t: float) -> list[tuple[float, float | None, float]]:
        """(prob, log-variance or None for a point mass at zero, log of the target mean)."""
        frac = min(max(t / self.horizon_years, 0.0), 1.0)
        extra = max(t - self.horizon_years, 0.0)
        parts = []
        for s in self.scenarios:
            if s.value <= 0:
                if frac >= 1:
                    parts.append((s.prob, None, 0.0))
                    continue
                target = 0.02 * self.spot          # not yet worthless: drifting towards ~2% of spot
            else:
                target = s.value
            var = s.sigma ** 2 * frac ** 2 + self.market_vol ** 2 * (t * (1 - frac) + extra)
            m = math.log(self.spot) + frac * (math.log(target) - math.log(self.spot))
            parts.append((s.prob, var, m))
        # floor the mixture's log-variance at (floor * vol)^2 * t
        live = [(p, v, m) for p, v, m in parts if v is not None]
        if live and self.floor > 0 and t > 0:
            pw = sum(p for p, _, _ in live)
            mu = sum(p * (m - 0.5 * v) for p, v, m in live) / pw
            mix = sum(p * (v + (m - 0.5 * v - mu) ** 2) for p, v, m in live) / pw
            need = (self.floor * max(self.market_vol, self.floor_vol)) ** 2 * t
            if mix < need:
                add = need - mix
                parts = [(p, None if v is None else v + add, m) for p, v, m in parts]
        return parts

    def effective_log_sd(self, t: float | None = None) -> float:
        """Log-sd of the (floored) mixture at t, for reporting."""
        t = self.horizon_years if t is None else t
        live = [(p, v, m) for p, v, m in self._parts(t) if v is not None]
        pw = sum(p for p, _, _ in live) or 1.0
        mu = sum(p * (m - 0.5 * v) for p, v, m in live) / pw
        return math.sqrt(sum(p * (v + (m - 0.5 * v - mu) ** 2) for p, v, m in live) / pw)

    def nodes(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        vals, wts = [], []
        for p, var, m in self._parts(t):
            if var is None:
                vals.append(np.array([0.0]))
                wts.append(np.array([p]))
                continue
            sd = math.sqrt(max(var, 1e-12))
            vals.append(np.exp(m - 0.5 * var + sd * GH_X))
            wts.append(GH_W * p)
        return np.concatenate(vals), np.concatenate(wts)

    def expected(self, t: float | None = None) -> float:
        v, w = self.nodes(self.horizon_years if t is None else t)
        return float(v @ w)

    def summary(self) -> dict:
        ev = sum(s.prob * max(s.value, 0) for s in self.scenarios)
        down = [s for s in self.scenarios if s.value < self.spot]
        up = [s for s in self.scenarios if s.value >= self.spot]
        exp_down = sum(s.prob * (self.spot - max(s.value, 0)) for s in down)
        exp_up = sum(s.prob * (s.value - self.spot) for s in up)
        return {
            "expected_value": ev,
            "upside_pct": ev / self.spot - 1,
            "prob_below_spot": sum(s.prob for s in down),
            "asymmetry": (exp_up / exp_down) if exp_down > 0 else float("inf"),
            "worst_case_pct": min(max(s.value, 0) for s in self.scenarios) / self.spot - 1,
        }


@dataclass
class LognormalDistribution:
    spot: float
    vol: float
    drift: float = 0.0          # annual expected log-drift adjustment (0 = martingale-ish)
    horizon_years: float = 0.25
    div_yield: float = 0.0
    kind: str = field(default="lognormal", init=False)

    def nodes(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        sd = self.vol * math.sqrt(max(t, 1e-9))
        mean_log = math.log(self.spot) + (self.drift - 0.5 * self.vol ** 2) * t
        return np.exp(mean_log + sd * GH_X), GH_W.copy()

    def expected(self, t: float | None = None) -> float:
        t = self.horizon_years if t is None else t
        return self.spot * math.exp(self.drift * t)

    def summary(self) -> dict:
        return {"expected_value": self.expected(), "vol": self.vol}


def from_dict(d: dict, floor: float = DISPERSION_FLOOR, floor_vol: float = 0.0, r: float = 0.04):
    """Build a distribution from the JSON the research agent writes. A lognormal view with no
    stated drift uses the risk-neutral drift r - q (a 'no edge' view should price options fairly)."""
    horizon = float(d.get("horizon_months", 12)) / 12
    if d.get("type", "scenario") == "lognormal":
        q = float(d.get("div_yield", 0.0))
        drift = float(d["drift"]) if d.get("drift") is not None else r - q
        return LognormalDistribution(spot=float(d["spot"]), vol=float(d["vol"]),
                                     drift=drift, horizon_years=horizon, div_yield=q)
    scen = [Scenario(s["name"], float(s["prob"]), float(s["value"]), float(s.get("sigma", 0.25)))
            for s in d["scenarios"]]
    return ScenarioDistribution(spot=float(d["spot"]), horizon_years=horizon, scenarios=scen,
                                market_vol=float(d.get("market_vol", 0.35)),
                                div_yield=float(d.get("div_yield", 0.0)), floor=floor, floor_vol=floor_vol)
