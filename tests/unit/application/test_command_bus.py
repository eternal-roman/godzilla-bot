"""Unit tests for command bus and handlers."""

import pytest
from unittest.mock import Mock, AsyncMock
from datetime import datetime

from godzillabot.application.commands.base import (
    Command, CommandHandler, CommandBus, CommandError, ValidationError
)
from godzillabot.application.commands.place_trade import (
    PlaceTradeCommand, PlaceTradeCommandHandler
)
from godzillabot.application.commands.close_position import (
    ClosePositionCommand, ClosePositionCommandHandler, ClosePositionResult
)
from godzillabot.application.use_cases.execute_trade import (
    ExecuteTradeUseCase, TradeExecutionResult, ExecutionStatus
)
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.core.entities import OrderType, Position
from godzillabot.core.enums import OrderSide
from godzillabot.core.repositories import PositionRepository
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus


class TestCommandBus:
    """Test command bus functionality."""
    
    def test_register_handler(self):
        """Test registering a handler."""
        bus = CommandBus()
        handler = Mock(spec=CommandHandler)
        
        bus.register(PlaceTradeCommand, handler)
        
        assert PlaceTradeCommand in bus._handlers
        assert bus._handlers[PlaceTradeCommand] == handler
    
    async def test_execute_command_with_handler(self):
        """Test executing a command with a registered handler."""
        bus = CommandBus()
        handler = Mock(spec=CommandHandler)
        handler.handle = AsyncMock(return_value="result")
        
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        bus.register(PlaceTradeCommand, handler)
        result = await bus.execute(command)
        
        assert result == "result"
        handler.handle.assert_called_once_with(command)
    
    async def test_execute_command_without_handler(self):
        """Test executing a command without a registered handler."""
        bus = CommandBus()
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        with pytest.raises(CommandError, match="No handler registered"):
            await bus.execute(command)


class TestPlaceTradeCommand:
    """Test place trade command validation."""
    
    def test_validate_valid_market_order(self):
        """Test validation of valid market order."""
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET,
            confidence=0.85
        )
        
        # Should not raise
        command.validate()
    
    def test_validate_invalid_quantity(self):
        """Test validation with invalid quantity."""
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0),
            order_type=OrderType.MARKET
        )
        
        with pytest.raises(ValidationError, match="Quantity must be positive"):
            command.validate()
    
    def test_validate_limit_order_without_price(self):
        """Test validation of limit order without price."""
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.LIMIT
        )
        
        with pytest.raises(ValidationError, match="Limit orders require a limit price"):
            command.validate()
    
    def test_validate_invalid_confidence(self):
        """Test validation with invalid confidence."""
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET,
            confidence=1.5
        )
        
        with pytest.raises(ValidationError, match="Confidence must be between 0 and 1"):
            command.validate()


class TestPlaceTradeCommandHandler:
    """Test place trade command handler."""
    
    @pytest.fixture
    def use_case(self):
        """Create mock use case."""
        return Mock(spec=ExecuteTradeUseCase)
    
    @pytest.fixture
    def handler(self, use_case):
        """Create handler."""
        return PlaceTradeCommandHandler(use_case)
    
    async def test_handle_successful_trade(self, handler, use_case):
        """Test handling successful trade."""
        # Setup
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET,
            confidence=0.85
        )
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.SUCCESS,
            exchange_order_id="ORDER123",
            executed_price=Price(50000),
            executed_quantity=Quantity(0.1),
            fees=Money(5, "USD"),
            message="Success"
        )
        
        use_case.execute = AsyncMock(return_value=trade_result)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result == trade_result
        use_case.execute.assert_called_once()
    
    async def test_handle_failed_trade(self, handler, use_case):
        """Test handling failed trade."""
        # Setup
        command = PlaceTradeCommand(
            pair=TradingPair("BTC", "USD"),
            side=OrderSide.BUY,
            quantity=Quantity(0.1),
            order_type=OrderType.MARKET
        )
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.FAILED,
            message="Insufficient balance"
        )
        
        use_case.execute = AsyncMock(return_value=trade_result)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result.status == ExecutionStatus.FAILED
        assert "Insufficient balance" in result.message


class TestClosePositionCommandHandler:
    """Test close position command handler."""
    
    @pytest.fixture
    def position_repo(self):
        """Create mock position repository."""
        return Mock(spec=PositionRepository)
    
    @pytest.fixture
    def use_case(self):
        """Create mock use case."""
        return Mock(spec=ExecuteTradeUseCase)
    
    @pytest.fixture
    def event_bus(self):
        """Create event bus."""
        return AsyncEventBus()
    
    @pytest.fixture
    def handler(self, position_repo, use_case, event_bus):
        """Create handler."""
        return ClosePositionCommandHandler(position_repo, use_case, event_bus)
    
    async def test_handle_close_full_position(self, handler, position_repo, use_case):
        """Test closing entire position."""
        # Setup
        command = ClosePositionCommand(
            asset="BTC",
            reason="take_profit"
        )
        
        position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=position)
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.SUCCESS,
            executed_price=Price(50000),
            executed_quantity=Quantity(0.5),
            fees=Money(25, "USD"),
            message="Success"
        )
        
        use_case.execute = AsyncMock(return_value=trade_result)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result.success is True
        assert result.quantity_closed == Quantity(0.5)
        assert result.exit_price == Price(50000)
        assert result.realized_pnl == 2475.0  # (50000-45000)*0.5 - 25
    
    async def test_handle_close_partial_position(self, handler, position_repo, use_case):
        """Test closing partial position."""
        # Setup
        command = ClosePositionCommand(
            asset="BTC",
            quantity=Quantity(0.2),
            reason="partial_profit"
        )
        
        position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=position)
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.SUCCESS,
            executed_price=Price(50000),
            executed_quantity=Quantity(0.2),
            fees=Money(10, "USD"),
            message="Success"
        )
        
        use_case.execute = AsyncMock(return_value=trade_result)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result.success is True
        assert result.quantity_closed == Quantity(0.2)
        assert result.realized_pnl == 990.0  # (50000-45000)*0.2 - 10
    
    async def test_handle_no_position_found(self, handler, position_repo):
        """Test closing position that doesn't exist."""
        # Setup
        command = ClosePositionCommand(asset="ETH")
        position_repo.find_by_asset = AsyncMock(return_value=None)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result.success is False
        assert "No open position found" in result.message
    
    async def test_handle_insufficient_quantity(self, handler, position_repo):
        """Test closing more than available."""
        # Setup
        command = ClosePositionCommand(
            asset="BTC",
            quantity=Quantity(1.0)
        )
        
        position = Position("BTC", Quantity(0.5), Price(45000))
        position_repo.find_by_asset = AsyncMock(return_value=position)
        
        # Execute
        result = await handler.handle(command)
        
        # Assert
        assert result.success is False
        assert "Cannot close" in result.message