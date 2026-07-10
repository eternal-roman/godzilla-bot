"""A-02: FIFO realized must not treat the current sell as a prior disposal."""

import pytest
from unittest.mock import AsyncMock, MagicMock

from services.portfolio_tracker import PortfolioTracker


def _trade(side, amount, price, fee=0.0, ts='2026-01-01T00:00:00', tid=None):
    return {
        'id': tid or f'{side}_{amount}_{price}_{ts}',
        'side': side,
        'amount': amount,
        'price': price,
        'cost': amount * price,
        'fee': {'cost': fee},
        'timestamp': ts,
        'pair': 'TEST/USD',
    }


@pytest.fixture
def tracker():
    trade_repo = MagicMock()
    trade_repo.get_trade_history_for_asset = AsyncMock(return_value=[])
    trade_repo.get_implicit_quote_trades = AsyncMock(return_value=[])
    position_repo = MagicMock()
    position_repo.find_open_positions = AsyncMock(return_value=[])
    return PortfolioTracker(trade_repo, position_repo)


class TestMonitorFifoOrder:
    async def test_exclude_current_sell_prevents_zero_basis(self, tracker):
        """If sell already in history, exclude its id so cost basis remains."""
        sell_id = 'sell_current'
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _trade('buy', 10.0, 100.0, fee=0.0, ts='2026-01-01', tid='b1'),
            _trade('sell', 10.0, 150.0, fee=5.0, ts='2026-01-02', tid=sell_id),
        ]
        # Without exclude: prior sells = 10, no lots left → under_relieved / bad
        bad = await tracker.calculate_fifo_realized_pnl(
            'TEST', sell_qty=10.0, exit_price=150.0, exit_fee=5.0,
        )
        assert bad.get('under_relieved') is True or bad['pnl_usd'] == pytest.approx(0.0)

        good = await tracker.calculate_fifo_realized_pnl(
            'TEST', sell_qty=10.0, exit_price=150.0, exit_fee=5.0,
            exclude_trade_ids={sell_id},
        )
        # proceeds 1500 - cost 1000 - fee 5 = 495
        assert good['under_relieved'] is False
        assert good['pnl_usd'] == pytest.approx(495.0)

    async def test_pre_save_path_correct(self, tracker):
        """Normal path: sell not yet in history."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _trade('buy', 10.0, 100.0, fee=0.0, ts='2026-01-01', tid='b1'),
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            'TEST', sell_qty=10.0, exit_price=150.0, exit_fee=5.0,
        )
        assert result['under_relieved'] is False
        assert result['pnl_usd'] == pytest.approx(495.0)
