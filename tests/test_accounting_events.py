"""FillEvent normalization."""

from datetime import datetime, timezone
from core.entities import Trade
from core.value_objects import TradingPair, Price, Quantity, TradeId
from core.enums import TradeSide, TradeStatus, OrderType
from services.accounting.events import FillEvent


class TestFillEvent:
    def test_from_trade_entity(self):
        trade = Trade(
            id=TradeId('abc-123-def'),
            pair=TradingPair('ETH', 'USD'),
            side=TradeSide.BUY,
            quantity=Quantity('1.5'),
            price=Price('2000'),
            order_type=OrderType.LIMIT,
            status=TradeStatus.EXECUTED,
            created_at=datetime.now(timezone.utc),
            executed_at=datetime.now(timezone.utc),
            executed_price=Price('2000'),
            fee_cost=2.5,
            fee_currency='USD',
            venue_trade_id='v1',
        )
        ev = FillEvent.from_trade_entity(trade)
        assert ev.venue_trade_id == 'v1'
        assert ev.quantity == '1.5'
        assert ev.notional_quote() == 3000
        assert ev.fee_currency == 'USD'

    def test_from_ccxt_trade(self):
        t = {
            'id': '999',
            'symbol': 'BTC/USD',
            'side': 'sell',
            'amount': 0.01,
            'price': 60000,
            'fee': {'cost': 1.2, 'currency': 'USD'},
            'timestamp': 1_700_000_000_000,
        }
        ev = FillEvent.from_ccxt_trade(t)
        assert ev.venue_trade_id == '999'
        assert ev.side == 'sell'
        assert ev.base == 'BTC'
