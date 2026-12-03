"""Fund discounts with near-exact fair value: BDCs below NAV (SEC XBRL),
closed-end funds at unusually wide discounts (CEFConnect), SPACs below the
cash held in trust per share."""
from __future__ import annotations

import pandas as pd

from ..data import markets
from ..data.sec import quarter_end_frames
from ..util import log, pct
from .base import Candidate, Context, clip01, screen

BDC_Q = ["NAV trend over 8 quarters and non-accruals; is NII covering the dividend?",
         "Management fee structure, insider buying, buyback authorisation; catalyst to close the discount."]
CEF_Q = ["Why is the discount wide now (distribution cut, rate moves, tax-loss selling)?",
         "Activist holders (13D/G), tender offers, conversion or liquidation proposals?",
         "Leverage cost vs portfolio yield; is NAV itself at risk?"]
SPAC_Q = ["Trust value per share today incl. accrued interest; redemption deadline and extension votes.",
          "Is there a business combination announced? Rights/warrants attached?",
          "Annualised return if redeemed at the deadline; any risk to the trust (sponsor loans, taxes)."]


def _frame_latest(ctx: Context, tag: str, unit: str) -> pd.DataFrame:
    parts = [ctx.sec.frame(tag, p, unit) for p in quarter_end_frames(ctx.asof, 3)]
    parts = [p for p in parts if not p.empty]
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts).sort_values(["cik", "end"], ascending=[True, False])
    return df.drop_duplicates("cik")


@screen("funds")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("funds")
    out: list[Candidate] = []

    # --- Listed funds reporting NAV per share in XBRL (BDCs, many closed-end funds) ----
    nav = _frame_latest(ctx, "NetAssetValuePerShare", "USD-per-shares")
    max_age = int(p.get("nav_max_age_days", 200))
    for _, r in nav.iterrows():
        t = ctx.ticker_for(r["cik"])
        px = ctx.close(t) if t else None
        if not px or not r["val"] or r["val"] <= 0:
            continue
        age = (ctx.asof - pd.Timestamp(r["end"]).date()).days
        if age > max_age:
            continue
        disc = px / r["val"] - 1
        dv = ctx.stats.at[t, "dollar_vol_20d"] if t in ctx.stats.index else 0
        if disc <= -float(p.get("nav_min_discount", 0.15)) and dv >= 2e5:
            out.append(Candidate(
                module="funds", key=f"nav-{t}", tickers=[t], name=r.get("entityName", ""), cik=int(r["cik"]),
                subtype="nav_discount", score=clip01(-disc * 2 - age / 1000), hard_fv=True, quick_fv=float(r["val"]),
                headline=f"price ${px:.2f} vs reported NAV ${r['val']:.2f} at {r['end']} ({pct(disc, 1)}; "
                         f"NAV {age}d old - verify current NAV)",
                metrics={"nav": float(r["val"]), "nav_date": r["end"], "nav_age_days": age, "close": px,
                         "discount": disc},
                questions=["Current NAV (daily for CEFs: fund website / CEFConnect) vs the reported one."] + BDC_Q, instruments=["stock", "cash_secured_put"]))

    # --- Closed-end funds with daily NAV + z-scores (CEFConnect; often bot-blocked) ----
    cef = markets.cef_discounts(ctx.http)
    if not cef.empty and "ticker" in cef:
        dcol = "discount_calc" if "discount_calc" in cef else "discount"
        z = cef["discountzscore1y"] if "discountzscore1y" in cef else pd.Series(index=cef.index, dtype=float)
        for i, r in cef.iterrows():
            d = r.get(dcol)
            if pd.isna(d):
                continue
            d = d / 100 if abs(d) > 1.5 else d   # some feeds use percent
            zz = z.get(i)
            if f"nav-{r['ticker']}" in {c.key for c in out}:
                continue
            if d <= -float(p.get("cef_min_discount", 0.12)) and (pd.isna(zz) or zz <= float(p.get("cef_min_zscore", -2))):
                score = clip01(-d * 2 + (0 if pd.isna(zz) else -zz / 10))
                out.append(Candidate(
                    module="funds", key=f"cef-{r['ticker']}", tickers=[str(r["ticker"])], name=str(r.get("name", "")),
                    subtype="cef_discount", score=score, hard_fv=True, quick_fv=r.get("nav"),
                    headline=f"discount {pct(d, 1)} to NAV" + ("" if pd.isna(zz) else f", 1y z-score {zz:.1f}"),
                    metrics={"price": r.get("price"), "nav": r.get("nav"), "discount": d, "z1y": zz,
                             "category": r.get("categoryname"), "dist_rate_nav": r.get("distributionratenav")},
                    questions=CEF_Q, instruments=["stock"]))
    else:
        log.info("funds: CEF data unavailable this run")

    # --- SPACs below trust --------------------------------------------------------------
    trust = _frame_latest(ctx, "AssetsHeldInTrustNoncurrent", "USD")
    shares = _frame_latest(ctx, "TemporaryEquitySharesOutstanding", "shares")
    rps = _frame_latest(ctx, "TemporaryEquityRedemptionPricePerShare", "USD-per-shares")
    if not trust.empty:
        m = trust[["cik", "val", "end", "entityName"]].rename(columns={"val": "trust"})
        if not shares.empty:
            m = m.merge(shares[["cik", "val"]].rename(columns={"val": "sh"}), on="cik", how="left")
        if not rps.empty:
            m = m.merge(rps[["cik", "val"]].rename(columns={"val": "rps"}), on="cik", how="left")
        min_gap = float(p.get("spac_min_gap", 0.03))
        for _, r in m.iterrows():
            tps = r.get("rps") if pd.notna(r.get("rps")) else (
                r["trust"] / r["sh"] if pd.notna(r.get("sh")) and r.get("sh") else None)
            t = ctx.ticker_for(r["cik"])
            px = ctx.close(t) if t else None
            if not tps or not px or not 5 <= tps <= 15:
                continue
            gap = tps / px - 1
            if gap >= min_gap:
                out.append(Candidate(
                    module="funds", key=f"spac-{t}", tickers=[t], name=r["entityName"], cik=int(r["cik"]),
                    subtype="spac_below_trust", score=clip01(gap * 6), hard_fv=True, quick_fv=float(tps),
                    headline=f"price ${px:.2f} vs trust ~${tps:.2f}/sh at {r['end']} (+{pct(gap, 1)} to trust)",
                    metrics={"trust_per_share": float(tps), "trust_date": r["end"], "close": px, "gap": gap},
                    questions=SPAC_Q, instruments=["stock"]))
    return out
