"""Everything else a rule would have flagged on the same day, and how those names did.
This is the precision check: a rule that caught the case but also flagged fifty names that went
nowhere is noise, not edge."""
from __future__ import annotations

import datetime as dt
import time

import numpy as np
import pandas as pd

from ..config import load_config
from ..util import log, money, pct
from .pit import INCOME_Q, Facts

HORIZONS = {"3m": 63, "6m": 126, "12m": 252}
OUTCOME_FORMS = {"25-NSE": "delisted", "25": "delisted", "15-12B": "deregistered", "15-12G": "deregistered",
                 "15-15D": "deregistered"}


def _period_label(end: dt.date) -> str:
    mid = end - dt.timedelta(days=45)
    return f"CY{mid.year}Q{(mid.month - 1) // 3 + 1}"


def _prev_year(label: str) -> str:
    return f"CY{int(label[2:6]) - 1}{label[6:]}"


def _next_q(label: str) -> str:
    y, q = int(label[2:6]), int(label[-1])
    return f"CY{y + (q == 4)}Q{1 if q == 4 else q + 1}"


def _by_priority(sec, tags: list[str], period: str, unit: str = "USD", taxonomy: str = "us-gaap") -> pd.DataFrame:
    parts = []
    for rank, tag in enumerate(tags):
        f = sec.frame(tag, period, unit, taxonomy=taxonomy, ttl=30 * 86400)
        if not f.empty:
            parts.append(f.assign(rank=rank))
    if not parts:
        return pd.DataFrame(columns=["cik", "val", "end", "entityName"])
    df = pd.concat(parts, ignore_index=True).sort_values(["cik", "rank"])
    return df.drop_duplicates("cik")


def _shares(sec, label: str, d: dt.date) -> pd.Series:
    parts = []
    for per in (f"{label}I", f"{_next_q(label)}I"):
        f = sec.frame("EntityCommonStockSharesOutstanding", per, "shares", taxonomy="dei", ttl=30 * 86400)
        if not f.empty:
            parts.append(f[f["end"] <= d.isoformat()])
    f = sec.frame("CommonStockSharesOutstanding", f"{label}I", "shares", ttl=30 * 86400)
    if not f.empty:
        parts.append(f.assign(end="0000"))      # balance-sheet count only as a fallback
    if not parts:
        return pd.Series(dtype=float)
    df = pd.concat(parts).sort_values(["cik", "end"], ascending=[True, False]).drop_duplicates("cik")
    return df.set_index("cik")["val"]


def _download(tickers: list[str], start: dt.date, end: dt.date) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), 150):
        batch = tickers[i:i + 150]
        try:
            df = yf.download(batch, start=start.isoformat(), end=end.isoformat(), interval="1d",
                             auto_adjust=False, actions=True, group_by="ticker", threads=True, progress=False)
        except Exception as e:
            log.warning("lookalike prices batch %d: %s", i, e)
            continue
        if df is None or df.empty:
            continue
        for t in batch:
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
            except KeyError:
                continue
            sub = sub.dropna(subset=["Close"])
            if len(sub) < 5:
                continue
            sub.index = pd.DatetimeIndex(sub.index.tz_localize(None) if sub.index.tz else sub.index)
            splits = sub.get("Stock Splits", pd.Series(0.0, index=sub.index)).fillna(0.0)
            ratio = splits.where(splits > 0, 1.0)
            later = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
            adj = sub.get("Adj Close", sub["Close"])
            out[t] = pd.DataFrame({"close": sub["Close"] * later, "adj_close": adj,
                                   "adj_open": sub["Open"] * adj / sub["Close"], "volume": sub["Volume"] / later})
        time.sleep(1.0)
    return out


def _outcome(sec, cik: int, after: dt.date) -> str:
    """What happened to a filer that no longer has a ticker: bankruptcy, delisting after a deal,
    deregistration, or still reporting (ticker changed, new holding company, or never listed)."""
    try:
        f = sec.all_filings(cik, since=after)
    except Exception:
        return "unknown"
    if f.empty:
        return "no filings since"
    items = f.get("items", pd.Series("", index=f.index)).fillna("").astype(str)
    periodic = f.loc[f["form"].isin(["10-K", "10-Q"]), "filingDate"]
    last_periodic = periodic.iloc[-1] if len(periodic) else None
    if ((f["form"] == "8-K") & items.str.contains("1.03", regex=False)).any():
        when = f.loc[(f["form"] == "8-K") & items.str.contains("1.03", regex=False), "filingDate"].iloc[0]
        return f"bankruptcy filing (8-K 1.03) {when}"
    for form, label in OUTCOME_FORMS.items():
        if (f["form"] == form).any():
            when = f.loc[f["form"] == form, "filingDate"].iloc[-1]
            if last_periodic and last_periodic > (dt.date.fromisoformat(when) + dt.timedelta(days=120)).isoformat():
                continue   # a Form 25 for notes or another class; the company kept reporting
            merger = ((f["form"] == "8-K") & items.str.contains("2.01", regex=False)).any()
            return f"{label} {when}" + (" after a completed deal (8-K 2.01)" if merger else "")
    return (f"still reporting (last 10-K/10-Q {last_periodic}); ticker changed, new holding company or "
            f"never listed" if last_periodic else f"no periodic reports since; last filing {f['filingDate'].iloc[-1]}")


