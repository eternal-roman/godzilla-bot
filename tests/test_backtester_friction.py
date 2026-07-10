"""Backtest slippage / half-spread friction helpers."""

import pytest

from config import RiskConfig, TradingConfig
from services.backtester import Backtester
from services.risk_manager import RiskManager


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


@pytest.mark.asyncio
async def test_equity_curve_has_one_point_per_simulated_bar():
    """Regression: risk rejection must not skip the per-bar equity append (no stray ``continue``)."""
    n = 220
    base_ts = 1_700_000_000_000
    step_ms = 60 * 60 * 1000
    ohlcv = []
    for k in range(n):
        c = 50_000.0 + k * 0.01
        ohlcv.append([base_ts + k * step_ms, c, c + 10, c - 10, c, 1000.0])

    b = Backtester(initial_capital=10_000.0)
    result = await b.run(ohlcv, pair='BTC/USD')
    expected = 1 + (n - Backtester.MIN_LOOKBACK)
    assert len(result.equity_curve) == expected


@pytest.mark.asyncio
async def test_equity_curve_length_when_risk_rejects_all_entries():
    n = 220
    base_ts = 1_700_000_000_000
    step_ms = 60 * 60 * 1000
    ohlcv = []
    for k in range(n):
        c = 50_000.0 + k * 0.01
        ohlcv.append([base_ts + k * step_ms, c, c + 10, c - 10, c, 1000.0])

    rc = RiskConfig(max_open_positions=0)
    rm = RiskManager(rc, TradingConfig(confidence_threshold=0.5))
    b = Backtester(
        risk_config=rc,
        initial_capital=10_000.0,
        risk_manager=rm,
        trading_config=TradingConfig(confidence_threshold=0.5),
    )
    result = await b.run(ohlcv, pair='BTC/USD')
    expected = 1 + (n - Backtester.MIN_LOOKBACK)
    assert len(result.equity_curve) == expected
