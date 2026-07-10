"""Phase 3: portfolio prefers shadow open_basis."""

import pytest
from unittest.mock import AsyncMock, MagicMock

from services.portfolio_tracker import PortfolioTracker
from services.accounting.ledger_bridge import ShadowLedger
from services.accounting.events import FillEvent
from datetime import datetime, timezone


@pytest.fixture
def tracker_with_shadow():
    trade_repo = MagicMock()
    trade_repo.get_trade_history_for_asset = AsyncMock(return_value=[])
    trade_repo.get_implicit_quote_trades = AsyncMock(return_value=[])
    position_repo = MagicMock()
    position_repo.find_open_positions = AsyncMock(return_value=[])
    t = PortfolioTracker(trade_repo, position_repo)
    shadow = ShadowLedger()
    shadow.post_fill(FillEvent(
        venue="KRAKEN", venue_trade_id="b1", base="ADA", quote="USD",
        side="buy", quantity="1000", price="0.50", fee="0", fee_currency="USD",
        effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat(),
    ))
    t.set_shadow_ledger(shadow)
    return t


class TestPortfolioSot:
    async def test_shadow_basis_used(self, tracker_with_shadow):
        cb = await tracker_with_shadow._cost_basis_for("ADA", 1000.0)
        assert cb["total_cost"] == pytest.approx(500.0)
        assert cb["avg_price"] == pytest.approx(0.50)
