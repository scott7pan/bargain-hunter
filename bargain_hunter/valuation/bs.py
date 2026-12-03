"""Black-Scholes-Merton pricing, greeks and implied volatility (European, continuous yield)."""
from __future__ import annotations

import math

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

SQ2PI = math.sqrt(2 * math.pi)


def _d1d2(S: float, K: float, T: float, r: float, q: float, sigma: float) -> tuple[float, float]:
    v = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / v
    return d1, d1 - v


def price(S: float, K: float, T: float, r: float, sigma: float, cp: str, q: float = 0.0) -> float:
    if T <= 0 or sigma <= 0:
        return max(0.0, (S - K) if cp == "C" else (K - S))
    d1, d2 = _d1d2(S, K, T, r, q, sigma)
    if cp == "C":
        return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
    return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)


def delta(S: float, K: float, T: float, r: float, sigma: float, cp: str, q: float = 0.0) -> float:
    if T <= 0 or sigma <= 0:
        return (1.0 if S > K else 0.0) if cp == "C" else (-1.0 if S < K else 0.0)
    d1, _ = _d1d2(S, K, T, r, q, sigma)
    return math.exp(-q * T) * (norm.cdf(d1) if cp == "C" else norm.cdf(d1) - 1)


def vega(S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> float:
    if T <= 0 or sigma <= 0:
        return 0.0
    d1, _ = _d1d2(S, K, T, r, q, sigma)
    return S * math.exp(-q * T) * math.exp(-0.5 * d1 * d1) / SQ2PI * math.sqrt(T)


def implied_vol(px: float, S: float, K: float, T: float, r: float, cp: str, q: float = 0.0,
                lo: float = 1e-4, hi: float = 5.0) -> float | None:
    """IV from a premium; None if the premium violates no-arbitrage bounds."""
    if px is None or T <= 0 or px <= 0 or S <= 0 or K <= 0:
        return None
    disc_S, disc_K = S * math.exp(-q * T), K * math.exp(-r * T)
    intrinsic = max(0.0, disc_S - disc_K) if cp == "C" else max(0.0, disc_K - disc_S)
    upper = disc_S if cp == "C" else disc_K
    if px <= intrinsic + 1e-10 or px >= upper:
        return None
    f = lambda s: price(S, K, T, r, s, cp, q) - px  # noqa: E731
    try:
        if f(lo) * f(hi) > 0:
            return None
        return brentq(f, lo, hi, xtol=1e-6, maxiter=200)
    except (ValueError, RuntimeError):
        return None


def prob_above(S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> float:
    """Risk-neutral P(S_T > K) under flat vol (N(d2))."""
    if T <= 0 or sigma <= 0:
        return 1.0 if S > K else 0.0
    _, d2 = _d1d2(S, K, T, r, q, sigma)
    return float(norm.cdf(d2))


def strike_for_delta(S: float, T: float, r: float, sigma: float, target: float, cp: str,
                     q: float = 0.0) -> float:
    """Strike whose BS delta equals target (e.g. 0.25 call, -0.25 put)."""
    lo, hi = S * 0.05, S * 5
    f = lambda K: delta(S, K, T, r, sigma, cp, q) - target  # noqa: E731
    try:
        return brentq(f, lo, hi, xtol=1e-6)
    except ValueError:
        return float("nan")


def vec_price(S: np.ndarray, K: float, T: float, r: float, sigma: float, cp: str,
              q: float = 0.0) -> np.ndarray:
    """Vectorised over spot (used to mark still-open legs at an evaluation date)."""
    S = np.asarray(S, dtype=float)
    if T <= 0 or sigma <= 0:
        return np.maximum(S - K, 0) if cp == "C" else np.maximum(K - S, 0)
    v = sigma * math.sqrt(T)
    with np.errstate(divide="ignore", invalid="ignore"):
        d1 = (np.log(np.maximum(S, 1e-12) / K) + (r - q + 0.5 * sigma ** 2) * T) / v
    d2 = d1 - v
    if cp == "C":
        return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
    return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)