def inflection_lookalikes(cd, d: dt.date, p: dict, max_outcomes: int = 30) -> dict:
    """Apply the quarterly-inflection rule to every SEC filer for the case's quarter on day d."""
    sec = cd.sec
    q_end = dt.date.fromisoformat(next(iter(cd.facts.quarters(INCOME_Q, d))))
    label = _period_label(q_end)
    cur = _by_priority(sec, INCOME_Q, label)
    old = _by_priority(sec, INCOME_Q, _prev_year(label))
    df = cur[["cik", "val", "entityName"]].merge(
        old[["cik", "val"]].rename(columns={"val": "ya"}), on="cik", how="inner")
    df = df[(df["val"] > 0) & ((df["ya"] <= 0) | (df["val"] >= p["inflection_multiple"] * df["ya"]))].copy()
    df["shares"] = df["cik"].map(_shares(sec, label, d))
    all_t = sec.tickers()
    listed = all_t
    if "exchange" in all_t:
        from ..screens.universe import listed_tickers
        listed = listed_tickers(all_t, getattr(cd, "cfg", None) or load_config())
    df["any_ticker"] = df["cik"].map(all_t.drop_duplicates("cik").set_index("cik")["ticker"])
    df["ticker"] = df["cik"].map(listed.drop_duplicates("cik").set_index("cik")["ticker"])
    priced = df.dropna(subset=["ticker", "shares"])
    px = _download(sorted(set(priced["ticker"]) | {"SPY"}), d - dt.timedelta(days=40), dt.date.today())
    rows = []
    for _, r in priced.iterrows():
        h = px.get(r["ticker"])
        if h is None or h.loc[:pd.Timestamp(d)].empty:
            continue
        upto = h.loc[:pd.Timestamp(d)]
        if (pd.Timestamp(d) - upto.index[-1]).days > 7:
            continue
        mc = upto["close"].iloc[-1] * r["shares"]
        if not mc or mc <= 0:
            continue
        ey = 4 * r["val"] / mc
        if ey < p["inflection_min_ey"] or ey > 5:          # > 500% usually means a units error
            continue
        nxt = h[h.index > pd.Timestamp(d)]
        if nxt.empty:
            continue
        base = float(nxt["adj_open"].iloc[0]) if "adj_open" in nxt and pd.notna(nxt["adj_open"].iloc[0]) \
            else float(nxt["adj_close"].iloc[0])
        after = nxt["adj_close"]
        fwd = {k: (float(after.iloc[n - 1] / base - 1) if len(after) >= n else None) for k, n in HORIZONS.items()}
        dv = float((upto["close"] * upto["volume"]).tail(20).median())
        rows.append({"ticker": r["ticker"], "name": r["entityName"], "cik": int(r["cik"]), "quarter_income": float(r["val"]),
                     "year_ago": float(r["ya"]), "market_cap": float(mc), "earnings_yield": float(ey),
                     "dollar_vol_20d": dv, "in_universe": bool(mc >= 1e8 and dv >= 5e5), **fwd})
    res = pd.DataFrame(rows)
    spy = px.get("SPY")
    spy_fwd = {}
    if spy is not None:
        snx = spy[spy.index > pd.Timestamp(d)]
        if len(snx):
            s_base = float(snx["adj_open"].iloc[0]) if "adj_open" in snx else float(snx["adj_close"].iloc[0])
            spy_fwd = {k: (float(snx["adj_close"].iloc[n - 1] / s_base - 1) if len(snx) >= n else None)
                       for k, n in HORIZONS.items()}

    def stats(x: pd.DataFrame) -> dict:
        o = {"n": int(len(x))}
        for k in HORIZONS:
            v = x[k].dropna() if k in x else pd.Series(dtype=float)
            o[k] = {"n": int(len(v)), "median": float(v.median()) if len(v) else None,
                    "mean": float(v.mean()) if len(v) else None,
                    "hit_rate": float((v > 0).mean()) if len(v) else None,
                    "beat_spy": float((v > (spy_fwd.get(k) or 0)).mean()) if len(v) and spy_fwd.get(k) is not None else None}
        return o

    no_ticker = df[df["any_ticker"].isna()]
    off_exchange = df[df["any_ticker"].notna() & df["ticker"].isna()]
    got_price = set(t for t in priced["ticker"] if t in px and not px[t].loc[:pd.Timestamp(d)].empty)
    no_price = priced[~priced["ticker"].isin(got_price)]
    outcomes = [{"cik": int(r["cik"]), "name": r["entityName"], "outcome": _outcome(sec, int(r["cik"]), d)}
                for _, r in no_ticker.head(max_outcomes).iterrows()]
    case_row = res[res["cik"] == cd.cik] if not res.empty else pd.DataFrame()
    out = {"date": d.isoformat(), "quarter": label, "rule": {k: v for k, v in p.items() if k.startswith("inflection")},
           "turned_or_doubled": int(len(df)), "flagged_priced": stats(res) if not res.empty else {"n": 0},
           "flagged_in_universe": stats(res[res["in_universe"]]) if not res.empty else {"n": 0},
           "spy": spy_fwd, "no_current_ticker": int(no_ticker.shape[0]),
           "off_main_exchanges": int(off_exchange.shape[0]), "no_price_but_ticker": int(no_price.shape[0]),
           "no_ticker_outcomes": outcomes,
           "case_included": not case_row.empty,
           "top": res.sort_values("earnings_yield", ascending=False).head(40).to_dict("records") if not res.empty else []}
    out["text"] = _text(out)
    return out


