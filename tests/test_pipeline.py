"""Offline end-to-end: nightly screens -> packs -> (simulated research) -> alerts -> tracking."""
import datetime as dt
import json

import pandas as pd
import pytest

import bargain_hunter.pipeline.run as runmod
from bargain_hunter.config import load_config
from bargain_hunter.data import markets, prices
from bargain_hunter.data.sec import SEC
from bargain_hunter.data.store import Store
from bargain_hunter.pipeline import alerts, tracker
from bargain_hunter.pipeline.telegram import Telegram, split
from bargain_hunter.screens import base
from bargain_hunter.util import LEDGER, QUEUE, ROOT, VERDICTS, dump_json

import fakemarket as fm


@pytest.fixture(scope="module")
def nightly_result(monkeypatch_module):
    cfg = load_config()
    cfg["modules"]["vol"]["slice_days"] = 1          # scan every optionable name in the test
    fake = fm.FakeHttp()
    rows = []
    for t, cik, name, ex, px, *_ in fm.COMPANIES:
        rows += fm.make_prices(t, px, drawdown=0.5 if t in ("CHEAP", "NETNET") else 0.0,
                               jumps_on=fm.EARNINGS_DATES if t == "CHEAP" else None)
    rows += fm.make_prices("GOOGL", 180.0, vol=0.3)
    rows += [("GOOG",) + r[1:] for r in fm.make_prices("GOOG", 180.0, vol=0.3, noise_of="GOOGL", last_bump=0.03)]
    rows += fm.make_prices("SPY", 600.0, vol=0.15)
    rows = [r for r in rows if r[0] != "GROW"] + fm.make_prices("GROW", 300.0, last_bump=-0.2)

    def fake_update(store, http, tickers, key, today=None):
        store.upsert_prices(rows)
        store.kv_set("first_seed_date", "2021-01-01")
        return {"source": "fake"}

    monkeypatch_module.setattr(runmod.prices, "update_prices", fake_update)
    monkeypatch_module.setattr(runmod.prices, "risk_free_rate", lambda d=0.04: 0.04)
    monkeypatch_module.setattr(runmod, "Http", lambda ua: fake)
    monkeypatch_module.setattr(markets, "term_structure", lambda root, suffix, today: pd.DataFrame(
        [{"contract": f"{root}F27", "approx_expiry": dt.date(2027, 1, 15), "price": 70.0},
         {"contract": f"{root}G27", "approx_expiry": dt.date(2027, 2, 15), "price": 69.5}]))
    monkeypatch_module.setattr(base.opt, "yf_chain", lambda *a, **k: None)
    monkeypatch_module.setattr(markets, "finra_short_interest", lambda t, limit=6: [
        {"settlementDate": "2026-11-14", "currentShortPositionQuantity": 1_000_000, "daysToCoverQuantity": 2.5}])
    monkeypatch_module.setattr(markets, "openfigi_tickers", lambda http, cusips: {})
    from bargain_hunter.data import estimates
    monkeypatch_module.setattr(estimates, "yf_estimates", lambda t: {
        "eps_fy0": 2.0, "eps_fy1": 3.5, "eps_fy2": 5.0, "analysts": 20, "rev90_fy2": 0.25,
        "rev_fy0": 1.5e9, "rev_fy2": 2.6e9} if t == "AIGRO" else None)
    res = runmod.nightly(cfg, fm.ASOF)
    return res, fake


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_all_modules_ran_without_errors(nightly_result):
    res, _ = nightly_result
    errs = {k: v.get("error") for k, v in res["modules"].items() if v.get("status") == "error"}
    assert not errs, errs


