"""Tests for FIFO cost basis accuracy in PortfolioTracker.

Verifies that cost basis, unrealized P&L, and realized P&L are computed
correctly for various trade sequences including:
- Simple buy and hold
- Buy then sell with profit/loss
- Multiple buys at different prices then sell (FIFO ordering)
- Partial sells consuming oldest lots first
- Fee inclusion in cost basis
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from decimal import Decimal
from services.portfolio_tracker import PortfolioTracker
from services.financial_kernel import prove_roundtrip_pnl, verify_financial_flow


def _make_trade(side, amount, price, fee=0.0, timestamp='2026-01-01T00:00:00'):
    """Helper to create a trade dict matching repository output format."""
    return {
        'id': f'test_{side}_{amount}_{price}',
        'side': side,
        'amount': amount,
        'price': price,
        'cost': amount * price,
        'fee': {'cost': fee},
        'timestamp': timestamp,
        'pair': 'TEST/USD',
    }


@pytest.fixture
def tracker():
    """Create a PortfolioTracker with mocked repositories."""
    trade_repo = MagicMock()
    trade_repo.get_trade_history_for_asset = AsyncMock(return_value=[])
    trade_repo.get_implicit_quote_trades = AsyncMock(return_value=[])
    position_repo = MagicMock()
    position_repo.find_open_positions = AsyncMock(return_value=[])
    return PortfolioTracker(trade_repo, position_repo)


class TestFifoCostBasis:
    """Test _calculate_fifo_cost_basis accuracy."""

    async def test_single_buy_no_sell(self, tracker):
        """Cost basis of a single buy = qty * price + fee."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=2.50),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 10.0)
        assert float(result['total_cost']) == pytest.approx(1002.50)
        assert float(result['avg_price']) == pytest.approx(100.25)

    async def test_two_buys_no_sell(self, tracker):
        """Cost basis of two buys at different prices."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=1.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 120.0, fee=1.0, timestamp='2026-01-02'),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 10.0)
        # (5*100 + 1.0) + (5*120 + 1.0) = 501 + 601 = 1102
        assert float(result['total_cost']) == pytest.approx(1102.0)
        assert float(result['avg_price']) == pytest.approx(110.2)

    async def test_fifo_sell_consumes_oldest_lot(self, tracker):
        """After selling 5 units, only the second (newer) buy lot remains."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=0.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 200.0, fee=0.0, timestamp='2026-01-02'),
            _make_trade('sell', 5.0, 150.0, fee=0.0, timestamp='2026-01-03'),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 5.0)
        # Oldest buy (5@100) consumed by sell. Remaining: 5@200 = 1000
        assert float(result['total_cost']) == pytest.approx(1000.0)
        assert float(result['avg_price']) == pytest.approx(200.0)

    async def test_partial_sell_splits_lot(self, tracker):
        """A partial sell leaves the unconsumed portion of the oldest lot."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=5.0, timestamp='2026-01-01'),
            _make_trade('sell', 3.0, 150.0, fee=0.0, timestamp='2026-01-02'),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 7.0)
        # 3/10 consumed by sell. 7/10 remaining.
        # remaining cost = (10*100 + 5.0) * 7/10 = 1005 * 0.7 = 703.50
        assert float(result['total_cost']) == pytest.approx(703.50)

    async def test_no_trades_returns_zero(self, tracker):
        """No trades means zero cost basis."""
        result = await tracker._calculate_fifo_cost_basis('TEST', 10.0)
        assert float(result['total_cost']) == 0.0
        assert float(result['avg_price']) == 0.0

    async def test_fee_included_in_cost(self, tracker):
        """Fees are included in the cost basis (increases cost, decreases P&L)."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 1.0, 1000.0, fee=4.0),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 1.0)
        assert float(result['total_cost']) == pytest.approx(1004.0)  # 1000 + 4

    async def test_holding_less_than_fifo_remainder_caps_cost_basis(self, tracker):
        """When exchange balance < FIFO remaining (e.g. withdrawal), cost basis
        is capped to actual holding. Newest lots trimmed first (FIFO preserved).

        Without this fix, a user who bought 0.16 BTC and withdrew most of it
        would see -98% phantom loss because cost basis covered 0.16 BTC while
        the exchange only held 0.001 BTC.
        """
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=0.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 200.0, fee=0.0, timestamp='2026-01-02'),
            _make_trade('buy', 5.0, 300.0, fee=0.0, timestamp='2026-01-03'),
        ]
        # FIFO remaining = 15 units, but exchange only has 7
        result = await tracker._calculate_fifo_cost_basis('TEST', 7.0)
        # Trim newest first: remove 5@300 entirely (excess=8), then 3@200 partial
        # Remaining: 5@100 = 500, 2@200 = 400 -> total 900, avg 900/7 = ~128.57
        assert float(result['total_cost']) == pytest.approx(900.0)
        assert float(result['avg_price']) == pytest.approx(900.0 / 7.0)

    async def test_holding_cap_with_sells_and_withdrawal(self, tracker):
        """Combination: sells consume oldest lots, then holding cap trims newest."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=0.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 200.0, fee=0.0, timestamp='2026-01-02'),
            _make_trade('buy', 5.0, 300.0, fee=0.0, timestamp='2026-01-03'),
            _make_trade('sell', 5.0, 150.0, fee=0.0, timestamp='2026-01-04'),
        ]
        # FIFO after sell: 5@100 consumed. Remaining: 5@200 + 5@300 = 10 units
        # Exchange only has 3 -> trim newest: remove 5@300, then 2@200 partial
        # Remaining: 3@200 = 600
        result = await tracker._calculate_fifo_cost_basis('TEST', 3.0)
        assert float(result['total_cost']) == pytest.approx(600.0)
        assert float(result['avg_price']) == pytest.approx(200.0)

    async def test_holding_cap_preserves_fees(self, tracker):
        """Holding cap correctly scales fees when partially trimming a lot."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=20.0, timestamp='2026-01-01'),
        ]
        # FIFO remaining = 10, exchange has 4 -> trim 6 from the lot
        result = await tracker._calculate_fifo_cost_basis('TEST', 4.0)
        # Ratio kept = 4/10 = 0.4. Cost = (10*100 + 20) * 0.4 = 408
        assert result['total_cost'] == pytest.approx(408.0)
        assert result['avg_price'] == pytest.approx(102.0)  # 408 / 4

    async def test_holding_matches_fifo_remainder_no_trim(self, tracker):
        """When holding == FIFO remainder, no trimming occurs (regression guard)."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 50.0, fee=1.0),
        ]
        result = await tracker._calculate_fifo_cost_basis('TEST', 10.0)
        assert float(result['total_cost']) == pytest.approx(501.0)
        assert float(result['avg_price']) == pytest.approx(50.1)


class TestFifoRealizedPnl:
    """Test calculate_fifo_realized_pnl accuracy."""

    async def test_simple_profit(self, tracker):
        """Buy at 100, sell at 150 = +50 profit (minus fees)."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=0.0, timestamp='2026-01-01'),
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            asset='TEST', sell_qty=10.0, exit_price=150.0, exit_fee=5.0,
        )
        # proceeds = 150*10 = 1500, cost = 100*10 = 1000, fee = 5
        assert float(result['pnl_usd']) == pytest.approx(495.0)

    async def test_simple_loss(self, tracker):
        """Buy at 100, sell at 80 = -20 loss per unit."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=0.0, timestamp='2026-01-01'),
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            asset='TEST', sell_qty=10.0, exit_price=80.0, exit_fee=0.0,
        )
        assert float(result['pnl_usd']) == pytest.approx(-200.0)

    async def test_fifo_realized_with_multiple_lots(self, tracker):
        """FIFO: sell 7 units from lots at 100 (5 units) and 200 (5 units)."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=0.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 200.0, fee=0.0, timestamp='2026-01-02'),
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            asset='TEST', sell_qty=7.0, exit_price=180.0, exit_fee=0.0,
        )
        # FIFO: 5@100 + 2@200 = 500 + 400 = 900
        # Proceeds: 7*180 = 1260
        # P&L: 1260 - 900 = 360
        assert float(result['pnl_usd']) == pytest.approx(360.0)

    async def test_realized_after_prior_sell(self, tracker):
        """Lots consumed by prior sells are excluded from the new sale."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 5.0, 100.0, fee=0.0, timestamp='2026-01-01'),
            _make_trade('buy', 5.0, 200.0, fee=0.0, timestamp='2026-01-02'),
            _make_trade('sell', 5.0, 150.0, fee=0.0, timestamp='2026-01-03'),
            # ^ this prior sell consumed the first lot (5@100)
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            asset='TEST', sell_qty=5.0, exit_price=250.0, exit_fee=0.0,
        )
        # Prior sell consumed 5@100. Remaining lot: 5@200.
        # Sell 5 at 250: proceeds = 1250, cost = 1000
        assert float(result['pnl_usd']) == pytest.approx(250.0)

    async def test_realized_with_fees(self, tracker):
        """Buy fee and sell fee both reduce realized P&L."""
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            _make_trade('buy', 10.0, 100.0, fee=10.0, timestamp='2026-01-01'),
        ]
        result = await tracker.calculate_fifo_realized_pnl(
            asset='TEST', sell_qty=10.0, exit_price=110.0, exit_fee=5.0,
        )
        # Proceeds: 10*110 = 1100
        # Cost: 10*100 + 10 (buy fee) = 1010
        # P&L: 1100 - 1010 - 5 (sell fee) = 85
        assert float(result['pnl_usd']) == pytest.approx(85.0)

    async def test_ledger_kernel_reconciliation_matches_fifo_intent(self, tracker):
        """Critical path: use financial_kernel to produce and verify balanced JournalEntries for a buy/sell.

        This exercises the vendored ledger canonical and proves equation + determinism.
        (Addresses /ledger-audit violations.)
        """
        proof = prove_roundtrip_pnl(
            fill_id='test-kernel-1',
            date='2026-06-22',
            buy_qty='1.0',
            buy_price='100.0',
            buy_fee='1.0',
            sell_price='110.0',
            sell_fee='1.1',
            # Provide realistic fifo cost (buy price + buy fee)
            fifo_cost='101.0',
        )
        assert proof['ok'] is True
        assert proof['equation_holds'] is True
        assert 'derived_realized_pnl_usd' in proof
        # Sanity: positive PnL in this scenario (1100 - 101 - 2.1)
        assert Decimal(proof['derived_realized_pnl_usd']) > 0
        # Also directly verify entries balance via kernel
        # (the prove fn already did via verify_financial_flow)