def _text(o: dict) -> str:
    a, u = o["flagged_priced"], o["flagged_in_universe"]
    if not a.get("n"):
        return f"On {o['date']} no other priced company met the rule for {o['quarter']}."
    lines = ["**Read these as an upper bound.** The cross-section uses XBRL frames (figures as later restated, "
             "and filers who reported after this day), and only names that still trade can be priced. "
             "Entry is the next session's open.", "",
             f"On {o['date']} ({o['quarter']} results), {o['turned_or_doubled']} filers had quarterly profit "
             f"that turned positive or doubled; {a['n']} with a current price also met the earnings-yield bar "
             f"({u['n']} inside the size/liquidity universe). Not assessable: {o['no_current_ticker']} filers "
             f"have no current ticker (the survivorship gap; outcomes of up to 30 below), "
             f"{o.get('off_main_exchanges', 0)} trade off the main exchanges (excluded, as in the live scan) and "
             f"{o['no_price_but_ticker']} listed names had no Yahoo prices.", "",
             "| Group | n | 6m median | 6m hit rate | 6m beat SPY | 12m median | 12m hit rate | 12m beat SPY |",
             "|---|---|---|---|---|---|---|---|"]
    for name, s in (("All flagged", a), ("In universe", u)):
        if s.get("n"):
            lines.append(f"| {name} | {s['n']} | {pct(s['6m']['median'])} | {pct(s['6m']['hit_rate'])} | "
                         f"{pct(s['6m']['beat_spy'])} | {pct(s['12m']['median'])} | {pct(s['12m']['hit_rate'])} | "
                         f"{pct(s['12m']['beat_spy'])} |")
    lines.append(f"| SPY | | {pct(o['spy'].get('6m'))} | | | {pct(o['spy'].get('12m'))} | | |")
    lines += ["", "Top flagged by earnings yield:", "", "| Ticker | Name | Mkt cap | Annualised E/P | 6m | 12m | In universe |",
              "|---|---|---|---|---|---|---|"]
    for r in o["top"][:20]:
        lines.append(f"| {r['ticker']} | {str(r['name'])[:40]} | {money(r['market_cap'])} | {pct(r['earnings_yield'])} | "
                     f"{pct(r['6m'])} | {pct(r['12m'])} | {'yes' if r['in_universe'] else 'no'} |")
    if o["no_ticker_outcomes"]:
        lines += ["", "Filers whose profit turned or doubled but have no current ticker (not priced, so the "
                  "yield bar could not be checked):", ""]
        lines += [f"- {x['name']} (CIK {x['cik']}): {x['outcome']}" for x in o["no_ticker_outcomes"]]
    return "\n".join(lines)
