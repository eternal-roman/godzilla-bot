"""Unit tests for core value objects."""

import pytest
from decimal import Decimal
from godzillabot.core.value_objects import (
    Price,
    Quantity,
    Money,
    TradingPair,
    Percentage,
    TradeId,
    InvalidValueError,
)


class TestPrice:
    """Test Price value object."""

    def test_price_creation_valid(self):
        """Test creating a valid price."""
        price = Price(100.50)
        assert price.value == Decimal("100.50")

    def test_price_creation_from_string(self):
        """Test creating price from string."""
        price = Price("100.50")
        assert price.value == Decimal("100.50")

    def test_price_creation_negative_raises_error(self):
        """Test that negative prices raise an error."""
        with pytest.raises(InvalidValueError, match="Price cannot be negative"):
            Price(-10)

    def test_price_equality(self):
        """Test price equality comparison."""
        price1 = Price(100.0)
        price2 = Price(100.0)
        price3 = Price(200.0)

        assert price1 == price2
        assert price1 != price3

    def test_price_comparison(self):
        """Test price comparison operations."""
        price1 = Price(100.0)
        price2 = Price(200.0)

        assert price1 < price2
        assert price2 > price1
        assert price1 <= price2
        assert price2 >= price1

    def test_price_arithmetic(self):
        """Test price arithmetic operations."""
        price1 = Price(100.0)
        price2 = Price(50.0)

        assert price1 + price2 == Price(150.0)
        assert price1 - price2 == Price(50.0)
        assert price1 * 2 == Price(200.0)
        assert price1 / 2 == Price(50.0)

    def test_price_string_representation(self):
        """Test price string representation."""
        price = Price(1234.567)
        assert str(price) == "1234.57"  # 2 decimal places
        assert repr(price) == "Price('1234.567')"


class TestQuantity:
    """Test Quantity value object."""

    def test_quantity_creation_valid(self):
        """Test creating a valid quantity."""
        qty = Quantity(10.5)
        assert qty.value == Decimal("10.5")

    def test_quantity_creation_negative_raises_error(self):
        """Test that negative quantities raise an error."""
        with pytest.raises(InvalidValueError, match="Quantity cannot be negative"):
            Quantity(-1)

    def test_quantity_zero_is_valid(self):
        """Test that zero quantity is valid."""
        qty = Quantity(0)
        assert qty.value == Decimal("0")
        assert qty.is_zero()

    def test_quantity_arithmetic(self):
        """Test quantity arithmetic operations."""
        qty1 = Quantity(10.0)
        qty2 = Quantity(5.0)

        assert qty1 + qty2 == Quantity(15.0)
        assert qty1 - qty2 == Quantity(5.0)
        assert qty1 * 2 == Quantity(20.0)
        assert qty1 / 2 == Quantity(5.0)

    def test_quantity_precision(self):
        """Test quantity precision handling."""
        qty = Quantity(0.12345678)  # 8 decimal places
        assert str(qty) == "0.12345678"


class TestMoney:
    """Test Money value object."""

    def test_money_creation(self):
        """Test creating money with amount and currency."""
        money = Money(100.50, "USD")
        assert money.amount == Decimal("100.50")
        assert money.currency == "USD"

    def test_money_negative_is_valid(self):
        """Test that negative money is valid (for losses)."""
        money = Money(-100.0, "USD")
        assert money.amount == Decimal("-100.0")

    def test_money_arithmetic_same_currency(self):
        """Test money arithmetic with same currency."""
        money1 = Money(100.0, "USD")
        money2 = Money(50.0, "USD")

        assert money1 + money2 == Money(150.0, "USD")
        assert money1 - money2 == Money(50.0, "USD")

    def test_money_arithmetic_different_currency_raises_error(self):
        """Test that arithmetic with different currencies raises error."""
        money1 = Money(100.0, "USD")
        money2 = Money(50.0, "EUR")

        with pytest.raises(InvalidValueError, match="Currency mismatch"):
            money1 + money2

    def test_money_string_representation(self):
        """Test money string representation."""
        money = Money(1234.567, "USD")
        assert str(money) == "$1,234.57"
        assert repr(money) == "Money('1234.567', 'USD')"


class TestTradingPair:
    """Test TradingPair value object."""

    def test_trading_pair_creation(self):
        """Test creating a trading pair."""
        pair = TradingPair("BTC", "USD")
        assert pair.base == "BTC"
        assert pair.quote == "USD"
        assert pair.symbol == "BTC/USD"

    def test_trading_pair_from_symbol(self):
        """Test creating trading pair from symbol."""
        pair = TradingPair.from_symbol("BTC/USD")
        assert pair.base == "BTC"
        assert pair.quote == "USD"

    def test_trading_pair_invalid_symbol_raises_error(self):
        """Test that invalid symbol raises error."""
        with pytest.raises(InvalidValueError, match="Invalid trading pair symbol"):
            TradingPair.from_symbol("INVALID")

    def test_trading_pair_equality(self):
        """Test trading pair equality."""
        pair1 = TradingPair("BTC", "USD")
        pair2 = TradingPair("BTC", "USD")
        pair3 = TradingPair("ETH", "USD")

        assert pair1 == pair2
        assert pair1 != pair3

    def test_trading_pair_immutability(self):
        """Test that trading pair is immutable."""
        pair = TradingPair("BTC", "USD")
        with pytest.raises(AttributeError):
            pair.base = "ETH"


class TestPercentage:
    """Test Percentage value object."""

    def test_percentage_creation(self):
        """Test creating a percentage."""
        pct = Percentage(50.5)
        assert pct.value == Decimal("50.5")

    def test_percentage_from_decimal(self):
        """Test creating percentage from decimal."""
        pct = Percentage.from_decimal(0.505)
        assert pct.value == Decimal("50.5")

    def test_percentage_bounds_validation(self):
        """Test percentage bounds validation."""
        with pytest.raises(InvalidValueError, match="Percentage must be between"):
            Percentage(-1)

        with pytest.raises(InvalidValueError, match="Percentage must be between"):
            Percentage(101)

    def test_percentage_to_decimal(self):
        """Test converting percentage to decimal."""
        pct = Percentage(50.5)
        assert pct.to_decimal() == Decimal("0.505")

    def test_percentage_arithmetic(self):
        """Test percentage arithmetic."""
        pct1 = Percentage(50.0)
        pct2 = Percentage(25.0)

        assert pct1 + pct2 == Percentage(75.0)
        assert pct1 - pct2 == Percentage(25.0)


class TestTradeId:
    """Test TradeId value object."""

    def test_trade_id_generation(self):
        """Test generating a new trade ID."""
        trade_id1 = TradeId.generate()
        trade_id2 = TradeId.generate()

        assert trade_id1 != trade_id2
        assert len(str(trade_id1)) == 36  # UUID length

    def test_trade_id_from_string(self):
        """Test creating trade ID from string."""
        id_str = "123e4567-e89b-12d3-a456-426614174000"
        trade_id = TradeId(id_str)
        assert str(trade_id) == id_str

    def test_trade_id_invalid_format_raises_error(self):
        """Test that invalid UUID format raises error."""
        with pytest.raises(InvalidValueError, match="Invalid trade ID format"):
            TradeId("invalid-id")

    def test_trade_id_equality(self):
        """Test trade ID equality."""
        id_str = "123e4567-e89b-12d3-a456-426614174000"
        trade_id1 = TradeId(id_str)
        trade_id2 = TradeId(id_str)
        trade_id3 = TradeId.generate()

        assert trade_id1 == trade_id2
        assert trade_id1 != trade_id3