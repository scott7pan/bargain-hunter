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
    assert not any(m == "funds" for m, _ in by)          # fund discounts out of scope since 4 Dec 2026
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


def _verdict(day, slug, verdict, conv, er, asym, memo=True, trigger="buy below $18 or on the Q4 print"):
    v = {"id": f"value:{slug}", "slug": slug, "date": day, "tickers": [slug.split("-")[-1]], "name": "X Corp",
         "module": "value", "subtype": "cheap_cash_generator", "verdict": verdict, "conviction": conv,
         "one_liner": "Cheap cash generator with a buyback", "spot": 20.0,
         "fair_value": {"expected_value": 28.0, "upside_pct": 0.4, "asymmetry": asym, "prob_below_spot": 0.25},
         "best_structure": {"structure": "leaps", "note": "buy 2028-01 20C", "expected_return": er,
                            "annualized_return": 0.5, "prob_loss": 0.4, "capital_at_risk": 4.0,
                            "max_loss_return": -1.0, "undefined_risk": False},
         "catalysts": ["buyback"], "key_risks": ["refinancing"], "kill_criteria": ["FCF < $50M"],
         "watch_trigger": trigger if verdict == "WATCH" else None, "screen_artifact": False}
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
    _verdict(day, "value-DDD", "WATCH", 3, 0.2, 2.0, memo=False, trigger="")   # no trigger -> PASS
    tg = Telegram(None, None, dry_run=True)
    s1 = alerts.send(cfg, tg)
    assert s1["instant"] == 1 and s1["digest"] == 0          # no _done yet
    dump_json({"date": day, "notes": "3 items"}, VERDICTS / day / "_done.json")
    s2 = alerts.send(cfg, tg)
    assert s2 == {"instant": 0, "digest": 1, "watchdog": 0}
    s3 = alerts.send(cfg, tg)
    assert s3 == {"instant": 0, "digest": 0, "watchdog": 0}  # nothing re-sent
    texts = [m["data"]["text"] for m in tg.sent if m["method"] == "sendMessage"]
    assert "BARGAIN" in texts[0] and "needs your review" in texts[0] and "AAA" in texts[0]
    assert "Passed" in texts[1] and "CCC" in texts[1]
    assert "DDD (WATCH without a trigger)" in texts[1] and "Trigger: buy below" in texts[1]
    led = pd.read_csv(LEDGER / "alerts.csv")
    assert set(led["ticker"]) == {"AAA", "BBB"}


def test_watchdog_when_research_missing(nightly_result):
    cfg = load_config()
    tg = Telegram(None, None, dry_run=True)
    now = dt.datetime.combine(fm.ASOF + dt.timedelta(days=1), dt.time(8, 0), tzinfo=dt.timezone.utc)
    s = alerts.send(cfg, tg, watchdog=True, now=now)
    assert s["watchdog"] == 1
    assert "didn't finish" in tg.sent[0]["data"]["text"]


def test_tracker_scorecard(tmp_path, monkeypatch):
    from bargain_hunter.pipeline import tracker as tr
    cfg = load_config()
    q, v = tmp_path / "queue", tmp_path / "verdicts"
    for day in ("2026-12-01", "2026-12-10"):
        (q / day).mkdir(parents=True)
        cands = [{"id": f"value:{t}", "module": "value", "tickers": [t], "score": s, "cik": 1}
                 for t, s in (("AAA", 0.9), ("BBB", 0.4))] + [{"id": "vol:CCC", "module": "vol", "tickers": ["CCC"], "score": 1}]
        (q / day / "candidates.json").write_text(json.dumps({"candidates": cands}))
        (q / day / "index.json").write_text(json.dumps({"items": [{"id": "value:AAA"}]}))
    (v / "2026-12-01").mkdir(parents=True)
    for t, verdict in (("AAA", "WATCH"), ("BBB", "PASS")):
        (v / "2026-12-01" / f"value-{t}.json").write_text(json.dumps(
            {"id": f"value:{t}", "module": "value", "tickers": [t], "verdict": verdict, "conviction": 3,
             "watch_trigger": "below $18",
             "screen_artifact": t == "BBB", "spot": 20.0, "fair_value": {"horizon_months": 12, "scenarios": [
                 {"name": "a", "prob": 0.5, "value": 15}, {"name": "b", "prob": 0.5, "value": 30}]}}))
    obs = tr.observations(q, v)
    assert len(obs[obs["level"] == "candidate"]) == 3              # 2nd scan within 60 days not re-counted
    assert obs[obs["level"] == "verdict"]["cik"].notna().all()       # inherited from the candidate
    idx = pd.bdate_range("2026-11-30", periods=90)
    mk = lambda g: pd.DataFrame({"Open": [10 * g ** i for i in range(90)], "Close": [10 * g ** i for i in range(90)]}, index=idx)
    prices = {"AAA": mk(1.004), "BBB": mk(0.999), "CCC": mk(1.0), "XLI": mk(1.001), "SPY": mk(1.001)}
    monkeypatch.setattr(tr, "_sic_map", lambda ciks, http=None: {1: 3500})   # machinery -> XLI
    perf = tr.performance(cfg, prices=prices, obs=obs)
    assert "CCC" not in set(perf["ticker"])                           # vol ideas are not scored by price
    a = perf[(perf["ticker"] == "AAA") & (perf["level"] == "verdict")].iloc[0]
    assert a["sector_etf"] == "XLI" and a["xs_63d"] > 0
    card = tr.scorecard(perf, obs)
    assert "Research discrimination" in card and "pooled spread" in card and "artifacts" in card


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


