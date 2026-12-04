import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest

from bargain_hunter.valuation import bs, distribution as D, instruments as I, structurer, volmodel

S, R = 50.0, 0.04
ASOF = dt.date(2026, 12, 3)


def test_put_call_parity_and_iv_roundtrip():
    c = bs.price(S, 55, 0.5, R, 0.3, "C")
    p = bs.price(S, 55, 0.5, R, 0.3, "P")
    assert c - p == pytest.approx(S - 55 * math.exp(-R * 0.5), abs=1e-9)
    assert bs.implied_vol(c, S, 55, 0.5, R, "C") == pytest.approx(0.3, abs=1e-5)
    assert bs.implied_vol(0.0001, S, 30, 0.5, R, "C") is None      # below intrinsic
    k = bs.strike_for_delta(S, 0.25, R, 0.3, 0.25, "C")
    assert bs.delta(S, k, 0.25, R, 0.3, "C") == pytest.approx(0.25, abs=1e-6)


def test_scenario_distribution_moments():
    d = D.from_dict({"spot": S, "horizon_months": 12, "scenarios": [
        {"name": "bear", "prob": 0.3, "value": 0, "sigma": 0.2},
        {"name": "base", "prob": 0.7, "value": 80, "sigma": 0.2}]})
    v, w = d.nodes(1.0)
    assert w.sum() == pytest.approx(1.0)
    assert d.expected() == pytest.approx(0.7 * 80, rel=1e-3)
    s = d.summary()
    assert s["prob_below_spot"] == pytest.approx(0.3)
    assert s["worst_case_pct"] == pytest.approx(-1.0)
    with pytest.raises(ValueError):
        D.from_dict({"spot": S, "scenarios": [{"name": "x", "prob": 0.5, "value": 60}]})


@pytest.mark.parametrize("K,T,cp,qty", [(50, 1.0, "C", 1), (45, 0.25, "P", -1), (60, 0.1, "C", 1), (40, 0.5, "P", 1)])
def test_no_edge_under_market_distribution(K, T, cp, qty):
    """Priced at the same vol under a risk-neutral lognormal, any option has ~0 expected P&L."""
    ln = D.LognormalDistribution(spot=S, vol=0.45, drift=R, horizon_years=1)
    prem = bs.price(S, K, T, R, 0.45, cp)
    st = I.Structure("x", [I.Leg("call" if cp == "C" else "put", qty, prem, K, T, 0.45)])
    res = I.evaluate(st, ln, R, S)
    assert abs(res["expected_pnl"]) < 0.01 * max(prem, 1)


def test_capital_and_risk_flags():
    ln = D.LognormalDistribution(spot=S, vol=0.4, drift=R, horizon_years=0.25)
    csp = I.Structure("cash_secured_put", [I.Leg("put", -1, 1.5, 45, 0.25, 0.4)])
    res = I.evaluate(csp, ln, R, S)
    assert res["capital_at_risk"] == pytest.approx(45 - 1.5 * math.exp(R * 0.25), rel=1e-3)
    assert not res["undefined_risk"]
    naked = I.Structure("naked_call", [I.Leg("call", -1, 2.0, 55, 0.25, 0.4)])
    assert I.evaluate(naked, ln, R, S)["undefined_risk"]
    spread = I.Structure("call_vertical", [I.Leg("call", 1, 3.0, 50, 0.5, 0.4), I.Leg("call", -1, 1.0, 60, 0.5, 0.4)])
    r2 = I.evaluate(spread, ln, R, S)
    assert r2["capital_at_risk"] == pytest.approx(2.0 * math.exp(R * 0.5), rel=1e-3)
    assert r2["max_loss_return"] == pytest.approx(-1.0, abs=1e-6)


