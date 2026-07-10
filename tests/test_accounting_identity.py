"""A-01: venue trade id dedupe for history sync."""

import pytest
from pathlib import Path

from persistence.database import Database
from persistence.repositories import TradeRepository
from core.entities import Trade
from core.value_objects import TradingPair, Price, Quantity, TradeId
from core.enums import TradeSide, TradeStatus, OrderType
from datetime import datetime, timezone


@pytest.fixture
async def trade_repo(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.initialize()
    yield TradeRepository(db)
    await db.close()


def _mk_trade(tid: str, venue_tid: str, qty: float = 1.0) -> Trade:
    return Trade(
        id=TradeId(tid),
        pair=TradingPair('BTC', 'USD'),
        side=TradeSide.BUY,
        quantity=Quantity(qty),
        price=Price(50000),
        order_type=OrderType.MARKET,
        status=TradeStatus.EXECUTED,
        created_at=datetime.now(timezone.utc),
        executed_at=datetime.now(timezone.utc),
        executed_price=Price(50000),
        fee_cost=1.0,
        fee_currency='USD',
        venue_trade_id=venue_tid,
    )


class TestVenueTradeIdentity:
    async def test_get_by_venue_trade_id(self, trade_repo):
        t = _mk_trade('local-1', 'ex-99')
        await trade_repo.save(t)
        found = await trade_repo.get_by_venue_trade_id('ex-99')
        assert found is not None
        assert str(found.id) == 'local-1'
        assert found.venue_trade_id == 'ex-99'

    async def test_second_import_same_venue_id_findable(self, trade_repo):
        """Sync path: existing venue id means skip — simulate lookup."""
        await trade_repo.save(_mk_trade('kraken_ex-1', 'ex-1', qty=0.5))
        existing = await trade_repo.get_by_venue_trade_id('ex-1')
        assert existing is not None
        # Would skip second insert
        again = await trade_repo.get_by_venue_trade_id('ex-1')
        assert str(again.id) == str(existing.id)

    async def test_fee_currency_persisted(self, trade_repo):
        t = _mk_trade('t-fee', 'ex-fee')
        t.fee_currency = 'BTC'
        await trade_repo.save(t)
        loaded = await trade_repo.get('t-fee')
        assert loaded.fee_currency == 'BTC'
