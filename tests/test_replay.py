"""Replay harness: point-in-time facts never leak, rules fire on the right day."""
import datetime as dt
from types import SimpleNamespace

import numpy as np
import pandas as pd

from bargain_hunter.config import load_config
from bargain_hunter.replay.case import run_case
from bargain_hunter.replay.insiders import parse_form4
from bargain_hunter.replay.pit import INCOME_Q, Facts


def q(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form, "accn": "x"}


def i(end, val, filed):
    return {"end": end, "val": val, "filed": filed, "form": "10-Q", "accn": "x"}


FACTS = {"entityName": "Turnaround Insurance Corp", "facts": {
    "us-gaap": {
        "IncomeLossFromContinuingOperations": {"units": {"USD": [
            q("2022-01-01", "2022-03-31", 4.6e6, "2023-05-15"),   # recast comparative, filed with Q1 2023
            q("2023-01-01", "2023-03-31", 30.6e6, "2023-05-15"),
        ]}},
        "NetIncomeLoss": {"units": {"USD": [
            q("2022-01-01", "2022-03-31", -33e6, "2022-05-10"),
            q("2022-07-01", "2022-09-30", -70e6, "2022-11-09"),
            q("2023-01-01", "2023-03-31", 260e6, "2023-05-15"),   # includes a disposal gain
            q("2021-01-01", "2021-12-31", -60e6, "2022-03-01", "10-K"),
            q("2022-01-01", "2022-12-31", -470e6, "2023-03-02", "10-K"),
            q("2022-01-01", "2022-09-30", -173e6, "2022-11-09"),
        ]}},
        "Revenues": {"units": {"USD": [
            q("2021-01-01", "2021-12-31", 420e6, "2022-03-01", "10-K"),
            q("2022-01-01", "2022-12-31", 400e6, "2023-03-02", "10-K"),
        ]}},
        "StockholdersEquity": {"units": {"USD": [i("2022-09-30", 80e6, "2022-11-09"),
                                                 i("2023-03-31", 120e6, "2023-05-15")]}},
    },
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        i("2022-11-01", 43e6, "2022-11-09"), i("2023-05-01", 43.3e6, "2023-05-15")]}}},
}}


def prices():
    knots = [("2017-06-01", 20.0), ("2022-05-02", 9.0), ("2022-11-15", 0.45), ("2023-05-12", 4.0),
             ("2023-05-15", 4.09), ("2023-05-16", 5.12), ("2024-02-29", 13.95), ("2024-12-31", 15.0)]
    idx = pd.bdate_range("2017-06-01", "2024-12-31")
    xs = [pd.Timestamp(k).value for k, _ in knots]
    ys = np.log([v for _, v in knots])
    close = np.exp(np.interp(idx.as_unit("ns").asi8, xs, ys))
    df = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
                       "adj_close": close, "volume": 600_000.0}, index=pd.DatetimeIndex(idx, name="date"))
    return df


def case_data():
    buys = pd.DataFrame([
        {"date": "2022-12-13", "filed": "2022-12-15", "code": "P", "shares": 45000, "price": 0.53, "value": 23_850,
         "insider": "Small Buyer", "role": "director", "owned_after": 1e5, "url": "u1"},
        {"date": "2023-04-03", "filed": "2023-04-05", "code": "P", "shares": 69400, "price": 3.17, "value": 220_000,
         "insider": "Underwriting Chief", "role": "Chief Underwriting Officer", "owned_after": 2e5, "url": "u2"},
    ])
    return SimpleNamespace(ticker="TURN", name="Turnaround Insurance Corp", cik=999777, px=prices(),
                           px_source="test", facts=Facts(FACTS), earnings=[dt.date(2023, 5, 15)],
                           insider_buys=buys, event_hits=[
                               {"signal": "proposed:simplification_event", "kind": "proposed", "date": "2023-02-28",
                                "form": "8-K", "query": '"receivership"', "url": "u3"}],
                           filings=pd.DataFrame(), sec=None)


