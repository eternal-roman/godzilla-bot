"""Tests for core value objects and entities."""

import pytest
from decimal import Decimal
from datetime import datetime

from godzillabot.core.value_objects import (
    Price, Quantity, Money, TradingPair, Percentage, TradeId, ConfidenceScore,
    InvalidValueError,
)
from godzillabot.core.entities import Trade, Position, MarketData
from godzillabot.core.enums import TradeSide, TradeStatus, OrderType


# ── Value Objects ──────────────────────────────────────────────────────

class TestPrice:
    def test_creation(self):
        p = Price(100.50)
        assert p.value == Decimal('100.50')

    def test_negative_raises(self):
        with pytest.raises(InvalidValueError):
            Price(-1)

    def test_arithmetic(self):
        a = Price(10)
        b = Price(5)
        assert (a + b).value == Decimal('15')
        assert (a - b) == Decimal('5')  # __sub__ returns Decimal (not Price) to allow negative deltas
        assert (a * 2).value == Decimal('20')
        assert (a / 2).value == Decimal('5')

    def test_comparison(self):
        assert Price(10) > Price(5)
        assert Price(5) < Price(10)
        assert Price(5) == Price(5)
        assert Price(5) <= Price(5)
        assert Price(5) >= Price(5)


class TestQuantity:
    def test_creation(self):
        q = Quantity(1.5)
        assert q.value == Decimal('1.5')

    def test_is_zero(self):
        assert Quantity(0).is_zero()
        assert not Quantity(1).is_zero()


class TestMoney:
    def test_creation(self):
        m = Money(100, 'USD')
        assert m.amount == Decimal('100')
        assert m.currency == 'USD'

    def test_currency_mismatch(self):
        with pytest.raises(InvalidValueError):
            Money(100, 'USD') + Money(50, 'EUR')

    def test_negative_allowed(self):
        m = Money(-50, 'USD')
        assert m.amount == Decimal('-50')

    def test_display(self):
        assert '$' in str(Money(100, 'USD'))


class TestTradingPair:
    def test_from_symbol(self):
        p = TradingPair.from_symbol('BTC/USD')
        assert p.base == 'BTC'
        assert p.quote == 'USD'
        assert p.symbol == 'BTC/USD'

    def test_invalid_symbol(self):
        with pytest.raises(InvalidValueError):
            TradingPair.from_symbol('invalid')


class TestPercentage:
    def test_normal_range(self):
        p = Percentage(50)
        assert p.value == Decimal('50')

    def test_extended_range(self):
        p = Percentage(-50, allow_extended_range=True)
        assert p.value == Decimal('-50')

    def test_out_of_range(self):
        with pytest.raises(InvalidValueError):
            Percentage(150)


class TestTradeId:
    def test_generate(self):
        t1 = TradeId.generate()
        t2 = TradeId.generate()
        assert t1 != t2

    def test_empty_raises(self):
        with pytest.raises(InvalidValueError):
            TradeId('')


class TestConfidenceScore:
    def test_valid_range(self):
        c = ConfidenceScore(0.75)
        assert c.value == Decimal('0.75')

    def test_out_of_range(self):
        with pytest.raises(InvalidValueError):
            ConfidenceScore(1.5)


# ── Entities ──────────────────────────────────────────────────────────

class TestTrade:
    def test_create_market_buy(self):
        t = Trade.create_market_buy(
            TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
        assert t.side == TradeSide.BUY
        assert t.status == TradeStatus.PENDING

    def test_execute(self):
        t = Trade.create_market_buy(
            TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
        t.execute(Price(0.66))
        assert t.status == TradeStatus.EXECUTED
        assert t.executed_price == Price(0.66)
        assert t.executed_at is not None

    def test_cancel(self):
        t = Trade.create_market_buy(
            TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
        t.cancel("test reason")
        assert t.status == TradeStatus.CANCELLED

    def test_double_execute_raises(self):
        t = Trade.create_market_buy(
            TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
        t.execute(Price(0.66))
        with pytest.raises(ValueError):
            t.execute(Price(0.67))

    def test_calculate_value(self):
        t = Trade.create_market_buy(
            TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
        v = t.calculate_value()
        assert v.amount == Decimal('650')


class TestPosition:
    def test_unrealized_pnl_profit(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50))
        pnl = pos.calculate_unrealized_pnl(Price(0.60))
        assert pnl.amount == Decimal('100')  # (0.60-0.50)*1000

    def test_unrealized_pnl_loss(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(0.60))
        pnl = pos.calculate_unrealized_pnl(Price(0.50))
        assert pnl.amount == Decimal('-100')

    def test_pnl_percentage(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(1.00))
        pct = pos.calculate_pnl_percentage(Price(1.10))
        assert pct == Decimal('10')  # 10%

    def test_add_to_position(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50))
        pos.add_to_position(Quantity(1000), Price(0.60))
        assert pos.quantity.value == Decimal('2000')
        assert pos.entry_price.value == Decimal('0.55')  # weighted avg

    def test_close_position(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50))
        pos.close(Price(0.70))
        assert pos.is_closed
        assert pos.realized_pnl.amount == Decimal('200')

    def test_close_already_closed(self):
        pos = Position(asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50))
        pos.close(Price(0.70))
        with pytest.raises(ValueError):
            pos.close(Price(0.80))


class TestMarketData:
    def test_spread(self):
        md = MarketData(
            pair=TradingPair('BTC', 'USD'),
            bid=Price(100000), ask=Price(100100),
            last=Price(100050), volume=Quantity(100),
            timestamp=datetime.now(),
        )
        spread = md.calculate_spread()
        assert spread.value == Decimal('100')

    def test_mid_price(self):
        md = MarketData(
            pair=TradingPair('BTC', 'USD'),
            bid=Price(100000), ask=Price(100100),
            last=Price(100050), volume=Quantity(100),
            timestamp=datetime.now(),
        )
        mid = md.calculate_mid_price()
        assert mid.value == Decimal('100050')