def test_shortlist_reserves_hard_fv_and_shares_low_edge_slot(monkeypatch):
    import datetime as dt

    from bargain_hunter.config import load_config
    from bargain_hunter.pipeline import run as r
    from bargain_hunter.screens.base import Candidate
    monkeypatch.setattr(r, "load_json", lambda p, d=None: {})
    C = lambda m, k, s, **kw: Candidate(module=m, key=k, tickers=[k], name=k, headline=k, score=s, **kw)
    cands = ([C("growth", f"G{i}", 1.0, metrics={"dollar_vol_20d": 1e9 - i}) for i in range(10)]
             + [C("vol", f"V{i}", 0.9) for i in range(3)] + [C("futures", "CL", 0.95)]
             + [C("smart_money", "META", 0.7, subtype="fund_new_position")]
             + [C("events", "T1", 0.5, hard_fv=True, subtype="dutch_tender", metrics={"spread": 0.2}),
                C("events", "T2", 0.5, hard_fv=True, subtype="merger_agreement", metrics={"spread": -0.01})])
    pk = r.shortlist(cands, load_config(), dt.date(2026, 12, 4))
    ids = [c.key for c in pk]
    assert ids[0] == "T1"                                     # reserved hard-FV slot goes first
    low_edge = [c for c in pk if c.module in ("vol", "futures") or c.subtype == "fund_new_position"]
    assert len(low_edge) == 1                                 # one shared slot
    growth = [c.key for c in pk if c.module == "growth"]
    assert len(growth) == 4 and growth[0] == "G9"             # cap 4; saturated ties go to the most neglected


def _fake_events_ctx(hits, texts, closes):
    import types
    sec = types.SimpleNamespace(
        search=lambda q, forms, s, e, max_pages=2: [h for h in hits if h.form.split("/")[0] in forms or h.form in forms]
        if ("Plan of Merger" in q or "odd lot" in q) else [],
        filing_documents=lambda cik, adsh: [], filing_text=lambda url, n: texts[url])
    return types.SimpleNamespace(cfg=types.SimpleNamespace(module=lambda m: {}), asof=dt.date(2026, 12, 3), sec=sec,
                                 r=0.04, ticker_for=lambda cik: None, close=lambda t: closes.get(t))


