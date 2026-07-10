"""Backtest must fail clearly when OHLCV is shorter than MIN_LOOKBACK."""

import pytest

from services.backtester import Backtester


@pytest.mark.asyncio
async def test_run_raises_when_bars_below_min_lookback():
    ohlcv = [[1_700_000_000_000 + i * 3_600_000, 1, 1, 1, 1, 1] for i in range(50)]
    b = Backtester(initial_capital=600.0)
    with pytest.raises(ValueError, match="Insufficient data"):
        await b.run(ohlcv, pair="BTC/USD")
