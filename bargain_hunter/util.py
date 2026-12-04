"""Small shared helpers: paths, dates, JSON, logging."""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("BH_ROOT", Path(__file__).resolve().parent.parent))
STATE = ROOT / "state"                 # cached between runs (GitHub Actions cache), not committed
RESEARCH = ROOT / "research"
QUEUE = RESEARCH / "queue"
VERDICTS = RESEARCH / "verdicts"
MEMOS = RESEARCH / "memos"
LEDGER = ROOT / "ledger"               # committed: alerts sent, tracking, smoke results

log = logging.getLogger("bargain_hunter")


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


# --- NYSE trading calendar (full-day closures). Extend each year. -------------
NYSE_HOLIDAYS = {
    # 2025
    "2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26",
    "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
    # 2026
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    # 2027
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}


def is_trading_day(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in NYSE_HOLIDAYS


CLOSE_SETTLED_ET = dt.time(16, 30)    # treat a session as complete 30 min after the 16:00 ET close


def last_close(now: dt.datetime | None = None) -> dt.date:
    """Last US session that has closed. A run before 16:30 New York time uses the previous session,
    so a morning (European) run never labels today's not-yet-traded session as the as-of day."""
    from zoneinfo import ZoneInfo
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    ny = now.astimezone(ZoneInfo("America/New_York"))
    d = ny.date()
    if not (is_trading_day(d) and ny.time() >= CLOSE_SETTLED_ET):
        d -= dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def last_trading_day(on_or_before: dt.date | None = None) -> dt.date:
    """Trading day on or before a given date; with no date, the last session that has closed."""
    if on_or_before is None:
        return last_close()
    d = on_or_before
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def trading_days_between(a: dt.date, b: dt.date) -> int:
    """Number of trading days in (a, b]."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        if is_trading_day(d):
            n += 1
    return n


def today_utc() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def year_fraction(start: dt.date, end: dt.date) -> float:
    return max((end - start).days, 0) / 365.0


# --- JSON ------------------------------------------------------------------------
def _clean(o: Any) -> Any:
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else round(o, 6)
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    if hasattr(o, "item"):  # numpy scalar
        return _clean(o.item())
    return o


def dump_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(obj), indent=2, ensure_ascii=False) + "\n")


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def fnum(x: Any) -> float | None:
    """Parse numbers that arrive as strings, None, '', or NaN."""
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def pct(x: float | None, digits: int = 0) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def money(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    for unit, div in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if a >= div:
            return f"${x / div:.1f}{unit}"
    return f"${x:,.2f}"
