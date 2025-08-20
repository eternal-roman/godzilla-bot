"""Unit tests for core entities."""

import pytest
from datetime import datetime
from decimal import Decimal
from godzillabot.core.entities import (
    Trade,
    TradeSide,
    TradeStatus,
    OrderType,
    Position,
    Portfolio,
    MarketData,
)
from godzillabot.core.value_objects import (
    Price,
    Quantity,
    Money,
    TradingPair,
    TradeId,
    Percentage,
)
from godzillabot.core.events import (
    TradeCreatedEvent,
    TradeExecutedEvent,
    TradeCancelledEvent,
    PositionOpenedEvent,
    PositionClosedEvent,
    PositionUpdatedEvent,
)


class TestTrade:
    """Test Trade entity."""

    def test_create_market_buy_trade(self):
        """Test creating a market buy trade."""
        # Given
        pair = TradingPair("BTC", "USD")
        quantity = Quantity(0.1)
        price = Price(50000.0)

        # When
        trade = Trade.create_market_buy(pair, quantity, price)

        # Then
        assert trade.pair == pair
        assert trade.side == TradeSide.BUY
        assert trade.quantity == quantity
        assert trade.price == price
        assert trade.order_type == OrderType.MARKET
        assert trade.status == TradeStatus.PENDING
        assert trade.executed_at is None
        assert isinstance(trade.id, TradeId)
        assert isinstance(trade.created_at, datetime)

    def test_create_limit_sell_trade(self):
        """Test creating a limit sell trade."""
        # Given
        pair = TradingPair("BTC", "USD")
        quantity = Quantity(0.1)
        price = Price(51000.0)

        # When
        trade = Trade.create_limit_sell(pair, quantity, price)

        # Then
        assert trade.side == TradeSide.SELL
        assert trade.order_type == OrderType.LIMIT
        assert trade.price == price

    def test_execute_pending_trade(self):
        """Test executing a pending trade."""
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )
        executed_price = Price(49950.0)

        # When
        events = trade.execute(executed_price)

        # Then
        assert trade.status == TradeStatus.EXECUTED
        assert trade.executed_price == executed_price
        assert trade.executed_at is not None
        assert len(events) == 1
        assert isinstance(events[0], TradeExecutedEvent)
        assert events[0].trade_id == trade.id
        assert events[0].executed_price == executed_price

    def test_cannot_execute_already_executed_trade(self):
        """Test that executing an already executed trade raises error."""
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )
        trade.execute(Price(50000.0))

        # When/Then
        with pytest.raises(ValueError, match="Cannot execute trade in status"):
            trade.execute(Price(50000.0))

    def test_cannot_execute_cancelled_trade(self):
        """Test that executing a cancelled trade raises error."""
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )
        trade.cancel("User requested")

        # When/Then
        with pytest.raises(ValueError, match="Cannot execute trade in status"):
            trade.execute(Price(50000.0))

    def test_cancel_pending_trade(self):
        """Test cancelling a pending trade."""
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )
        reason = "Insufficient funds"

        # When
        events = trade.cancel(reason)

        # Then
        assert trade.status == TradeStatus.CANCELLED
        assert trade.cancel_reason == reason
        assert len(events) == 1
        assert isinstance(events[0], TradeCancelledEvent)
        assert events[0].trade_id == trade.id
        assert events[0].reason == reason

    def test_calculate_trade_value(self):
        """Test calculating trade value."""
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )

        # When
        value = trade.calculate_value()

        # Then
        assert value == Money(5000.0, "USD")  # 0.1 * 50000

    def test_trade_with_stop_loss(self):
        """Test creating trade with stop loss."""
        # Given
        pair = TradingPair("BTC", "USD")
        quantity = Quantity(0.1)
        price = Price(50000.0)
        stop_loss = Price(48000.0)

        # When
        trade = Trade.create_market_buy(pair, quantity, price, stop_loss=stop_loss)

        # Then
        assert trade.stop_loss == stop_loss

    def test_trade_with_take_profit(self):
        """Test creating trade with take profit."""
        # Given
        pair = TradingPair("BTC", "USD")
        quantity = Quantity(0.1)
        price = Price(50000.0)
        take_profit = Price(55000.0)

        # When
        trade = Trade.create_market_buy(pair, quantity, price, take_profit=take_profit)

        # Then
        assert trade.take_profit == take_profit