def test_pit_never_uses_unfiled_numbers():
    f = Facts(FACTS)
    before = f.quarters(INCOME_Q, dt.date(2023, 5, 14))
    assert "2023-03-31" not in before                      # Q1 2023 not filed yet
    after = f.quarters(INCOME_Q, dt.date(2023, 5, 15))
    assert after["2023-03-31"]["val"] == 30.6e6             # continuing ops beats net income
    assert after["2023-03-31"]["tag"] == "IncomeLossFromContinuingOperations"
    assert Facts.year_ago(after, "2023-03-31")["val"] == 4.6e6   # the recast comparative
    # Q4 2022 derived from the 10-K less nine months
    assert abs(after["2022-12-31"]["val"] - (-470e6 + 173e6)) < 1
    assert f.shares(dt.date(2023, 5, 1))["val"] == 43e6
    assert f.shares(dt.date(2023, 5, 16))["val"] == 43.3e6
    row = f.fundamentals_row(dt.date(2023, 1, 5))
    assert row["revenue"] == 420e6 and "revenue_prev" not in row   # FY2022 10-K not out until March


def test_replay_fires_on_the_right_days(tmp_path):
    res = run_case("TURN", dt.date(2022, 11, 1), dt.date(2024, 2, 29), out=tmp_path, lookalikes=False,
                   cfg=load_config(), data=case_data())
    s = res["summary"]["signals"]
    assert s["proposed:quarterly_inflection"]["first"] == "2023-05-15"
    assert s["proposed:earnings_reversal"]["first"] == "2023-05-16"
    assert s["proposed:insider_buying"]["first"] == "2023-04-05"     # one buyer >= $100k, filed that day
    assert s["proposed:simplification_event"]["first"] == "2023-02-28"
    uni = s["universe:in_universe"]["first"]
    assert "2023-01-01" < uni < "2023-05-15"                          # crosses $100M on the way up
    assert (tmp_path / "replay.md").exists()
    md = (tmp_path / "replay.md").read_text()
    assert "proposed:quarterly_inflection" in md and "Small Buyer" in md