def _chain():
    rows = []
    for days in [16, 44, 72, 135, 226, 408, 590]:
        e = ASOF + dt.timedelta(days=days)
        for k in np.arange(25, 90, 2.5):
            for cp in "CP":
                iv = 0.45 + 0.15 * max(0, (S - k) / S)
                p = bs.price(S, k, days / 365, R, iv, cp)
                if p >= 0.05:
                    rows.append(dict(expiry=e.isoformat(), cp=cp, strike=k, bid=round(p * 0.97, 2),
                                     ask=round(p * 1.03 + 0.02, 2), oi=100, volume=10))
    return pd.DataFrame(rows)


def test_structurer_prefers_sound_bullish_positions():
    dist = D.from_dict({"spot": S, "horizon_months": 18, "market_vol": 0.45, "scenarios": [
        {"name": "bear", "prob": 0.25, "value": 30, "sigma": 0.3},
        {"name": "base", "prob": 0.5, "value": 70, "sigma": 0.25},
        {"name": "bull", "prob": 0.25, "value": 110, "sigma": 0.3}]})
    res = structurer.rank(dist, _chain(), S, ASOF, R, top=5)
    top = res["top"][0]
    assert top["expected_return"] > 0.2
    assert top["prob_loss"] < 0.7                      # no lottery tickets on top
    assert top["structure"] in {"leaps", "call_vertical", "long_stock", "long_call"}
    sigs = [(r["structure"], str(r["legs"])) for r in res["top"]]
    assert len(sigs) == len(set(sigs))                 # de-duplicated
    assert "long_stock" in res["best_by_type"]


def test_structurer_neutral_view_finds_little_edge():
    dist = D.LognormalDistribution(spot=S, vol=0.45, drift=R, horizon_years=1)
    res = structurer.rank(dist, _chain(), S, ASOF, R, top=3)
    # with bid/ask slippage, nothing should look like a big bargain
    assert max(r["expected_return"] for r in res["top"]) < 0.25


def test_volmodel_recovers_vol():
    rng = np.random.default_rng(1)
    r = rng.normal(0, 0.3 / math.sqrt(252), 900)
    close = pd.Series(100 * np.exp(np.cumsum(r)))
    assert volmodel.close_to_close(close, 250) == pytest.approx(0.3, rel=0.15)
    assert volmodel.har_forecast(close, 21) == pytest.approx(0.3, rel=0.25)


def test_earnings_reactions_window():
    idx = pd.bdate_range("2026-01-01", periods=30)
    c = pd.Series(100.0, index=idx)
    c.iloc[10:] = 110.0            # +10% jump on day 10
    df = pd.DataFrame({"close": c})
    moves = volmodel.earnings_reactions(df, [idx[10].date()])
    assert moves[0] == pytest.approx(math.log(1.1), rel=1e-6)


def test_dispersion_floor_widens_narrow_scenarios_but_keeps_the_mean():
    d = {"spot": 76.1, "horizon_months": 30, "market_vol": 0.75, "scenarios": [
        {"name": "bear", "prob": 0.3, "value": 52, "sigma": 0.3},
        {"name": "base", "prob": 0.45, "value": 112, "sigma": 0.25},
        {"name": "bull", "prob": 0.25, "value": 178, "sigma": 0.3}]}
    raw, fl = D.from_dict(d, floor=0.0), D.from_dict(d, floor=0.8)
    assert raw.effective_log_sd() == pytest.approx(0.544, abs=0.01)
    assert fl.effective_log_sd() == pytest.approx(0.8 * 0.75 * math.sqrt(2.5), rel=1e-6)
    assert fl.expected() == pytest.approx(raw.expected(), rel=0.01)
    v, w = fl.nodes(2.5)
    assert w[v < 76.1].sum() > 0.45                    # was ~0.31 before the floor
    # option IV above market_vol raises the floor further
    assert D.from_dict(d, floor=0.8, floor_vol=0.9).effective_log_sd() == pytest.approx(0.8 * 0.9 * math.sqrt(2.5))