class TestPosition:
    """Test Position entity."""

    def test_create_position(self):
        """Test creating a position."""
        # Given
        asset = "BTC"
        quantity = Quantity(0.5)
        entry_price = Price(45000.0)

        # When
        position = Position(asset, quantity, entry_price)

        # Then
        assert position.asset == asset
        assert position.quantity == quantity
        assert position.entry_price == entry_price
        assert position.cost_basis == Money(22500.0, "USD")  # 0.5 * 45000

    def test_calculate_unrealized_pnl(self):
        """Test calculating unrealized P&L."""
        # Given
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        current_price = Price(50000.0)

        # When
        pnl = position.calculate_unrealized_pnl(current_price)

        # Then
        assert pnl == Money(2500.0, "USD")  # (50000 - 45000) * 0.5

    def test_calculate_unrealized_pnl_percentage(self):
        """Test calculating unrealized P&L percentage."""
        # Given
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        current_price = Price(50000.0)

        # When
        pnl_pct = position.calculate_unrealized_pnl_percentage(current_price)

        # Then
        expected = Percentage.from_decimal(Decimal("0.111111"))  # ~11.11%
        assert abs(pnl_pct.value - expected.value) < Decimal("0.01")

    def test_calculate_current_value(self):
        """Test calculating current position value."""
        # Given
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        current_price = Price(50000.0)

        # When
        value = position.calculate_current_value(current_price)

        # Then
        assert value == Money(25000.0, "USD")  # 0.5 * 50000

    def test_update_position_quantity(self):
        """Test updating position quantity."""
        # Given
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        additional_quantity = Quantity(0.3)
        new_price = Price(48000.0)

        # When
        events = position.add_to_position(additional_quantity, new_price)

        # Then
        assert position.quantity == Quantity(0.8)  # 0.5 + 0.3
        # New average price: (0.5 * 45000 + 0.3 * 48000) / 0.8 = 46125
        expected_price = Price((Decimal("0.5") * 45000 + Decimal("0.3") * 48000) / Decimal("0.8"))
        assert position.entry_price == expected_price
        assert len(events) == 1
        assert isinstance(events[0], PositionUpdatedEvent)

    def test_close_position(self):
        """Test closing a position."""
        # Given
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        exit_price = Price(50000.0)

        # When
        events = position.close(exit_price)

        # Then
        assert position.is_closed
        assert position.exit_price == exit_price
        assert position.realized_pnl == Money(2500.0, "USD")
        assert len(events) == 1
        assert isinstance(events[0], PositionClosedEvent)