FORM4 = b"""<?xml version="1.0"?><ownershipDocument>
<issuer><issuerCik>0001401521</issuerCik></issuer>
<reportingOwner><reportingOwnerId><rptOwnerName>Doe Jane</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>1</isDirector><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle>
</reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable><nonDerivativeTransaction>
<transactionDate><value>2022-12-16</value></transactionDate>
<transactionCoding><transactionFormType>4</transactionFormType><transactionCode>P</transactionCode></transactionCoding>
<transactionAmounts><transactionShares><value>20000</value></transactionShares>
<transactionPricePerShare><value>0.52</value></transactionPricePerShare>
<transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
<postTransactionAmounts><sharesOwnedFollowingTransaction><value>120000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
</nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""


def test_parse_form4():
    t = parse_form4(FORM4)
    assert t == [{"date": "2022-12-16", "code": "P", "shares": 20000.0, "price": 0.52, "value": 10400.0,
                  "owned_after": 120000.0, "insider": "Doe Jane", "role": "director, CFO"}]


def test_lookalikes_precision_table(monkeypatch):
    from bargain_hunter.replay import lookalikes as lk

    class FakeSEC:
        def frame(self, tag, period, unit="USD", taxonomy="us-gaap", ttl=0):
            rows = {
                ("IncomeLossFromContinuingOperations", "CY2023Q1"): [(999777, 30.6e6, "TURN CORP"), (1, 10e6, "GOOD CO"),
                                                                     (2, 8e6, "GONE CO")],
                ("IncomeLossFromContinuingOperations", "CY2022Q1"): [(999777, 4.6e6, "TURN CORP"), (1, -1e6, "GOOD CO"),
                                                                     (2, 1e6, "GONE CO")],
                ("NetIncomeLoss", "CY2023Q1"): [(3, 5e6, "MEH CO")], ("NetIncomeLoss", "CY2022Q1"): [(3, 4e6, "MEH CO")],
                ("EntityCommonStockSharesOutstanding", "CY2023Q1I"): [(999777, 43e6, ""), (1, 10e6, ""), (2, 5e6, "")],
            }.get((tag, period), [])
            return pd.DataFrame([{"cik": c, "val": v, "entityName": n, "end": "2023-04-30"} for c, v, n in rows])

        def tickers(self):
            return pd.DataFrame({"cik": [999777, 1], "ticker": ["TURN", "GOOD"]})

        def all_filings(self, cik, since=None):
            return pd.DataFrame({"form": ["8-K", "25-NSE"], "items": ["1.03", ""], "filingDate": ["2023-08-01", "2023-09-01"]})

    def fake_download(tickers, start, end):
        out = {}
        idx = pd.bdate_range("2023-04-01", "2024-06-30")
        for t, a, b in (("TURN", 4.0, 14.0), ("GOOD", 3.0, 3.3), ("SPY", 400, 480)):
            v = np.linspace(a, b, len(idx))
            out[t] = pd.DataFrame({"close": v, "adj_close": v, "volume": 1e6}, index=idx)
        return out

    monkeypatch.setattr(lk, "_download", fake_download)
    cd = SimpleNamespace(sec=FakeSEC(), facts=Facts(FACTS), cik=999777)
    from bargain_hunter.replay.case import _defaults
    out = lk.inflection_lookalikes(cd, dt.date(2023, 5, 15), _defaults(load_config()))
    assert out["quarter"] == "CY2023Q1"
    assert out["turned_or_doubled"] == 3                     # TURN (x6.7), GOOD (turned), GONE (x8)
    assert out["flagged_priced"]["n"] == 2 and out["case_included"]
    assert out["no_current_ticker"] == 1
    assert out["no_ticker_outcomes"][0]["outcome"].startswith("bankruptcy")
    assert "Top flagged" in out["text"]


def test_net_income_excludes_discontinued_operations():
    f = Facts({"facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [q("2022-01-01", "2022-03-31", -33.2e6, "2023-05-19"),
                                            q("2023-01-01", "2023-03-31", 260.9e6, "2023-05-19")]}},
        "IncomeLossFromDiscontinuedOperationsNetOfTax": {"units": {"USD": [
            q("2022-01-01", "2022-03-31", -37.9e6, "2023-05-19"),
            q("2023-01-01", "2023-03-31", 230.3e6, "2023-05-19")]}}}}})
    qs = f.quarters(INCOME_Q, dt.date(2023, 5, 19))
    assert abs(qs["2023-03-31"]["val"] - 30.6e6) < 1 and "less discontinued" in qs["2023-03-31"]["tag"]
    assert abs(Facts.year_ago(qs, "2023-03-31")["val"] - 4.7e6) < 1


def test_form4_amendments_not_double_counted(monkeypatch):
    from bargain_hunter.replay import insiders as ins
    filings = pd.DataFrame({"form": ["4", "4/A"], "filingDate": ["2022-12-19", "2022-12-20"],
                            "accessionNumber": ["a-1", "a-2"], "primaryDocument": ["xslF345X03/f.xml", "f.xml"]})
    sec = SimpleNamespace(filing_url=lambda c, a, d: f"u/{a}/{d}", http=SimpleNamespace(get=lambda u, ttl=0: FORM4))
    out = ins.form4_purchases(sec, 1, filings, dt.date(2022, 12, 1), dt.date(2022, 12, 31))
    assert len(out) == 1 and out.iloc[0]["filed"] == "2022-12-19"


def test_multiclass_shares_fall_back_to_eps_count():
    f = Facts({"facts": {"us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [
        q("2022-10-01", "2022-12-31", 106e6, "2023-02-23", "10-K")]}}}}})
    assert f.shares(dt.date(2023, 1, 3)) == {}
    assert f.shares(dt.date(2023, 3, 1))["val"] == 106e6


def test_price_history_appends_otc_q_series(monkeypatch):
    from bargain_hunter.replay import prices as rp
    idx1 = pd.bdate_range("2022-01-03", "2022-12-09")
    idx2 = pd.bdate_range("2022-12-12", "2023-03-31")
    mk = lambda idx, v: pd.DataFrame({c: v for c in rp.COLS}, index=pd.DatetimeIndex(idx, name="date"))
    monkeypatch.setattr(rp, "yahoo", lambda t, s, e: rp._empty())
    monkeypatch.setattr(rp, "tiingo", lambda h, k, t, s, e: {"FNHC": mk(idx1, 1.0), "FNHCQ": mk(idx2, 0.05)}.get(t, rp._empty()))
    monkeypatch.setenv("TIINGO_API_KEY", "x")
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    df, src = rp.history(None, "FNHC", dt.date(2022, 1, 3), dt.date(2023, 3, 31))
    assert len(df) == len(idx1) + len(idx2) and src == "tiingo (FNHC) then tiingo (FNHCQ)"
