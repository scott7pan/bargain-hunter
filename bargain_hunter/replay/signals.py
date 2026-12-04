"""Signal definitions evaluated day by day in a replay.

Two kinds:
* live  - the conditions the nightly screens apply today (value runs the real screen code on a
          point-in-time row; the others mirror their screen's conditions and say so).
* proposed - candidate rules from case studies (see research/cases/FIXES.md). They are not in the
          nightly scan until a fix is accepted; the replay measures how they would have done.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

LIVE = "live"
PROPOSED = "proposed"

SIMPLIFICATION_PHRASES = [
    '"placed into receivership"', '"receivership"', '"deconsolidation"', '"discontinued operations"',
    '"renewal rights"', '"strategic alternatives"', '"sale of substantially all"', '"wind down"',
    '"run-off"', '"exit the"',
]

# Signals that cannot be replayed honestly, and why.
NOT_REPLAYABLE = {
    "growth:forward_cheap": "needs consensus estimates as they stood on each day (no free history)",
    "growth:revision_momentum": "needs the consensus revision history (no free history)",
    "value:insider overlay": "the live insider feed (CEO/CFO buys) has no history; the replay's "
                             "proposed insider rule uses EDGAR Form 4s instead",
    "vol, earnings_move, futures, kalshi": "need historical option chains or markets not stored",
    "funds, dual_class": "need NAV or pair data not relevant to single-company cases",
}


@dataclass
class Signal:
    key: str                       # e.g. "value:turnaround_inflection"
    kind: str                      # live | proposed
    description: str
    days: list[str] = field(default_factory=list)       # trading days it was on
    notes: dict[str, str] = field(default_factory=dict)  # day -> detail line

    def fire(self, d: dt.date, note: str = "") -> None:
        iso = d.isoformat()
        if not self.days or self.days[-1] != iso:
            self.days.append(iso)
        if note and iso not in self.notes:
            self.notes[iso] = note


def drawdown(series: pd.Series, d: pd.Timestamp, window: int) -> float | None:
    s = series.loc[:d].tail(window)
    if s.empty or s.max() <= 0:
        return None
    return float(1 - s.iloc[-1] / s.max())


def episodes(days: list[str], gap: int = 7) -> list[tuple[str, str]]:
    """Group fire days into episodes (gaps over `gap` calendar days start a new one)."""
    out: list[list[str]] = []
    for d in days:
        if out and (dt.date.fromisoformat(d) - dt.date.fromisoformat(out[-1][1])).days <= gap:
            out[-1][1] = d
        else:
            out.append([d, d])
    return [(a, b) for a, b in out]
