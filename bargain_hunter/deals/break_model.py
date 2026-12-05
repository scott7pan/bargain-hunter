"""The pre-registered break-risk test (research/studies/break_model_PREREG.md).

Fit on cash deals announced 2012-2021, test once on 2022-2025:
- baseline: logistic regression of completion on the gross spread at the proxy date (and the
  market-implied completion probability where the pre-deal price is known);
- model: baseline plus the filing features.
Keep the model only if it cuts test log-loss by 5% or more AND a rule that buys deals where the
model's probability beats the baseline's by 10+ points earns T-bills + 3pp a year on 30+ deals.
"""
from __future__ import annotations

import datetime as dt
import glob
import gzip
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from ..util import ROOT, log

DATA = ROOT / "research" / "studies" / "deals"
GOOD = {"closed": 1, "topped": 1, "broken": 0}
REG = ["reg_hsr", "reg_cfius", "reg_eu", "reg_china", "reg_uk", "reg_bank", "reg_insurance", "reg_fcc",
       "reg_energy", "reg_gaming", "reg_foreign_other", "reg_state_money"]
FLAGS = ["no_financing_condition", "debt_commitment", "equity_commitment", "go_shop", "majority_of_minority",
         "tender_offer", "private_equity", "management_rollover", "unsolicited_history", "foreign_buyer",
         "ticking_fee", "cvr", "has_reverse_fee"]
NUMS = ["n_regulators", "log_value", "premium", "target_fee_pct", "reverse_fee_pct", "support_pct",
        "days_to_outside", "log_price"]


def load(paths: list[Path] | None = None) -> pd.DataFrame:
    rows = []
    for p in paths or sorted(Path(x) for x in glob.glob(str(DATA / "*.jsonl.gz"))):
        for line in gzip.open(p, "rt"):
            rows.append(json.loads(line))
    return frame(rows)


def frame(rows: list[dict]) -> pd.DataFrame:
    out = []
    for d in rows:
        t, f, p, o = d.get("terms", {}), d.get("features", {}), d.get("prices", {}), d.get("outcome", {})
        cash, ratio = t.get("cash"), t.get("ratio")
        r = {"cik": d["cik"], "name": d["name"], "ticker": (d.get("tickers") or [None])[0], "file_date": d["file_date"],
             "year": int(d["file_date"][:4]), "cash": cash, "ratio": ratio, "cvr": bool(t.get("cvr")),
             "label": o.get("label"), "outcome_date": o.get("date"), "price": p.get("latest"),
             "price_date": p.get("latest_date"), "unaffected": p.get("unaffected"), "proxy_date": p.get("proxy_date")}
        for k in REG + [x for x in FLAGS if x not in ("cvr", "has_reverse_fee")]:
            r[k] = bool(f.get(k))
        val = f.get("stated_value_usd")
        r["n_regulators"] = f.get("n_regulators", 0)
        r["log_value"] = math.log10(val) if val and val > 1e6 else np.nan
        r["premium"] = f.get("stated_premium") if f.get("stated_premium") is not None else (
            cash / p["unaffected"] - 1 if cash and p.get("unaffected") else np.nan)
        r["target_fee_pct"] = f["target_fee_usd"] / val if f.get("target_fee_usd") and val else np.nan
        r["reverse_fee_pct"] = f["reverse_fee_usd"] / val if f.get("reverse_fee_usd") and val else np.nan
        r["has_reverse_fee"] = bool(f.get("reverse_fee_usd"))
        r["support_pct"] = f.get("support_pct", 0.0)
        anchor = p.get("latest_date") or d["file_date"]
        r["days_to_outside"] = ((dt.date.fromisoformat(f["outside_date"]) - dt.date.fromisoformat(anchor)).days
                                if f.get("outside_date") else np.nan)
        r["log_price"] = math.log10(p["latest"]) if p.get("latest") else np.nan
        out.append(r)
    df = pd.DataFrame(out)
    if df.empty:
        return df
    df["spread"] = df["cash"] / df["price"] - 1
    df["implied_p"] = ((df["price"] - df["unaffected"]) / (df["cash"] - df["unaffected"])).where(
        df["cash"] > df["unaffected"]).clip(0, 1)
    df["y"] = df["label"].map(GOOD)
    return df


def usable(df: pd.DataFrame) -> pd.DataFrame:
    """Cash deals (CVRs allowed), resolved, with a sane price at the proxy date."""
    m = df["cash"].notna() & df["ratio"].isna() & df["y"].notna() & df["price"].notna()
    m &= (df["price"] / df["cash"]).between(0.6, 1.15)
    return df[m].copy()


