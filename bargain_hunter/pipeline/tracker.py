"""Performance tracking of every alerted idea vs SPY (underlying price based)."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from ..config import Config
from ..util import LEDGER, log, pct
from .telegram import Telegram, esc


def _closes(tickers: list[str], start: dt.date) -> pd.DataFrame:
    import yfinance as yf
    df = yf.download(sorted(set(tickers)), start=start.isoformat(), auto_adjust=True,
                     progress=False, group_by="column")
    if df is None or df.empty:
        return pd.DataFrame()
    c = df["Close"] if "Close" in df else df
    if isinstance(c, pd.Series):
        c = c.to_frame(tickers[0])
    return c


def performance(cfg: Config, closes: pd.DataFrame | None = None, today: dt.date | None = None) -> pd.DataFrame:
    path = LEDGER / "alerts.csv"
    if not path.exists():
        return pd.DataFrame()
    al = pd.read_csv(path)
    al = al[al["ticker"].notna() & (al["ticker"] != "")]
    if al.empty:
        return al
    bench = cfg.get_path("tracking.benchmark", "SPY")
    horizons = [int(h) for h in cfg.get_path("tracking.horizons_days", [21, 63, 126, 252])]
    today = today or dt.date.today()
    if closes is None:
        start = dt.date.fromisoformat(al["date"].min()) - dt.timedelta(days=7)
        closes = _closes(list(al["ticker"].unique()) + [bench], start)
    rows = []
    for _, a in al.iterrows():
        t, d0 = a["ticker"], pd.Timestamp(a["date"])
        if t not in closes or bench not in closes:
            continue
        s, b = closes[t].dropna(), closes[bench].dropna()
        s, b = s[s.index > d0], b[b.index > d0]   # enter at the next close after the alert
        if s.empty or b.empty:
            continue
        rec = {"date": a["date"], "ticker": t, "module": a["module"], "verdict": a["verdict"],
               "conviction": a["conviction"], "structure": a["structure"], "entry": float(s.iloc[0])}
        for h in horizons:
            if len(s) > h and len(b) > h:
                r = s.iloc[h] / s.iloc[0] - 1
                rb = b.iloc[h] / b.iloc[0] - 1
                rec[f"ret_{h}d"], rec[f"excess_{h}d"] = float(r), float(r - rb)
        rec["ret_to_date"] = float(s.iloc[-1] / s.iloc[0] - 1)
        rec["excess_to_date"] = rec["ret_to_date"] - float(b.iloc[-1] / b.iloc[0] - 1)
        rows.append(rec)
    perf = pd.DataFrame(rows)
    perf.to_csv(LEDGER / "performance.csv", index=False)
    return perf


def scorecard(perf: pd.DataFrame) -> str:
    if perf.empty:
        return "📈 <b>Scorecard</b>: no alerts to track yet."
    lines = [f"📈 <b>Weekly scorecard</b> — {len(perf)} alerted ideas"]
    for verdict, g in perf.groupby("verdict"):
        bits = [f"to date {pct(g['excess_to_date'].mean(), 1)} vs SPY "
                f"(hit {pct((g['excess_to_date'] > 0).mean())})"]
        for col in [c for c in g.columns if c.startswith("excess_") and c.endswith("d")]:
            m = g[col].dropna()
            if len(m):
                bits.append(f"{col[7:]}: {pct(m.mean(), 1)} (n={len(m)})")
        lines.append(f"<b>{esc(verdict)}</b> n={len(g)} · " + " · ".join(bits))
    by_mod = perf.groupby("module")["excess_to_date"].agg(["mean", "count"]).sort_values("mean", ascending=False)
    lines.append("By module: " + ", ".join(f"{esc(m)} {pct(r['mean'], 1)} ({int(r['count'])})"
                                         for m, r in by_mod.iterrows()))
    best = perf.sort_values("excess_to_date", ascending=False).head(3)
    lines.append("Best: " + ", ".join(f"{esc(r['ticker'])} {pct(r['excess_to_date'])}" for _, r in best.iterrows()))
    return "\n".join(lines)


def run(cfg: Config, tg: Telegram) -> dict:
    perf = performance(cfg)
    tg.message(scorecard(perf))
    log.info("tracked %d ideas", len(perf))
    return {"tracked": len(perf)}
