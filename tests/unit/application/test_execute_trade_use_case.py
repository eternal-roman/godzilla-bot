"""Unit tests for execute trade use case."""

import pytest
from datetime import datetime
from unittest.mock import Mock, AsyncMock
from decimal import Decimal
from godzillabot.application.use_cases.execute_trade import (
    ExecuteTradeUseCase,
    TradeExecutionRequest,
    TradeExecutionResult,
    ExecutionStatus,
    ExecutionError,
)
from godzillabot.core.value_objects import (
    TradingPair, Price, Quantity, Money, TradeId
)
from godzillabot.core.entities import (
    Trade, TradeSide, TradeStatus, Position, OrderType
)
from godzillabot.core.enums import OrderSide
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.core.events import TradeExecutedEvent, PositionOpenedEvent


class TestExecuteTradeUseCase:
    """Test execute trade use case."""
    
    @pytest.fixture
    def trade_repo(self):
        """Create mock trade repository."""
        return Mock()
    
    @pytest.fixture
    def position_repo(self):
        """Create mock position repository."""
        return Mock()
    
    @pytest.fixture
    def exchange_service(self):
        """Create mock exchange service."""
        return Mock()
    
    @pytest.fixture
    def event_bus(self):
        """Create event bus."""
        return AsyncEventBus()
    
    @pytest.fixture
    def use_case(self, trade_repo, position_repo, exchange_service, event_bus):
        """Create execute trade use case."""
        return ExecuteTradeUseCase(trade_repo, position_repo, exchange_service, event_bus)
    
    async def test_execute_market_buy_order(self, use_case, trade_repo, position_repo, exchange_service):
        """Test executing a market buy order."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET,
            confidence=0.85,
            strategy_id="momentum_strategy"
        )
        
        # Mock exchange service to return successful execution
        exchange_response = {
            "id": "ORDER123",
            "status": "closed",
            "filled": 0.1,
            "average": 50000,
            "cost": 5000,
            "fee": {"cost": 5.0, "currency": "USD"}
        }
        
        exchange_service.create_order = AsyncMock(return_value=exchange_response)
        exchange_service.get_balance = AsyncMock(return_value={"USD": 10000.0})
        
        # Mock repositories
        trade_repo.save = AsyncMock()
        position_repo.find_by_asset = AsyncMock(return_value=None)
        position_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert isinstance(result, TradeExecutionResult)
        assert result.status == ExecutionStatus.SUCCESS
        assert result.trade_id is not None
        assert result.exchange_order_id == "ORDER123"
        assert result.executed_price == Price(50000)
        assert result.executed_quantity == Quantity(0.1)
        assert result.fees == Money(5.0, "USD")
        assert result.total_cost == Money(5005.0, "USD")  # Cost + fees
        
        # Verify trade was saved
        trade_repo.save.assert_called_once()
        saved_trade = trade_repo.save.call_args[0][0]
        assert saved_trade.status == TradeStatus.EXECUTED
        
        # Verify position was created
        position_repo.save.assert_called_once()
    
    async def test_execute_limit_sell_order(self, use_case, trade_repo, position_repo, exchange_service):
        """Test executing a limit sell order."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.SELL,
            quantity=Quantity(0.1),
            order_type=OrderType.LIMIT,
            limit_price=Price(51000),
            confidence=0.75
        )
        
        # Mock existing position
        existing_position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=existing_position)
        
        # Mock exchange service
        exchange_response = {
            "id": "ORDER456",
            "status": "open",
            "filled": 0,
            "average": 0,
            "cost": 0,
            "fee": {"cost": 0, "currency": "USD"}
        }
        
        exchange_service.create_order = AsyncMock(return_value=exchange_response)
        exchange_service.get_balance = AsyncMock(return_value={"BTC": 0.5})
        
        # Mock repositories
        trade_repo.save = AsyncMock()
        position_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.status == ExecutionStatus.PENDING
        assert result.exchange_order_id == "ORDER456"
        assert result.executed_price is None  # Not filled yet
        assert result.message == "Limit order placed, waiting for execution"
        
        # Verify trade was saved as pending
        trade_repo.save.assert_called_once()
        saved_trade = trade_repo.save.call_args[0][0]
        assert saved_trade.status == TradeStatus.PENDING
    
    async def test_execute_with_stop_loss_and_take_profit(self, use_case, trade_repo, position_repo, exchange_service):
        """Test executing order with stop loss and take profit."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET,
            stop_loss=Price(48000),
            take_profit=Price(52000),
            confidence=0.9
        )
        
        # Mock exchange service
        main_order = {
            "id": "MAIN123",
            "status": "closed",
            "filled": 0.1,
            "average": 50000,
            "cost": 5000,
            "fee": {"cost": 5.0, "currency": "USD"}
        }
        
        stop_loss_order = {
            "id": "SL123",
            "status": "open",
            "type": "stop-loss"
        }
        
        take_profit_order = {
            "id": "TP123",
            "status": "open",
            "type": "take-profit"
        }
        
        exchange_service.create_order = AsyncMock(side_effect=[main_order, stop_loss_order, take_profit_order])
        exchange_service.get_balance = AsyncMock(return_value={"USD": 10000.0})
        
        # Mock repositories
        trade_repo.save = AsyncMock()
        position_repo.find_by_asset = AsyncMock(return_value=None)
        position_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.status == ExecutionStatus.SUCCESS
        assert result.stop_loss_order_id == "SL123"
        assert result.take_profit_order_id == "TP123"
        assert len(result.warnings) == 0
        
        # Verify 3 orders were created
        assert exchange_service.create_order.call_count == 3
    
    async def test_execute_with_insufficient_balance(self, use_case, trade_repo, exchange_service):
        """Test executing order with insufficient balance."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(1.0),  # Large quantity
            order_type=OrderType.MARKET,
            confidence=0.8
        )
        
        # Mock exchange service with low balance
        exchange_service.get_balance = AsyncMock(return_value={"USD": 100.0})  # Not enough
        
        # Execute and expect error
        with pytest.raises(ExecutionError, match="Insufficient balance"):
            await use_case.execute(request)
    
    async def test_execute_with_exchange_error(self, use_case, trade_repo, exchange_service):
        """Test handling exchange errors."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        # Mock exchange service to raise error
        exchange_service.get_balance = AsyncMock(return_value={"USD": 10000.0})
        exchange_service.create_order = AsyncMock(side_effect=Exception("Network error"))
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.status == ExecutionStatus.FAILED
        assert "Network error" in result.message
        assert result.exchange_order_id is None
    
    async def test_position_update_on_buy(self, use_case, trade_repo, position_repo, exchange_service):
        """Test position update when buying."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        # Mock existing position
        existing_position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=existing_position)
        position_repo.save = AsyncMock()
        
        # Mock exchange
        exchange_response = {
            "id": "ORDER789",
            "status": "closed",
            "filled": 0.1,
            "average": 50000,
            "cost": 5000,
            "fee": {"cost": 5.0, "currency": "USD"}
        }
        
        exchange_service.create_order = AsyncMock(return_value=exchange_response)
        exchange_service.get_balance = AsyncMock(return_value={"USD": 10000.0})
        
        trade_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert position was updated
        position_repo.save.assert_called_once()
        updated_position = position_repo.save.call_args[0][0]
        assert updated_position.quantity == Quantity(0.6)  # 0.5 + 0.1
        # Average price should be updated: (0.5 * 45000 + 0.1 * 50000) / 0.6 = 45833.33
        assert float(updated_position.entry_price.value) == pytest.approx(45833.33, rel=0.01)
    
    async def test_position_close_on_full_sell(self, use_case, trade_repo, position_repo, exchange_service):
        """Test position closure when selling entire holding."""
        # Setup
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.SELL,
            quantity=Quantity(0.5),  # Sell entire position
            order_type=OrderType.MARKET
        )
        
        # Mock existing position
        existing_position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=existing_position)
        position_repo.save = AsyncMock()
        
        # Mock exchange
        exchange_response = {
            "id": "SELL123",
            "status": "closed",
            "filled": 0.5,
            "average": 50000,
            "cost": 25000,
            "fee": {"cost": 25.0, "currency": "USD"}
        }
        
        exchange_service.create_order = AsyncMock(return_value=exchange_response)
        exchange_service.get_balance = AsyncMock(return_value={"BTC": 0.5})
        
        trade_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert position was closed
        position_repo.save.assert_called_once()
        updated_position = position_repo.save.call_args[0][0]
        assert updated_position.is_closed
        assert updated_position.exit_price == Price(50000)
        # P&L: (50000 - 45000) * 0.5 - fees = 2500 - 25 = 2475
        assert float(updated_position.realized_pnl.amount) == pytest.approx(2475.0, rel=0.01)
    
    async def test_event_publishing(self, use_case, trade_repo, position_repo, exchange_service, event_bus):
        """Test that events are published correctly."""
        # Setup event handler to capture events
        captured_events = []
        
        class TestHandler:
            async def handle(self, event):
                captured_events.append(event)
        
        handler = TestHandler()
        event_bus.subscribe(TradeExecutedEvent, handler)
        event_bus.subscribe(PositionOpenedEvent, handler)
        
        # Setup request
        request = TradeExecutionRequest(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        # Mock exchange
        exchange_response = {
            "id": "EVENT123",
            "status": "closed",
            "filled": 0.1,
            "average": 50000,
            "cost": 5000,
            "fee": {"cost": 5.0, "currency": "USD"}
        }
        
        exchange_service.create_order = AsyncMock(return_value=exchange_response)
        exchange_service.get_balance = AsyncMock(return_value={"USD": 10000.0})
        
        # Mock repositories
        trade_repo.save = AsyncMock()
        position_repo.find_by_asset = AsyncMock(return_value=None)
        position_repo.save = AsyncMock()
        
        # Execute
        result = await use_case.execute(request)
        
        # Wait for events to be processed
        await event_bus.wait_for_handlers()
        
        # Assert events were published
        assert len(captured_events) == 2
        assert isinstance(captured_events[0], TradeExecutedEvent)
        assert isinstance(captured_events[1], PositionOpenedEvent)