def _design(df: pd.DataFrame, cols_num: list[str], cols_flag: list[str], stats: dict | None = None):
    X = pd.DataFrame(index=df.index)
    stats = stats or {}
    for c in cols_num:
        v = pd.to_numeric(df[c], errors="coerce")
        if c not in stats:
            stats[c] = (float(v.median()) if v.notna().any() else 0.0, float(v.std()) if v.notna().sum() > 1 else 1.0)
        med, sd = stats[c]
        X[c + "_missing"] = v.isna().astype(float)
        X[c] = ((v.fillna(med) - med) / (sd or 1.0)).clip(-5, 5)
    for c in cols_flag:
        X[c] = df[c].astype(float)
    return X, stats


def _spread_cols(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    d["spread_c"] = d["spread"].clip(-0.05, 0.6)
    d["log1p_spread"] = np.log1p(d["spread_c"].clip(lower=-0.04))
    return d


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, with_features: bool, use_implied: bool, C: float = 0.5):
    from sklearn.linear_model import LogisticRegression
    num = ["spread_c", "log1p_spread"] + (["implied_p"] if use_implied else [])
    flags: list[str] = []
    if with_features:
        num += NUMS
        flags = REG + FLAGS
    tr, te = _spread_cols(train), _spread_cols(test)
    Xtr, stats = _design(tr, num, flags)
    Xte, _ = _design(te, num, flags, stats)
    Xte = Xte[Xtr.columns]
    m = LogisticRegression(C=C, max_iter=5000)
    m.fit(Xtr.values, train["y"].values)
    coef = dict(zip(Xtr.columns, m.coef_[0]))
    return m.predict_proba(Xte.values)[:, 1], coef


def metrics(y: np.ndarray, p: np.ndarray) -> dict:
    from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
    p = np.clip(p, 1e-4, 1 - 1e-4)
    out = {"n": int(len(y)), "breaks": int((y == 0).sum()), "log_loss": float(log_loss(y, p, labels=[0, 1])),
           "brier": float(brier_score_loss(y, p))}
    out["auc"] = float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else None
    return out


def rule_returns(test: pd.DataFrame, p_model: np.ndarray, p_base: np.ndarray, tbill: dict[int, float],
                 exit_prices: dict | None = None, edge: float = 0.10) -> dict:
    """Buy at the proxy-date price when the model beats the baseline by `edge`; a completed cash
    deal pays the cash (CVRs ignored); a break exits at the first price after the termination
    (or the pre-deal price when that is unknown)."""
    t = test.assign(p_model=p_model, p_base=p_base)
    pick = t[(t["p_model"] - t["p_base"]) >= edge]
    rets, days, bills = [], [], []
    for _, r in pick.iterrows():
        start = dt.date.fromisoformat(r["price_date"] or r["file_date"])
        end = dt.date.fromisoformat(r["outcome_date"]) if r["outcome_date"] else start + dt.timedelta(days=180)
        if r["y"] == 1:
            exit_px = r["cash"]
        else:
            exit_px = (exit_prices or {}).get(r["cik"]) or r["unaffected"]
        if not exit_px:
            continue
        n = max((end - start).days, 7)
        rets.append(exit_px / r["price"] - 1)
        days.append(n)
        bills.append(tbill.get(start.year, 0.04) * n / 365)
    if not rets:
        return {"n": 0}
    return {"n": len(rets), "breaks": int((pick["y"] == 0).sum()), "mean_ret": float(np.mean(rets)),
            "ann_time_weighted": float(np.sum(rets) / np.sum(days) * 365),
            "tbill_ann": float(np.sum(bills) / np.sum(days) * 365)}


def run(tbill: dict[int, float] | None = None, exit_prices: dict | None = None, df: pd.DataFrame | None = None) -> dict:
    df = usable(load() if df is None else df)
    train, test = df[df["year"] <= 2021], df[df["year"] >= 2022]
    res: dict = {"n_train": len(train), "n_test": len(test), "train_breaks": int((train["y"] == 0).sum()),
                 "test_breaks": int((test["y"] == 0).sum())}
    if len(train) < 50 or len(test) < 20 or train["y"].nunique() < 2:
        res["status"] = "not enough data"
        return res
    use_implied = bool(df["implied_p"].notna().mean() >= 0.7)
    res["baseline_uses_implied_p"] = use_implied
    if not use_implied:
        df["implied_p"] = np.nan
    pb, coef_b = fit_predict(train, test, False, use_implied)
    pm, coef_m = fit_predict(train, test, True, use_implied)
    y = test["y"].values
    res["baseline"], res["model"] = metrics(y, pb), metrics(y, pm)
    res["log_loss_improvement"] = 1 - res["model"]["log_loss"] / res["baseline"]["log_loss"]
    res["rule"] = rule_returns(test, pm, pb, tbill or {}, exit_prices)
    res["top_coefficients"] = dict(sorted(coef_m.items(), key=lambda kv: -abs(kv[1]))[:12])
    r = res["rule"]
    res["criteria"] = {
        "1_log_loss_5pct": res["log_loss_improvement"] >= 0.05,
        "2_rule_30_deals_tbill_plus_3": bool(r.get("n", 0) >= 30 and r["ann_time_weighted"] >= r["tbill_ann"] + 0.03),
        "3_labels_hand_checked": None,          # filled in by the hand check
    }
    res["keep"] = res["criteria"]["1_log_loss_5pct"] and res["criteria"]["2_rule_30_deals_tbill_plus_3"]
    log.info("break model: %s", json.dumps({k: v for k, v in res.items() if k != "top_coefficients"}, default=str))
    return res


