import pytest

from bargain_hunter.valuation.rdcf import dcf_value, implied_growth


def test_implied_growth_roundtrip_and_monotonic():
    g = implied_growth(price=100, shares=1e9, fcf=2e9, net_cash=0)
    assert dcf_value(2e9, g, 10, 0.09, 0.03) == pytest.approx(100e9, rel=1e-6)
    assert implied_growth(150, 1e9, 2e9) > g > implied_growth(60, 1e9, 2e9)
    assert implied_growth(100, 1e9, -1e9) is None
