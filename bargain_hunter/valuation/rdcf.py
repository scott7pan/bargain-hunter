"""Reverse DCF: what growth does today's price imply?

`python -m bargain_hunter rdcf --price 120 --shares 2.4e9 --fcf 6e9 --net-cash 1e10`
solves for the 10-year FCF growth rate that justifies the price, given a discount
rate and terminal growth. Compare it with your own view of the business: if the
market implies 8% growth and you can defend 25%, that is the "futuristic eye" gap.
"""
from __future__ import annotations

import argparse
import json

from scipy.optimize import brentq


def dcf_value(fcf: float, growth: float, years: int, r: float, g_term: float,
              fade: bool = True) -> float:
    """PV of FCF growing at `growth` (linearly fading to g_term if fade) plus terminal value."""
    pv, cf = 0.0, fcf
    for t in range(1, years + 1):
        g = growth + (g_term - growth) * (t - 1) / max(years - 1, 1) if fade else growth
        cf *= 1 + g
        pv += cf / (1 + r) ** t
    tv = cf * (1 + g_term) / (r - g_term)
    return pv + tv / (1 + r) ** years


def implied_growth(price: float, shares: float, fcf: float, net_cash: float = 0.0, r: float = 0.09,
                   g_term: float = 0.03, years: int = 10, fade: bool = True) -> float | None:
    ev = price * shares - net_cash
    if fcf <= 0 or ev <= 0:
        return None
    f = lambda g: dcf_value(fcf, g, years, r, g_term, fade) - ev  # noqa: E731
    try:
        return brentq(f, -0.5, 2.0)
    except ValueError:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bargain_hunter rdcf")
    ap.add_argument("--price", type=float, required=True)
    ap.add_argument("--shares", type=float, required=True)
    ap.add_argument("--fcf", type=float, required=True, help="normalised annual free cash flow (after SBC if material)")
    ap.add_argument("--net-cash", type=float, default=0.0,
                    help="cash minus debt; for net debt write it with '=' (--net-cash=-6.5e9)")
    ap.add_argument("--rate", type=float, default=0.09, help="discount rate")
    ap.add_argument("--terminal", type=float, default=0.03)
    ap.add_argument("--years", type=int, default=10)
    ap.add_argument("--no-fade", action="store_true", help="constant growth instead of fading to terminal")
    a = ap.parse_args(argv)
    g = implied_growth(a.price, a.shares, a.fcf, a.net_cash, a.rate, a.terminal, a.years, not a.no_fade)
    print(json.dumps({"implied_initial_fcf_growth": None if g is None else round(g, 4),
                      "fade_to_terminal": not a.no_fade, "discount_rate": a.rate, "terminal_growth": a.terminal,
                      "years": a.years}, indent=2))
    return 0