def test_events_deal_terms_roles_and_completions():
    """An acquirer's 8-K is re-pointed to the listed target; a completion notice newer than the
    announcement means no spread; par values are never read as prices."""
    from bargain_hunter.data.sec import Hit
    from bargain_hunter.screens import events

    ann = ("Item 1.01 Entry into a Material Definitive Agreement. On November 30, 2026, Buyer Corp. (\"Buyer\" or the "
           "\"Company\") entered into an Agreement and Plan of Merger with Target Inc. (\"Target\"). Merger Sub, a wholly "
           "owned subsidiary of the Company, will merge with and into Target, with Target surviving. Each share of Target "
           "common stock, par value $0.10 per share, will be converted into the right to receive $16.25 in cash. "
           "Buyer (NYSE: BUYR) to acquire Target (Nasdaq: TGT). The transaction is expected to close in the second "
           "quarter of 2027.")
    done = ("Item 2.01 Completion of Acquisition or Disposition of Assets. On December 1, 2026, Other Co. completed the "
            "previously announced merger. Each share of common stock was converted into the right to receive $9.00 in cash.")
    old = ("Item 1.01 Entry into a Material Definitive Agreement. Other Co. (the \"Company\") entered into an Agreement and "
           "Plan of Merger. Merger Sub will merge with and into the Company. Each share of Company common stock will be "
           "converted into the right to receive $9.00 in cash.")
    hits = [Hit("a1", "1", "Buyer Corp", ["BUYR"], "8-K", "2026-12-01", "8-K", "u1"),
            Hit("a2", "2", "Other Co", ["OTH"], "8-K", "2026-12-01", "8-K", "u2"),
            Hit("a3", "2", "Other Co", ["OTH"], "8-K", "2026-10-01", "8-K", "u3")]
    ctx = _fake_events_ctx(hits, {"u1": ann, "u2": done, "u3": old}, {"BUYR": 120.0, "TGT": 15.27, "OTH": 8.99})
    out = {c.tickers[0]: c for c in events.run(ctx)}
    assert "BUYR" not in out and "OTH" not in out
    c = out["TGT"]
    assert c.hard_fv and c.metrics["offer_price"] == 16.25
    assert c.metrics["spread"] == pytest.approx(16.25 / 15.27 - 1)
    assert c.metrics["terms"]["expected_close"] == "2027-06-30"


def test_deal_terms_parsers():
    from bargain_hunter.deals import terms as T
    dutch = ("The Company is offering to purchase shares having an aggregate purchase price of up to $40 million at a price "
             "not greater than $2.35 nor less than $2.05 per share. Holders of fewer than 100 shares (odd lots) will have "
             "priority. The Offer will expire at one minute after 11:59 p.m., New York City time, on December 29, 2026, "
             "unless extended. We will announce the final results of the Offer promptly.")
    tm = T.parse("dutch_tender", [dutch])
    assert (tm.price_low, tm.price_high, tm.odd_lot, tm.expires, tm.status) == (2.05, 2.35, True, "2026-12-29", "announced")
    assert tm.tender_size_usd == 40e6
    e = T.economics(tm, 1.84, dt.date(2026, 12, 3))
    assert e["spread"] == pytest.approx(2.05 / 1.84 - 1) and e["days"] == 26 + 5
    liq = T.parse("liquidation", ["Section 6. If the stockholders approve a plan of complete liquidation or dissolution of "
                                  "the Company, a Change in Control occurs."])
    assert liq.status != "announced"
    liq = T.parse("liquidation", ["At the Special Meeting, the Company's stockholders approved the dissolution of the "
                                  "Company in accordance with the Plan of Complete Liquidation and Dissolution (the "
                                  "\"Dissolution Proposal\"). The Company estimates aggregate liquidating distributions of "
                                  "between $12.50 and $14.00 per share."])
    assert (liq.status, liq.dist_low, liq.dist_high) == ("announced", 12.5, 14.0)
    spac = T.parse("merger_agreement", ["Item 1.01. Quasar Acquisition Corp entered into an Agreement and Plan of Merger."],
                   "Quasar Acquisition Corp")
    assert spac.status == "spac"


def test_deal_book_resolution():
    from bargain_hunter.deals import book as B
    from bargain_hunter.deals.terms import Terms
    bk: dict = {}
    tm = Terms(kind="merger", role="target", cash=10.0, expected_close="2027-03-31")
    B.upsert(bk, sub="merger_agreement", ticker="TGT", cik=1, name="Target", tm=tm,
             filing={"adsh": "x1", "file_date": "2026-12-01"}, asof=dt.date(2026, 12, 1), unaffected=7.0, r=0.04)
    px = {"TGT": 9.5}
    B.reprice(bk, dt.date(2026, 12, 2), px.get, lambda t, a: ("2026-12-02", 9.4), 0.04)
    d = bk["merger-TGT"]
    assert d["entry"] == 9.4 and d["econ"]["implied_p_complete"] == pytest.approx((9.5 - 7) / 3)
    B.signal(bk, "merger_agreement", "TGT", "completed", "2027-02-01")
    B.reprice(bk, dt.date(2027, 2, 1), px.get, lambda t, a: None, 0.04)
    res = bk["merger-TGT"]["resolved"]
    assert res["outcome"] == "completed" and res["ret"] == pytest.approx(10 / 9.4 - 1) and res["days"] == 61
    r = B.realised(bk)
    assert r["n"] == 1 and r["breaks"] == 0 and r["ann_time_weighted"] == pytest.approx((10 / 9.4 - 1) / 61 * 365)


