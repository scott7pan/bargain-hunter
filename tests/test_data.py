import datetime as dt

import pandas as pd
import pytest

from bargain_hunter.data import markets, options as opt
from bargain_hunter.data.sec import SEC, _tickers_from_display, extract_section, html_to_text, quarter_end_frames
from bargain_hunter.deals.terms import _cash_prices, _mode

from fakemarket import ASOF, FakeHttp


def test_quarter_end_frames():
    assert quarter_end_frames(dt.date(2026, 12, 3)) == ["CY2026Q3I", "CY2026Q2I", "CY2026Q1I"]
    assert quarter_end_frames(dt.date(2027, 1, 15)) == ["CY2026Q4I", "CY2026Q3I", "CY2026Q2I"]


def test_display_parsing_and_text():
    assert _tickers_from_display("Target Corp Plc  (TARGT)  (CIK 0000001004)") == ["TARGT"]
    assert _tickers_from_display("Highlands REIT, Inc.  (CIK 0001661458)") == []
    txt = html_to_text("<p>A&amp;B</p><script>x</script><div>Item 7. Management's Discussion</div><p>body</p>")
    assert "A&B" in txt and "x" not in txt
    assert extract_section("toc Item 7. Management's Discussion ... real Item 7. Management's Discussion body",
                           [r"Item\s*7\.\s*Management.s Discussion"]).endswith("body")


def test_offer_price_regex():
    assert _mode(_cash_prices("right to receive $52.00 in cash per share ... $52.00 per share in cash")) == 52.0
    assert _mode(_cash_prices("Common Stock, par value $0.10 per share, in cash")) is None
    assert _mode(_cash_prices("no price here")) is None


def test_fundamentals_from_frames():
    sec = SEC(FakeHttp())
    f = sec.fundamentals(ASOF).set_index("cik")
    assert f.at[1001, "revenue"] == 800e6
    assert f.at[1001, "revenue_prev"] == 780e6
    assert f.at[1001, "debt"] == 200e6
    assert f.at[1001, "shares"] == 50e6
    assert f.at[1005, "nav_per_share"] == 13.0


def test_search_hits():
    sec = SEC(FakeHttp())
    hits = sec.search('"Agreement and Plan of Merger"', ["8-K"], ASOF - dt.timedelta(days=3), ASOF)
    assert hits[0].tickers == ["TARGT"] and hits[0].cik == "1004"
    assert hits[0].url.endswith("/1004/000000000026123456/merger.htm")


def test_cboe_chain_and_summary():
    ch = opt.cboe_chain(FakeHttp(), "CHEAP", ASOF)
    assert ch is not None and ch.spot == 20.0
    assert set(ch.df["cp"]) == {"C", "P"}
    s = opt.summarize(ch, 0.04)
    assert s["iv30"] == pytest.approx(0.4, abs=0.04)
    assert s["skew25_30d"] > 0                       # synthetic put skew
    iv_df = opt.add_iv(ch, 0.04)
    e = sorted(iv_df["expiry"].unique())[2]
    T = (e - ASOF).days / 365
    p = opt.prob_above(iv_df, e, 20.0, 20.0, T, 0.04)
    assert 0.35 < p < 0.6


def test_cot_and_roll_yield():
    df = markets.cot(FakeHttp(), ["067651"], ASOF - dt.timedelta(weeks=200))
    assert len(df) == 160 and "comm_net_pct_oi" in df
    ts = pd.DataFrame([{"approx_expiry": dt.date(2027, 1, 15), "price": 70.0},
                       {"approx_expiry": dt.date(2027, 2, 15), "price": 68.0}])
    assert markets.roll_yield(ts) > 0.3              # steep backwardation
    cts = markets.contract_tickers("GC", "CMX", ASOF, 3)
    assert cts[0][0] == "GCG27.CMX"


def test_cef_parsing():
    df = markets.cef_discounts(FakeHttp())
    assert df.loc[0, "discount_calc"] == pytest.approx(-0.2)


def test_fiscal_q4_derived_and_ttm():
    import pandas as pd
    from bargain_hunter.data.sec import SEC

    class S(SEC):
        def __init__(self):
            pass

        def frame(self, tag, period, unit="USD", taxonomy="us-gaap", ttl=0):
            if tag == "Revenues" and period == "CY2025":     # fiscal year Aug-30-2024 .. Aug-28-2025
                return pd.DataFrame([{"cik": 1, "start": "2024-08-30", "end": "2025-08-28", "val": 100.0}])
            return pd.DataFrame()

    q = pd.DataFrame([
        {"cik": 1, "concept": "revenue", "period": "CY2024Q4", "start": "2024-08-30", "end": "2024-11-28", "val": 20.0},
        {"cik": 1, "concept": "revenue", "period": "CY2025Q1", "start": "2024-11-29", "end": "2025-02-27", "val": 23.0},
        {"cik": 1, "concept": "revenue", "period": "CY2025Q2", "start": "2025-02-28", "end": "2025-05-29", "val": 25.0},
    ])
    out = S()._with_q4(q, [2025])
    q4 = out[out["end"] == "2025-08-28"].iloc[0]
    assert q4["val"] == 32.0 and q4["period"] == "CY2025Q3"
    ttm = SEC.ttm(out)
    assert ttm.iloc[0]["ttm_revenue"] == 100.0 and ttm.iloc[0]["ttm_revenue_end"] == "2025-08-28"


def test_repair_outliers_replaces_corrupt_bars(tmp_path):
    import datetime as dt
    from bargain_hunter.data.prices import repair_outliers
    from bargain_hunter.data.store import Store
    st = Store(tmp_path / "p.db")
    st.upsert_prices([("TPC", "2026-12-03", 97, 99, 96, 98.0, 1e6), ("TPC", "2026-12-04", 15, 16, 15, 15.52, 1e6),
                      ("XYZ", "2026-12-03", 10, 10, 10, 10.0, 1e6), ("XYZ", "2026-12-04", 3, 3, 3, 3.0, 1e6)])
    yahoo = [("TPC", "2026-12-04", 97, 99, 97, 98.22, 1e6), ("XYZ", "2026-12-04", 3, 3, 3, 3.05, 1e6)]
    fixed = repair_outliers(st, dt.date(2026, 12, 4), fetch=lambda t, period: [r for r in yahoo if r[0] in t])
    assert fixed == ["TPC"]          # XYZ really fell 70%: Yahoo agrees, so it stays
    assert float(st.closes(["TPC"]).iloc[-1]["TPC"]) == 98.22


def test_repair_outliers_fixes_an_earlier_bad_bar(tmp_path):
    import datetime as dt
    from bargain_hunter.data.prices import repair_outliers
    from bargain_hunter.data.store import Store
    st = Store(tmp_path / "p.db")
    st.upsert_prices([("TPC", "2026-12-03", 97, 99, 96, 98.0, 1e6), ("TPC", "2026-12-04", 15, 16, 15, 15.52, 1e6),
                      ("TPC", "2026-12-07", 97, 99, 96, 99.0, 1e6)])
    yahoo = [("TPC", "2026-12-04", 97, 99, 97, 98.22, 1e6), ("TPC", "2026-12-07", 97, 99, 96, 99.0, 1e6)]
    assert repair_outliers(st, dt.date(2026, 12, 7), fetch=lambda t, period: yahoo) == ["TPC"]
    assert list(st.closes(["TPC"])["TPC"]) == [98.0, 98.22, 99.0]
