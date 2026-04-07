"""Backtest slippage / half-spread friction helpers."""

from services.backtester import Backtester


def test_friction_buy_and_sell_symmetric():
    b = Backtester(
        backtest_slippage_pct=0.10,
        backtest_half_spread_pct=0.05,
    )
    assert abs(b._friction_buy_price(100.0) - 100.15) < 1e-9
    assert abs(b._friction_sell_price(100.0) - 99.85) < 1e-9


def test_friction_zero_when_disabled():
    b = Backtester()
    assert b._friction_buy_price(42.0) == 42.0
    assert b._friction_sell_price(42.0) == 42.0