def test_scorecard_deal_lines():
    from bargain_hunter.pipeline import tracker as tr
    bk = {"merger-A": {"kind": "merger", "status": "resolved",
                       "resolved": {"ret": 0.03, "days": 90, "tbill": 0.01, "outcome": "completed"}},
          "merger-B": {"kind": "merger", "status": "resolved",
                       "resolved": {"ret": -0.2, "days": 30, "tbill": 0.003, "outcome": "broken"}},
          "tender-C": {"kind": "tender", "status": "open"}}
    line = tr.deal_lines(bk)[0]
    assert "2 resolved, 1 broke, 1 lost money" in line and "1 open" in line


def test_study_cuts_reused_tickers():
    from bargain_hunter.deals.study import _cut_at_gap
    idx = pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-06", "2025-03-01", "2025-03-02"])
    df = pd.DataFrame({"close": [1, 2, 3, 50, 51]}, index=idx)
    assert list(_cut_at_gap(df, pd.Timestamp("2025-01-01"))["close"]) == [1, 2, 3]


def test_events_orients_stock_deals_by_price():
    """A bank deal whose 8-K the parser read from the wrong side: ratio x prices fix it."""
    from bargain_hunter.data.sec import Hit
    from bargain_hunter.screens import events
    txt = ("Item 1.01 Entry into a Material Definitive Agreement. On September 29, 2026, Peoples Bancorp Inc. (the "
           "\"Company\") entered into an Agreement and Plan of Merger with Capital Bancorp (Nasdaq: CBNK). Merger Sub will "
           "merge with and into the Company. Each share of Company common stock will be converted into the right to "
           "receive 1.11 shares of Peoples common stock. The merger is expected to close in the second quarter of 2027.")
    hits = [Hit("b1", "5", "Peoples Bancorp", ["PEBO"], "8-K", "2026-09-30", "8-K", "u")]
    ctx = _fake_events_ctx(hits, {"u": txt}, {"PEBO": 35.89, "CBNK": 39.2})
    out = {c.tickers[0]: c for c in events.run(ctx)}
    assert "PEBO" not in out and out["CBNK"].metrics["offer_price"] == pytest.approx(1.11 * 35.89)


def test_litigation_parser_and_candidate():
    from bargain_hunter.deals.terms import parse_litigation
    txt = ("Item 8.01 Other Events. On September 24, 2026, the jury returned a verdict in favor of Nektar Therapeutics "
           "(\"Nektar\" or the \"Company\") finding that Lilly breached the License Agreement, and awarded the Company "
           "$90 million in damages. Lilly may file post-trial motions or appeal.")
    lit = parse_litigation([txt], "NEKTAR THERAPEUTICS")
    assert lit.fresh and lit.direction == "favorable" and lit.amount_usd == 90e6 and lit.appeal
    recap = ("Item 2.02 Results. Nektar reports third quarter 2026 financial results. Adjusted EBITDA ... a jury verdict "
             "in favor of the Company of $90 million earlier this year.")
    assert not parse_litigation([recap], "NEKTAR THERAPEUTICS").fresh


def test_deal_enforcement_suit_parsed():
    from bargain_hunter.deals.terms import parse_litigation
    txt = ("Item 8.01 Other Events. On November 12, 2026, International Money Express, Inc. (the \"Company\") filed a "
           "complaint in the Court of Chancery of the State of Delaware seeking specific performance of the Merger "
           "Agreement, under which each share would be converted into the right to receive $16.00 in cash. The Company "
           "rejects Western Union's purported termination.")
    lit = parse_litigation([txt], "International Money Express, Inc.")
    assert lit.fresh and lit.event == "deal enforcement suit" and lit.deal_price == 16.0