def test_expected_candidates(nightly_result):
    day = fm.ASOF.isoformat()
    cands = json.loads((QUEUE / day / "candidates.json").read_text())["candidates"]
    by = {(c["module"], c["key"]) for c in cands}
    assert ("value", "CHEAP") in by
    assert ("value", "GROW") not in by
    assert ("value", "NETNET") in by
    assert any(m == "events" and k.startswith("merger_agreement-TARGT") for m, k in by)
    merger = next(c for c in cands if c["module"] == "events")
    assert merger["metrics"]["offer_price"] == 52.0
    assert merger["metrics"]["spread"] == pytest.approx(52 / 47 - 1, rel=1e-3)
    assert ("funds", "nav-BDCX") in by
    assert ("funds", "spac-SPAK") in by
    assert ("funds", "cef-CEFX") in by
    assert ("dual_class", "GOOGL-GOOG") in by
    assert ("futures", "CL") in by
    assert ("vol", "GROW") in by                       # IV 90% vs ~35% realised
    em = [c for c in cands if c["module"] == "earnings_move"]
    assert em and em[0]["subtype"] == "cheap_event_move"   # history has ~9% earnings jumps
    cheap = next(c for c in cands if c["key"] == "CHEAP")
    assert cheap["metrics"]["insider"] == 78     # insider-monitor overlay applied
    # smart money / idea flow / sharp drops
    assert ("smart_money", "13d-CHEAP") in by
    assert any(m == "smart_money" and k.startswith("short-GROW") for m, k in by)
    fund = [c for c in cands if c["subtype"] == "fund_new_position"]
    assert fund and fund[0]["tickers"] == ["CHEAP"] and fund[0]["metrics"]["new"]
    assert any(m == "idea_flow" and k.startswith("CHEAP") for m, k in by)
    assert any(m == "forced_selling" and k.startswith("drop-GROW") for m, k in by)
    # growth at a fair price
    g = next(c for c in cands if c["module"] == "growth" and c["key"] == "AIGRO")
    assert "forward_cheap" in g["subtype"] and "acceleration" in g["subtype"]
    assert g["metrics"]["fwd_pe2"] == pytest.approx(16.0)
    assert g["metrics"]["trailing_pe"] == pytest.approx(40.0)
    assert g["metrics"]["q_yoy0"] == pytest.approx(0.5) and g["metrics"]["accel"] == pytest.approx(0.3)
    assert g["metrics"]["rpo_growth"] == pytest.approx(1.0)
    assert ("value", "AIGRO") not in by          # the cigar-butt screen would never have found it


def test_packs_written(nightly_result):
    day = fm.ASOF.isoformat()
    idx = json.loads((QUEUE / day / "index.json").read_text())
    assert idx["items"], "no packs"
    slugs = {i["slug"] for i in idx["items"]}
    assert "value-CHEAP" in slugs
    pack = (QUEUE / day / "value-CHEAP" / "pack.md").read_text()
    assert "Annual financials" in pack and "chain.csv" in pack and "Revenue grew on pricing" in pack
    assert "smart_money/activist_13d" in pack            # confluence shown in the pack
    assert "Short interest (FINRA" in pack
    chain = pd.read_csv(QUEUE / day / "value-CHEAP" / "chain.csv")
    assert {"expiry", "cp", "strike", "bid", "ask"} <= set(chain.columns)
    # modules are capped for diversity
    mods = pd.Series([i["module"] for i in idx["items"]]).value_counts()
    assert mods.max() <= load_config().get_path("shortlist.per_module_cap")


def test_valuation_cli_on_pack(nightly_result, tmp_path):
    from bargain_hunter.valuation.cli import main as vmain
    day = fm.ASOF.isoformat()
    d = QUEUE / day / "value-CHEAP"
    (d / "dist.json").write_text(json.dumps({"spot": 20, "horizon_months": 18, "market_vol": 0.4, "scenarios": [
        {"name": "bear", "prob": 0.25, "value": 13}, {"name": "base", "prob": 0.5, "value": 30},
        {"name": "bull", "prob": 0.25, "value": 40}]}))
    out = tmp_path / "val.json"
    assert vmain(["--dist", str(d / "dist.json"), "--chain", str(d / "chain.csv"), "--asof", day,
                  "--out", str(out)]) == 0
    v = json.loads(out.read_text())
    assert v["top"] and v["top"][0]["expected_return"] > 0


def test_requests_file_feeds_idea_flow(nightly_result):
    from bargain_hunter.screens import idea_flow
    (ROOT / "research" / "requests.yaml").write_text(
        "- {ticker: NETNET, date: 2026-12-02, source: Triple S, title: Net-net, link: 'https://x'}\n")
    ctx = runmod.build_context(load_config(), fm.ASOF, update=False)
    cands = idea_flow.run(ctx)
    assert any(c.tickers == ["NETNET"] and c.metrics["mentions"][0]["source"] == "Triple S" for c in cands)
    (ROOT / "research" / "requests.yaml").unlink()


