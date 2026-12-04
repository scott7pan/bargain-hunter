"""Render the historical deal study (deal_study.json) as markdown tables."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

RESOLVED = {"completed", "delisted_below_value", "broken_still_trading", "tendered"}


def _pct(x, d=1) -> str:
    return "n/a" if x is None or x != x else f"{x * 100:.{d}f}%"


def summarise(g: pd.DataFrame) -> dict:
    g = g[g["result"].isin(RESOLVED) & g["ret"].notna()]
    if g.empty:
        return {"n": 0}
    days = g["days"].sum()
    return {"n": len(g), "completed": int((g["result"].isin(["completed", "tendered"])).sum()),
            "broke": int((~g["result"].isin(["completed", "tendered"])).sum()),
            "mean": g["ret"].mean(), "median": g["ret"].median(), "worst": g["ret"].min(),
            "ann_tw": g["ret"].sum() / days * 365, "tbill_tw": g["tbill"].sum() / days * 365,
            "avg_days": g["days"].mean()}


def table(df: pd.DataFrame, by: str, order: list | None = None) -> str:
    rows = ["| " + by + " | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    groups = df.groupby(by, observed=True, dropna=False)
    keys = order or list(groups.groups)
    for k in keys:
        if k not in groups.groups:
            continue
        s = summarise(groups.get_group(k))
        if not s["n"]:
            continue
        rows.append(f"| {k} | {s['n']} | {s['completed']} | {s['broke']} | {_pct(s['mean'])} | {_pct(s['median'])} | "
                    f"{_pct(s['worst'], 0)} | {_pct(s['ann_tw'])} | {_pct(s['tbill_tw'])} | {s['avg_days']:.0f} |")
    return "\n".join(rows)


def render(path: Path) -> str:
    j = json.loads(path.read_text())
    df = pd.DataFrame(j["deals"])
    for c in ("ret", "days", "tbill", "e_spread", "e_implied_p_complete", "e_ann_return"):
        if c not in df:
            df[c] = None
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["kind"] = df["sub"].map({"merger_agreement": "merger"}).fillna("odd-lot tender")
    df["consideration"] = df["terms"].map(lambda t: "stock" if t.get("ratio") and not t.get("cash")
                                          else "cash + stock" if t.get("ratio") else "cash")
    df["spread_bucket"] = pd.cut(df["e_spread"], [-1, 0.0, 0.02, 0.05, 0.10, 0.20, 10],
                                 labels=["<= 0", "0-2%", "2-5%", "5-10%", "10-20%", "> 20%"])
    xs = df["e_ann_return"] - 0.043
    df["screen_rule"] = ((xs >= 0.02) & (xs <= 0.6) & (df["e_spread"] > 0.005)).map({True: "picked by the live rule", False: "not picked"})
    tt = df["terms"]
    clean = df[(df["kind"] == "merger") & (tt.map(lambda t: t.get("role")) == "target") & tt.map(lambda t: bool(t.get("cash")))
               & tt.map(lambda t: not t.get("ratio")) & tt.map(lambda t: not t.get("cvr"))
               & (pd.to_numeric(df["entry"], errors="coerce") >= 1)
               & (pd.to_numeric(df["deal_value"], errors="coerce") / pd.to_numeric(df["entry"], errors="coerce")).between(0.8, 1.35)
               & ~df["name"].str.contains("Acquisition|Capital Corp", case=False, na=False)]
    res = df["result"].value_counts().to_dict()
    out = [f"# Hard-FV deal study: announcements {j['start']} to {j['end']}, priced to {j['asof']}", "",
           f"Deals collected: {len(df)}. Outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(res.items(), key=lambda x: -x[1])) + ".",
           "", "Entry is the next open after the filing. A completed cash deal exits at the cash price; anything else exits at its "
           "last close. 'Delisted below value' means the stock stopped trading under 97% of the deal value (a re-cut, a "
           "stock deal that lost value, or a parse error). Deals still trading are left out unless they look broken. "
           "Dividends are ignored.", "",
           "## Clean sample: cash-only deals, target's own filing, no CVR, price >= $1, offer within 0.8-1.35x the price",
           "Read this section first: the wider tables below still include parse errors (acquirers read as targets, CVR "
           "values left out, stock deals measured unhedged).", "",
           table(clean.assign(all="clean cash deals"), "all"), "",
           table(clean, "spread_bucket", ["<= 0", "0-2%", "2-5%", "5-10%", "10-20%", "> 20%"]), "",
           table(clean, "screen_rule"), "",
           "## All resolved deals (noisy)", table(df.assign(all="all"), "all"), "",
           "## By deal type", table(df, "kind"), "",
           "## Mergers by spread at entry", table(df[df["kind"] == "merger"], "spread_bucket",
                                                   ["<= 0", "0-2%", "2-5%", "5-10%", "10-20%", "> 20%"]), "",
           "## Mergers by consideration", table(df[df["kind"] == "merger"], "consideration"), "",
           "## The live screen's rule (annualised excess over T-bills between 2% and 60%)",
           table(df[df["kind"] == "merger"], "screen_rule"), ""]
    worst = df[df["result"].isin(RESOLVED) & df["ret"].notna()].nsmallest(10, "ret")
    out += ["## Ten worst outcomes", "| ticker | announced | result | spread at entry | return | days |", "|---|---|---|---|---|---|"]
    out += [f"| {r.ticker} | {r.file_date} | {r.result} | {_pct(r.e_spread)} | {_pct(r.ret)} | {r.days:.0f} |" for r in worst.itertuples()]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(render(Path(sys.argv[1])))