def test_enforcement_suit_takes_price_from_original_deal():
    from bargain_hunter.data.sec import Hit
    from bargain_hunter.screens import events
    suit = ("Item 8.01 Other Events. Western Union delivered a notice purportedly terminating the Merger Agreement. The "
            "Company responded to Western Union's purported termination of the Merger Agreement and reserves its rights "
            "to seek specific performance and damages.")
    original = ("Item 1.01 Entry into a Material Definitive Agreement. International Money Express, Inc. (the \"Company\") "
                "entered into an Agreement and Plan of Merger with Western Union. Merger Sub will merge with and into the "
                "Company. Each share of Company common stock will be converted into the right to receive $16.00 in cash.")
    import types
    hits = {"lit": [Hit("s1", "9", "International Money Express", ["IMXI"], "8-K", "2026-11-12", "8-K", "us")],
            "orig": [Hit("o1", "9", "International Money Express", ["IMXI"], "8-K", "2025-08-11", "8-K", "uo")]}
    sec = types.SimpleNamespace(
        search=lambda q, forms, s, e, max_pages=2, cik_filter=None: hits["orig"] if cik_filter else
        (hits["lit"] if "purported termination" in q else []),
        filing_documents=lambda cik, adsh: [], filing_text=lambda url, n: {"us": suit, "uo": original}[url])
    ctx = types.SimpleNamespace(cfg=types.SimpleNamespace(module=lambda m: {}), asof=dt.date(2026, 12, 3), sec=sec,
                                r=0.04, ticker_for=lambda cik: None, close=lambda t: {"IMXI": 5.49}.get(t))
    out = {c.tickers[0]: c for c in events.run(ctx)}
    c = out["IMXI"]
    assert c.subtype == "litigation" and c.metrics["deal_price"] == 16.0 and "upside if enforced" in c.headline


def test_deal_history_outcomes_and_proxy_prices():
    import types
    from bargain_hunter.deals import history as H
    from bargain_hunter.deals.terms import proxy_prices
    txt = ("On March 4, 2024, the last full trading day prior to the public announcement of the merger, the closing price "
           "of our common stock on Nasdaq was $11.20 per share. On April 30, 2024, the latest practicable trading date "
           "before the filing of this proxy statement, the closing price was $14.75 per share.")
    assert proxy_prices(txt) == {"unaffected_date": "2024-03-04", "unaffected": 11.2,
                                 "latest_date": "2024-04-30", "latest": 14.75}
    rows = pd.DataFrame({"form": ["8-K", "10-Q", "8-K", "25-NSE"], "filingDate": ["2024-03-05", "2024-05-01", "2024-07-01", "2024-07-02"],
                         "items": ["1.01", "", "2.01,3.01,5.01", ""], "url": ["a", "b", "c", "d"]})
    sec = types.SimpleNamespace(all_filings=lambda cik, since=None: rows, filing_text=lambda url, n: "")
    o = H.outcome(sec, "1", "2024-03-05", dt.date(2026, 12, 1))
    assert o["label"] == "closed" and o["date"] == "2024-07-01" and o["days"] == 118
    rows2 = pd.DataFrame({"form": ["8-K", "10-K", "10-Q"], "filingDate": ["2024-06-01", "2025-02-01", "2025-11-01"],
                          "items": ["1.02,8.01", "", ""], "url": ["t", "k", "q"]})
    sec2 = types.SimpleNamespace(all_filings=lambda cik, since=None: rows2,
                                 filing_text=lambda url, n: "On June 1, 2024 the Company terminated the Merger Agreement.")
    assert H.outcome(sec2, "1", "2024-03-05", dt.date(2026, 12, 1))["label"] == "broken"


def test_break_model_finds_a_real_signal():
    import numpy as np
    from bargain_hunter.deals import break_model as B
    rng = np.random.default_rng(0)
    rows = []
    for i in range(900):
        yr, china = 2012 + i % 14, rng.random() < 0.15
        spread = abs(rng.normal(0.03, 0.03)) + (0.04 if china else 0)
        y = rng.random() < 0.97 - 0.25 * china - 1.2 * max(spread - 0.05, 0)
        rows.append({"cik": str(i), "name": "x", "file_date": f"{yr}-03-01", "terms": {"cash": 20.0},
                     "features": {"reg_china": china, "stated_value_usd": 1e9},
                     "prices": {"latest": 20 / (1 + spread), "latest_date": f"{yr}-04-01", "unaffected": 15.0},
                     "outcome": {"label": "closed" if y else "broken", "date": f"{yr}-09-01"}})
    res = B.run(tbill={y: 0.03 for y in range(2012, 2027)}, df=B.frame(rows))
    assert res["log_loss_improvement"] > 0.05 and res["criteria"]["1_log_loss_5pct"]