def test_dividends_shrink_in_bad_scenarios_and_kelly_is_capped():
    psec = D.from_dict({"spot": 1.30, "horizon_months": 18, "div_yield": 0.25, "market_vol": 0.35, "scenarios": [
        {"name": "bear", "prob": 0.4, "value": 0.85, "sigma": 0.3},
        {"name": "base", "prob": 0.45, "value": 1.4, "sigma": 0.25},
        {"name": "bull", "prob": 0.15, "value": 2.2, "sigma": 0.25}]})
    res = I.evaluate(I.Structure("long_stock", [I.Leg("stock", 1, 1.30)]), psec, R, 1.30)
    assert res["prob_loss"] > 0.35                     # the reviewer saw 27% with a fixed dividend
    assert 0 <= res["quarter_kelly"] <= 1
    assert "kelly_fraction" not in res


def test_ranking_does_not_reward_leverage():
    """With no edge (the market's own distribution), neither stock nor levered spreads may look
    attractive; with a bullish view, the floored distribution reports a realistic loss rate for
    long-dated spreads (the reviewer's FLEX check showed 46% before the floor)."""
    rows = []
    for days in [30, 90, 180, 365, 730]:
        e = ASOF + dt.timedelta(days=days)
        for k in np.arange(40, 160, 5.0):
            for cp in "CP":
                p = bs.price(76.1, k, days / 365, R, 0.75, cp)
                if p >= 0.05:
                    rows.append(dict(expiry=e.isoformat(), cp=cp, strike=k, bid=round(p * 0.98, 2),
                                     ask=round(p * 1.02 + 0.02, 2), oi=100, volume=10, iv=0.75))
    chain = pd.DataFrame(rows)
    fair = D.LognormalDistribution(spot=76.1, vol=0.75, drift=R, horizon_years=2.0)
    res = structurer.rank(fair, chain, 76.1, ASOF, R, top=10)
    assert max(I.score(r) for r in res["top"]) < 0.06
    flex = D.from_dict({"spot": 76.1, "horizon_months": 30, "market_vol": 0.75, "scenarios": [
        {"name": "bear", "prob": 0.3, "value": 52, "sigma": 0.3},
        {"name": "base", "prob": 0.45, "value": 112, "sigma": 0.25},
        {"name": "bull", "prob": 0.25, "value": 178, "sigma": 0.3}]}, floor_vol=0.75)
    res = structurer.rank(flex, chain, 76.1, ASOF, R, top=10)
    spreads = [r for r in res["top"] if r["structure"] == "call_vertical" and r["eval_years"] > 1.5]
    assert spreads and all(r["prob_loss"] > 0.5 for r in spreads)


def test_cli_rejects_chain_inconsistent_with_spot(tmp_path):
    import json
    from bargain_hunter.valuation import cli
    rows = []
    for k in (70.0, 75.0, 80.0, 85.0):
        for cp in "CP":
            p = bs.price(66.5, k, 0.12, R, 0.6, cp)           # priced off 66.5, not the 80 spot
            rows.append(dict(expiry=(ASOF + dt.timedelta(days=44)).isoformat(), cp=cp, strike=k,
                             bid=round(p * 0.98, 2), ask=round(p * 1.02 + 0.02, 2), oi=100, volume=10))
    pd.DataFrame(rows).to_csv(tmp_path / "chain.csv", index=False)
    (tmp_path / "pack.json").write_text(json.dumps({"price": {"close": 80.0}}))
    (tmp_path / "dist.json").write_text(json.dumps({"spot": 76.0, "horizon_months": 12, "scenarios": [
        {"name": "a", "prob": 0.5, "value": 60}, {"name": "b", "prob": 0.5, "value": 110}]}))
    out = tmp_path / "val.json"
    cli.main(["--dist", str(tmp_path / "dist.json"), "--asof", ASOF.isoformat(), "--out", str(out)])
    res = json.loads(out.read_text())
    assert res["chain_source"] is None
    assert "payout before expiry" in res["warning"] and "pack's last close" in res["warning"]
