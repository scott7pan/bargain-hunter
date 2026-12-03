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
    dist = distribution.from_dict(d)
    chain = pd.read_csv(a.chain) if a.chain else None
    allowed = a.allowed.split(",") if a.allowed else cfg.get_path("valuation.allowed_structures")
    allowed = [x for x in allowed if x != "future"] + (["long_put", "put_debit_spread"]
                                                      if d.get("allow_bearish") else [])
    r = a.rate if a.rate is not None else float(cfg.get_path("valuation.risk_free", 0.04))
    res = structurer.rank(dist, chain, float(d["spot"]), dt.date.fromisoformat(a.asof), r, allowed,
                          slip=float(cfg.get_path("valuation.slippage_fraction", 0.25)), top=a.top,
                          implied_move=a.implied_move)
    if a.out:
        dump_json(res, Path(a.out))
    else:
        json.dump(res, sys.stdout, indent=2, default=str)
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