def tbill_by_year() -> dict[int, float]:
    """Average 13-week T-bill yield by calendar year (^IRX via Yahoo)."""
    try:
        import yfinance as yf
        h = yf.Ticker("^IRX").history(start="2011-12-01", end=dt.date.today().isoformat())["Close"].dropna()
        return {int(y): float(v) / 100 for y, v in h.groupby(h.index.year).mean().items()}
    except Exception as e:
        log.warning("T-bill history unavailable: %s", e)
        return {}


def break_exit_prices(df: pd.DataFrame) -> dict:
    """First close after the termination filing, for broken deals whose target still trades."""
    out = {}
    try:
        import yfinance as yf
    except Exception:
        return out
    for _, r in df[(df["y"] == 0) & df["ticker"].notna() & df["outcome_date"].notna()].iterrows():
        try:
            d0 = dt.date.fromisoformat(r["outcome_date"])
            h = yf.Ticker(r["ticker"]).history(start=d0.isoformat(), end=(d0 + dt.timedelta(days=10)).isoformat())
            h = h[h.index.strftime("%Y-%m-%d") > r["outcome_date"]]
            if len(h):
                out[r["cik"]] = float(h["Close"].iloc[0])
        except Exception:
            continue
    return out


def report(res: dict, sample: pd.DataFrame) -> str:
    def m(k):
        x = res.get(k, {})
        return f"log-loss {x.get('log_loss', float('nan')):.4f}, Brier {x.get('brier', float('nan')):.4f}, AUC {x.get('auc') or float('nan'):.3f}"
    r = res.get("rule", {})
    lines = ["# Merger break-risk model: result of the pre-registered test", "",
             f"Run {dt.date.today()}. Criteria: `break_model_PREREG.md`.", "",
             f"- Deals used: {res.get('n_train')} train (2012-2021, {res.get('train_breaks')} breaks), "
             f"{res.get('n_test')} test (2022-2025, {res.get('test_breaks')} breaks).",
             f"- Baseline (spread{' + implied probability' if res.get('baseline_uses_implied_p') else ' only'}): {m('baseline')}.",
             f"- Model (baseline + filing features): {m('model')}.",
             f"- Log-loss improvement: {res.get('log_loss_improvement', float('nan')):.1%} (needs 5%).",
             f"- Rule (model beats baseline by 10+ points): {r.get('n', 0)} deals, {r.get('breaks', 0)} breaks"
             + (f", {r['ann_time_weighted']:.1%}/yr vs T-bills {r['tbill_ann']:.1%}/yr" if r.get('n') else "") + " (needs 30+ deals and T-bills + 3pp).",
             f"- Criteria: {res.get('criteria')}.", f"- **Keep the model: {res.get('keep')}** (pending the hand check of labels).", "",
             "## Largest coefficients (standardised)", ""]
    lines += [f"- {k}: {v:+.2f}" for k, v in (res.get("top_coefficients") or {}).items()]
    lines += ["", "## Hand-check sample (30 random resolved deals)", "", "| name | announced | label | outcome date |", "|---|---|---|---|"]
    lines += [f"| {s['name']} | {s['file_date']} | {s['label']} | {s['outcome_date']} |" for _, s in sample.iterrows()]
    return "\n".join(lines) + "\n"


def main(out_dir: Path) -> dict:
    df = load()
    u = usable(df)
    res = run(tbill_by_year(), break_exit_prices(u[u["year"] >= 2022]), df=df)
    res["coverage"] = {"announcements": len(df), "cash_deals": int((df["cash"].notna() & df["ratio"].isna()).sum()),
                       "labels": df["label"].value_counts().to_dict(), "usable": len(u),
                       "with_proxy_price": int(df["price"].notna().sum()), "with_unaffected": int(df["unaffected"].notna().sum())}
    sample = u.sample(min(30, len(u)), random_state=20261205)[["name", "file_date", "label", "outcome_date", "cik"]]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "break_model_results.json").write_text(json.dumps(res, indent=1, default=str))
    (out_dir / "break_model_results.md").write_text(report(res, sample))
    return res