def _verdict(day, slug, verdict, conv, er, asym, memo=True):
    v = {"id": f"value:{slug}", "slug": slug, "date": day, "tickers": [slug.split("-")[-1]], "name": "X Corp",
         "module": "value", "subtype": "cheap_cash_generator", "verdict": verdict, "conviction": conv,
         "one_liner": "Cheap cash generator with a buyback", "spot": 20.0,
         "fair_value": {"expected_value": 28.0, "upside_pct": 0.4, "asymmetry": asym, "prob_below_spot": 0.25},
         "best_structure": {"structure": "leaps", "note": "buy 2028-01 20C", "expected_return": er,
                            "annualized_return": 0.5, "prob_loss": 0.4, "capital_at_risk": 4.0,
                            "max_loss_return": -1.0, "undefined_risk": False},
         "catalysts": ["buyback"], "key_risks": ["refinancing"], "kill_criteria": ["FCF < $50M"]}
    if memo:
        mp = f"research/memos/{day}/{slug}.md"
        (ROOT / mp).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / mp).write_text(f"# {slug}\nmemo body")
        v["memo"] = mp
    dump_json(v, VERDICTS / day / f"{slug}.json")
    return v


def test_alerts_instant_digest_and_idempotency():
    cfg = load_config()
    day = "2026-12-01"
    _verdict(day, "value-AAA", "BARGAIN", 4, 0.8, 4.0)
    _verdict(day, "value-BBB", "WATCH", 3, 0.3, 2.0)
    _verdict(day, "value-CCC", "PASS", 2, -0.1, 0.5, memo=False)
    tg = Telegram(None, None, dry_run=True)
    s1 = alerts.send(cfg, tg)
    assert s1["instant"] == 1 and s1["digest"] == 0          # no _done yet
    dump_json({"date": day, "notes": "3 items"}, VERDICTS / day / "_done.json")
    s2 = alerts.send(cfg, tg)
    assert s2 == {"instant": 0, "digest": 1, "watchdog": 0}
    s3 = alerts.send(cfg, tg)
    assert s3 == {"instant": 0, "digest": 0, "watchdog": 0}  # nothing re-sent
    texts = [m["data"]["text"] for m in tg.sent if m["method"] == "sendMessage"]
    assert "BARGAIN" in texts[0] and "AAA" in texts[0]
    assert "Passed" in texts[1] and "CCC" in texts[1]
    led = pd.read_csv(LEDGER / "alerts.csv")
    assert set(led["ticker"]) == {"AAA", "BBB"}


def test_watchdog_when_research_missing(nightly_result):
    cfg = load_config()
    tg = Telegram(None, None, dry_run=True)
    now = dt.datetime.combine(fm.ASOF + dt.timedelta(days=1), dt.time(8, 0), tzinfo=dt.timezone.utc)
    s = alerts.send(cfg, tg, watchdog=True, now=now)
    assert s["watchdog"] == 1
    assert "didn't finish" in tg.sent[0]["data"]["text"]


def test_tracker_scorecard():
    cfg = load_config()
    idx = pd.bdate_range("2026-12-01", periods=80)
    closes = pd.DataFrame({"AAA": [20 * (1.004 ** i) for i in range(80)],
                           "BBB": [10.0] * 80, "SPY": [600 * (1.001 ** i) for i in range(80)]}, index=idx)
    perf = tracker.performance(cfg, closes=closes)
    assert set(perf["ticker"]) == {"AAA", "BBB"}
    a = perf[perf["ticker"] == "AAA"].iloc[0]
    assert a["excess_21d"] > 0 and a["excess_63d"] > 0
    assert "Weekly scorecard" in tracker.scorecard(perf)


def test_telegram_split():
    parts = split("line\n" * 2000, 4000)
    assert all(len(p) <= 4000 for p in parts) and len(parts) > 1


def test_sharp_drops_tolerates_all_na_columns():
    import datetime as dt
    from types import SimpleNamespace

    import numpy as np
    import pandas as pd

    from bargain_hunter.screens.forced_selling import sharp_drops
    idx = pd.bdate_range("2026-11-16", "2026-12-03")
    closes = pd.DataFrame({"AAA": np.linspace(10, 10, len(idx)), "DEAD": np.nan}, index=idx)
    closes.iloc[-1, 0] = 8.0
    ctx = SimpleNamespace(store=SimpleNamespace(closes=lambda t, start=None: closes), asof=dt.date(2026, 12, 3),
                          shared={})
    u = pd.DataFrame({"ticker": ["AAA", "DEAD"], "name": ["A", "D"], "cik": [1, 2], "fcf_yield": [0.1, np.nan],
                      "market_cap": [1e9, 1e9]})
    import bargain_hunter.screens.earnings_move as em
    orig = em._earnings_dates
    em._earnings_dates = lambda ctx, cik: []
    try:
        out = sharp_drops(ctx, {"sharp_drop_pct": 0.15, "sharp_drop_days": 3}, u)
    finally:
        em._earnings_dates = orig
    assert [c.tickers[0] for c in out] == ["AAA"]
