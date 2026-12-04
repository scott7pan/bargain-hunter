"""Performance tracking that can tell edge from market exposure.

Observations: every candidate of every nightly scan (research/queue/<date>/candidates.json) and
every research verdict, PASS included (research/verdicts/<date>/*.json). Entry is the open of the
first session after the scan date; returns are measured against the stock's sector ETF (from its
SEC SIC code), so a month when one sector rallies doesn't look like skill. An idea that reappears
within 60 days counts once.

The weekly scorecard answers four questions:
1. Does research discriminate? Within each module, WATCH/BARGAIN minus PASS (sector-excess).
2. Do the screens rank well? Top vs bottom half of each module's candidates; shortlisted vs not.
3. Are the engine's probabilities calibrated? Stated P(price below entry at ~63 sessions) vs realised.
4. How often is a pack a screen artifact (data or logic error), as flagged by the research?
Option, futures, pair and Kalshi ideas are counted but not scored by the underlying's return.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import Config
from ..util import LEDGER, QUEUE, VERDICTS, dump_json, load_json, log, pct
from .telegram import Telegram, esc

DIRECTIONAL = {"value", "growth", "events", "forced_selling", "smart_money", "idea_flow", "funds"}
SECTOR_ETFS = ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"]


def sector_etf(sic: int | None) -> str:
    """Coarse SIC -> SPDR sector ETF map; SPY when unknown."""
    if not sic:
        return "SPY"
    s = int(sic)
    ranges = [
        (1000, 1099, "XLB"), (1200, 1399, "XLE"), (1400, 1499, "XLB"), (1500, 1799, "XLI"),
        (2000, 2199, "XLP"), (2200, 2399, "XLY"), (2400, 2499, "XLB"), (2500, 2599, "XLY"),
        (2600, 2699, "XLB"), (2700, 2799, "XLC"), (2830, 2836, "XLV"), (2840, 2844, "XLP"),
        (2800, 2899, "XLB"), (2900, 2999, "XLE"), (3000, 3199, "XLY"), (3200, 3399, "XLB"),
        (3400, 3569, "XLI"), (3570, 3579, "XLK"), (3580, 3629, "XLI"), (3630, 3639, "XLY"),
        (3640, 3699, "XLK"), (3710, 3716, "XLY"), (3700, 3799, "XLI"), (3840, 3851, "XLV"),
        (3800, 3899, "XLK"), (3900, 3999, "XLY"), (4000, 4799, "XLI"), (4800, 4899, "XLC"),
        (4955, 4955, "XLI"), (4900, 4999, "XLU"), (5000, 5199, "XLI"), (5400, 5499, "XLP"),
        (5912, 5912, "XLP"), (5200, 5999, "XLY"), (6798, 6798, "XLRE"), (6500, 6599, "XLRE"),
        (6000, 6799, "XLF"), (7000, 7099, "XLY"), (7370, 7379, "XLK"), (7300, 7399, "XLI"),
        (7800, 7999, "XLC"), (8000, 8099, "XLV"), (8700, 8799, "XLI"),
    ]
    for lo, hi, etf in ranges:
        if lo <= s <= hi:
            return etf
    return "SPY"


def _module_pct(cands: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    by: dict[str, list[dict]] = {}
    for c in cands:
        by.setdefault(c["module"], []).append(c)
    for cs in by.values():
        ranked = sorted(cs, key=lambda c: -float(c.get("score") or 0))
        for i, c in enumerate(ranked):
            out[c["id"]] = 1.0 - i / len(ranked)
    return out


def _p_below(v: dict, t_years: float = 0.25) -> float | None:
    """The engine's stated probability that the price is below today's spot after ~63 sessions."""
    from ..valuation.distribution import from_dict
    fv, spot = v.get("fair_value") or {}, v.get("spot")
    if not spot or not isinstance(fv, dict) or not fv.get("scenarios"):
        return None
    try:
        d = from_dict({**fv, "spot": spot})
        x, w = d.nodes(t_years)
        return float(w[x < float(spot)].sum())
    except (ValueError, KeyError, TypeError):
        return None


def observations(queue: Path = QUEUE, verdicts: Path = VERDICTS) -> pd.DataFrame:
    rows = []
    for qdir in sorted(p for p in queue.glob("20*") if p.is_dir()):
        day = qdir.name
        cands = (load_json(qdir / "candidates.json", {}) or {}).get("candidates", [])
        items = {it.get("id") for it in (load_json(qdir / "index.json", {}) or {}).get("items", [])}
        pcts = _module_pct(cands)
        for c in cands:
            rows.append({"level": "candidate", "date": day, "id": c["id"], "module": c["module"],
                         "subtype": c.get("subtype", ""), "ticker": (c.get("tickers") or [None])[0],
                         "cik": c.get("cik"), "score": c.get("score"), "pct": pcts.get(c["id"]),
                         "shortlisted": c["id"] in items})
        for f in sorted((verdicts / day).glob("*.json")):
            if f.name.startswith("_"):
                continue
            v = load_json(f, {}) or {}
            if not v.get("verdict"):
                continue
            from .alerts import normalise
            v = normalise(v)              # score what was alerted (conviction <= 2 / no trigger = PASS)
            rows.append({"level": "verdict", "date": day, "id": v.get("id"), "module": v.get("module"),
                         "subtype": v.get("subtype", ""), "ticker": (v.get("tickers") or [None])[0],
                         "verdict": v["verdict"], "conviction": v.get("conviction"),
                         "artifact": v.get("screen_artifact"), "p_below_63": _p_below(v),
                         "structure": (v.get("best_structure") or {}).get("structure")})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    if "cik" in df:   # verdicts inherit the CIK of the candidate they came from
        ciks = df[df["level"] == "candidate"].dropna(subset=["cik"]).drop_duplicates("id").set_index("id")["cik"]
        m = df["level"] == "verdict"
        df.loc[m, "cik"] = df.loc[m, "id"].map(ciks)
    # one observation per idea per 60 days (re-alerts are not new evidence)
    df["d"] = pd.to_datetime(df["date"])
    df = df.sort_values("d")
    keep, last = [], {}
    for i, r in df.iterrows():
        k = (r["level"], r["id"])
        if k in last and (r["d"] - last[k]).days < 60:
            continue
        last[k] = r["d"]
        keep.append(i)
    return df.loc[keep].drop(columns="d").reset_index(drop=True)


def _sic_map(ciks: list[int], http=None) -> dict[int, int]:
    path = LEDGER / "sic.json"
    cache = {int(k): v for k, v in (load_json(path, {}) or {}).items()}
    missing = [c for c in ciks if c and int(c) not in cache]
    if missing and http is not None:
        from ..data.sec import SEC
        sec = SEC(http)
        for c in missing[:400]:
            try:
                cache[int(c)] = int((sec.submissions(int(c)) or {}).get("sic") or 0)
            except Exception:   # one bad lookup should not stop the scorecard
                cache[int(c)] = 0
        dump_json({str(k): v for k, v in cache.items()}, path)
    return cache


def _prices(tickers: list[str], start: dt.date) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out: dict[str, pd.DataFrame] = {}
    tickers = sorted(set(t for t in tickers if t))
    for i in range(0, len(tickers), 150):
        batch = tickers[i:i + 150]
        df = yf.download(batch, start=start.isoformat(), auto_adjust=True, progress=False,
                         group_by="ticker", threads=True)
        if df is None or df.empty:
            continue
        for t in batch:
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            except KeyError:
                continue
            sub = sub.dropna(subset=["Close"])
            if len(sub):
                out[t] = sub[["Open", "Close"]]
    return out


def performance(cfg: Config, prices: dict[str, pd.DataFrame] | None = None, http=None,
                obs: pd.DataFrame | None = None) -> pd.DataFrame:
    obs = observations() if obs is None else obs
    if obs.empty:
        return obs
    horizons = [int(h) for h in cfg.get_path("tracking.horizons_days", [21, 63, 126, 252])]
    ciks = [int(c) for c in obs.get("cik", pd.Series(dtype=float)).dropna().unique()]
    sics = _sic_map(ciks, http)
    obs["sector_etf"] = [sector_etf(sics.get(int(c))) if pd.notna(c) else "SPY"
                         for c in obs.get("cik", pd.Series([np.nan] * len(obs)))]
    tracked = obs[obs["module"].isin(DIRECTIONAL) & obs["ticker"].notna()].copy()
    if prices is None:
        start = dt.date.fromisoformat(tracked["date"].min()) - dt.timedelta(days=5) if len(tracked) else dt.date.today()
        prices = _prices(list(tracked["ticker"]) + SECTOR_ETFS + ["SPY"], start)

    def fwd(t: str, d0: pd.Timestamp) -> dict:
        p = prices.get(t)
        if p is None:
            return {}
        after = p[p.index > d0]
        if after.empty:
            return {}
        entry = float(after["Open"].iloc[0]) or float(after["Close"].iloc[0])
        out = {"entry": entry}
        for h in horizons:
            if len(after) > h:
                out[h] = float(after["Close"].iloc[h] / entry - 1)
        return out

    recs = []
    for _, r in tracked.iterrows():
        d0 = pd.Timestamp(r["date"])
        s, b = fwd(r["ticker"], d0), fwd(r["sector_etf"], d0) or fwd("SPY", d0)
        if not s:
            continue
        rec = r.to_dict()
        rec["entry"] = s["entry"]
        for h in horizons:
            if h in s:
                rec[f"ret_{h}d"] = s[h]
                if h in b:
                    rec[f"xs_{h}d"] = s[h] - b[h]
        recs.append(rec)
    perf = pd.DataFrame(recs)
    if not perf.empty:
        LEDGER.mkdir(parents=True, exist_ok=True)
        perf.to_csv(LEDGER / "performance.csv", index=False)
    return perf


def _mean(x: pd.Series) -> str:
    x = x.dropna()
    return f"{pct(x.mean(), 1)} (n={len(x)})" if len(x) else "n/a"


def scorecard(perf: pd.DataFrame, obs: pd.DataFrame | None = None) -> str:
    if perf is None or perf.empty:
        return "📈 <b>Scorecard</b>: nothing to score yet (first readings after 21 sessions)."
    lines = ["📈 <b>Weekly scorecard</b> (returns vs sector ETF, entry next open)"]
    h = next((c for c in ("xs_63d", "xs_21d") if c in perf and perf[c].notna().any()), None)
    if h is None:
        lines.append("No idea is 21 sessions old yet.")
        return "\n".join(lines)
    label = h[3:]
    v = perf[perf["level"] == "verdict"]
    if not v.empty:
        lines.append(f"<b>1. Research discrimination</b> ({label}, within module):")
        spreads = []
        for mod, g in v.groupby("module"):
            good, bad = g[g["verdict"].isin(["WATCH", "BARGAIN"])][h].dropna(), g[g["verdict"] == "PASS"][h].dropna()
            if len(good) and len(bad):
                spreads.append((len(good) + len(bad), good.mean() - bad.mean()))
                lines.append(f"  {esc(mod)}: WATCH/BARGAIN {_mean(good)} vs PASS {_mean(bad)}")
        if spreads:
            n = sum(k for k, _ in spreads)
            lines.append(f"  pooled spread {pct(sum(k * s for k, s in spreads) / n, 1)} over {n} verdicts")
    c = perf[perf["level"] == "candidate"]
    if not c.empty:
        lines.append(f"<b>2. Screens</b> ({label}): top half vs bottom half of each module's ranking")
        for mod, g in c.groupby("module"):
            top, bot = g[g["pct"] > 0.5][h], g[g["pct"] <= 0.5][h]
            lines.append(f"  {esc(mod)}: {_mean(top)} vs {_mean(bot)}")
        lines.append(f"  shortlisted {_mean(c[c['shortlisted'] == True][h])} vs not {_mean(c[c['shortlisted'] == False][h])}")
    if "p_below_63" in perf and "ret_63d" in perf:
        cal = perf[(perf["level"] == "verdict") & perf["p_below_63"].notna() & perf["ret_63d"].notna()]
        if len(cal) >= 5:
            cal = cal.assign(bucket=pd.cut(cal["p_below_63"], [0, .2, .4, .6, .8, 1.0], include_lowest=True))
            bits = [f"{b}: said {pct(g['p_below_63'].mean())}, got {pct((g['ret_63d'] < 0).mean())} (n={len(g)})"
                    for b, g in cal.groupby("bucket", observed=True)]
            lines.append("<b>3. Calibration</b> (P below entry at 63 sessions): " + "; ".join(bits))
    if obs is not None and "artifact" in obs:
        a = obs[(obs["level"] == "verdict") & obs["artifact"].notna()]
        if len(a):
            lines.append(f"<b>4. Screen artifacts</b>: {pct(a['artifact'].astype(bool).mean())} of {len(a)} researched packs")
    return "\n".join(lines)


def deal_lines(bk: dict) -> list[str]:
    """Hard-fair-value deals from the deal book: realised returns of resolved deals, breaks
    included, against T-bills over the same days (the review's keep/stop test)."""
    from ..deals import book as B
    r = B.realised(bk)
    if not bk:
        return []
    if r["n"] == 0:
        return [f"<b>5. Hard-FV deals</b>: {r['open']} open in the deal book, none resolved yet."]
    return [f"<b>5. Hard-FV deals</b> (mergers and tenders, entry next open): {r['n']} resolved, "
            f"{r['breaks']} broke, {r['losses']} lost money; mean {pct(r['mean_ret'], 1)} per deal; "
            f"time-weighted {pct(r['ann_time_weighted'], 1)}/yr vs T-bills {pct(r['tbill_ann'], 1)}/yr; {r['open']} open."]


def run(cfg: Config, tg: Telegram) -> dict:
    from ..data.http import Http
    from ..deals import book as B
    obs = observations()
    perf = performance(cfg, http=Http(cfg.sec_user_agent), obs=obs)
    msg = scorecard(perf, obs)
    extra = deal_lines(B.load())
    tg.message("\n".join([msg] + extra))
    log.info("tracked %d observations (%d scored)", len(obs), len(perf))
    return {"observations": len(obs), "scored": len(perf)}