class TestPortfolio:
    """Test Portfolio entity."""

    def test_create_empty_portfolio(self):
        """Test creating an empty portfolio."""
        # When
        portfolio = Portfolio()

        # Then
        assert len(portfolio.positions) == 0
        assert portfolio.calculate_total_value({}) == Money(0, "USD")

    def test_add_position_to_portfolio(self):
        """Test adding a position to portfolio."""
        # Given
        portfolio = Portfolio()
        position = Position("BTC", Quantity(0.5), Price(45000.0))

        # When
        events = portfolio.add_position(position)

        # Then
        assert len(portfolio.positions) == 1
        assert portfolio.positions["BTC"] == position
        assert len(events) == 1
        assert isinstance(events[0], PositionOpenedEvent)

    def test_calculate_portfolio_value(self):
        """Test calculating total portfolio value."""
        # Given
        portfolio = Portfolio()
        portfolio.add_position(Position("BTC", Quantity(0.5), Price(45000.0)))
        portfolio.add_position(Position("ETH", Quantity(10), Price(3000.0)))
        
        market_prices = {
            "BTC": Price(50000.0),
            "ETH": Price(3500.0)
        }

        # When
        total_value = portfolio.calculate_total_value(market_prices)

        # Then
        # BTC: 0.5 * 50000 = 25000
        # ETH: 10 * 3500 = 35000
        # Total: 60000
        assert total_value == Money(60000.0, "USD")

    def test_calculate_portfolio_allocation(self):
        """Test calculating portfolio allocation percentages."""
        # Given
        portfolio = Portfolio()
        portfolio.add_position(Position("BTC", Quantity(0.5), Price(45000.0)))
        portfolio.add_position(Position("ETH", Quantity(10), Price(3000.0)))
        
        market_prices = {
            "BTC": Price(50000.0),
            "ETH": Price(3500.0)
        }

        # When
        allocation = portfolio.calculate_allocation(market_prices)

        # Then
        # BTC: 25000 / 60000 = 41.67%
        # ETH: 35000 / 60000 = 58.33%
        assert abs(allocation["BTC"].value - Decimal("41.67")) < Decimal("0.01")
        assert abs(allocation["ETH"].value - Decimal("58.33")) < Decimal("0.01")

    def test_get_position(self):
        """Test getting a specific position."""
        # Given
        portfolio = Portfolio()
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        portfolio.add_position(position)

        # When
        retrieved = portfolio.get_position("BTC")

        # Then
        assert retrieved == position

    def test_get_nonexistent_position_returns_none(self):
        """Test getting a nonexistent position returns None."""
        # Given
        portfolio = Portfolio()

        # When
        position = portfolio.get_position("BTC")

        # Then
        assert position is None

    def test_remove_position(self):
        """Test removing a position from portfolio."""
        # Given
        portfolio = Portfolio()
        position = Position("BTC", Quantity(0.5), Price(45000.0))
        portfolio.add_position(position)

        # When
        removed = portfolio.remove_position("BTC")

        # Then
        assert removed == position
        assert len(portfolio.positions) == 0
        assert portfolio.get_position("BTC") is None


class TestMarketData:
    """Test MarketData entity."""

    def test_create_market_data(self):
        """Test creating market data."""
        # Given
        pair = TradingPair("BTC", "USD")
        bid = Price(49900.0)
        ask = Price(50100.0)
        last = Price(50000.0)
        volume = Quantity(1000.0)
        timestamp = datetime.now()

        # When
        market_data = MarketData(
            pair=pair,
            bid=bid,
            ask=ask,
            last=last,
            volume=volume,
            timestamp=timestamp
        )

        # Then
        assert market_data.pair == pair
        assert market_data.bid == bid
        assert market_data.ask == ask
        assert market_data.last == last
        assert market_data.volume == volume
        assert market_data.timestamp == timestamp

    def test_calculate_spread(self):
        """Test calculating bid-ask spread."""
        # Given
        market_data = MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49900.0),
            ask=Price(50100.0),
            last=Price(50000.0),
            volume=Quantity(1000.0),
            timestamp=datetime.now()
        )

        # When
        spread = market_data.calculate_spread()

        # Then
        assert spread == Price(200.0)  # 50100 - 49900

    def test_calculate_spread_percentage(self):
        """Test calculating bid-ask spread percentage."""
        # Given
        market_data = MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49900.0),
            ask=Price(50100.0),
            last=Price(50000.0),
            volume=Quantity(1000.0),
            timestamp=datetime.now()
        )

        # When
        spread_pct = market_data.calculate_spread_percentage()

        # Then
        # Spread: 200, Mid: 50000, Percentage: 0.4%
        assert abs(spread_pct.value - Decimal("0.4")) < Decimal("0.01")

    def test_calculate_mid_price(self):
        """Test calculating mid price."""
        # Given
        market_data = MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49900.0),
            ask=Price(50100.0),
            last=Price(50000.0),
            volume=Quantity(1000.0),
            timestamp=datetime.now()
        )

        # When
        mid_price = market_data.calculate_mid_price()

        # Then
        assert mid_price == Price(50000.0)  # (49900 + 50100) / 2