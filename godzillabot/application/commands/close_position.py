"""Close position command and handler."""

from dataclasses import dataclass
from typing import Optional

from godzillabot.application.commands.base import Command, CommandHandler, CommandError, ValidationError
from godzillabot.application.use_cases.execute_trade import (
    ExecuteTradeUseCase,
    TradeExecutionRequest,
    TradeExecutionResult,
    OrderSide
)
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.entities import OrderType, Position
from godzillabot.core.repositories import PositionRepository
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.core.events import DomainEvent
from godzillabot.infrastructure.logging import StructuredLogger, LogContext


@dataclass
class PositionClosedEvent(DomainEvent):
    """Event raised when a position is closed."""
    asset: str
    quantity: Quantity
    entry_price: Price
    exit_price: Price
    realized_pnl: float
    reason: str


@dataclass(kw_only=True)
class ClosePositionCommand(Command):
    """Command to close a position."""
    
    asset: str
    quantity: Optional[Quantity] = None  # None means close entire position
    order_type: OrderType = OrderType.MARKET
    limit_price: Optional[Price] = None
    reason: str = "manual_close"
    
    def validate(self) -> None:
        """Validate the command."""
        if not self.asset:
            raise ValidationError("Asset is required")
        
        if self.quantity and self.quantity.value <= 0:
            raise ValidationError("Quantity must be positive")
        
        if self.order_type == OrderType.LIMIT and not self.limit_price:
            raise ValidationError("Limit orders require a limit price")


@dataclass
class ClosePositionResult:
    """Result of closing a position."""
    success: bool
    asset: str
    quantity_closed: Quantity
    exit_price: Optional[Price]
    realized_pnl: Optional[float]
    trade_result: Optional[TradeExecutionResult]
    message: str


class ClosePositionCommandHandler(CommandHandler[ClosePositionCommand, ClosePositionResult]):
    """Handler for close position command."""
    
    def __init__(
        self,
        position_repo: PositionRepository,
        execute_trade_use_case: ExecuteTradeUseCase,
        event_bus: AsyncEventBus,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize handler."""
        self._position_repo = position_repo
        self._execute_trade_use_case = execute_trade_use_case
        self._event_bus = event_bus
        self._logger = logger or StructuredLogger(__name__)
    
    async def handle(self, command: ClosePositionCommand) -> ClosePositionResult:
        """Handle close position command."""
        with LogContext(
            command_id=command.command_id,
            asset=command.asset,
            reason=command.reason
        ):
            # Validate command
            command.validate()
            
            self._logger.info(f"Processing close position command for {command.asset}")
            
            # Get current position
            position = await self._position_repo.find_by_asset(command.asset)
            if not position:
                return ClosePositionResult(
                    success=False,
                    asset=command.asset,
                    quantity_closed=Quantity(0),
                    exit_price=None,
                    realized_pnl=None,
                    trade_result=None,
                    message=f"No open position found for {command.asset}"
                )
            
            # Determine quantity to close
            quantity_to_close = command.quantity or position.quantity
            
            # Validate we're not closing more than we have
            if quantity_to_close > position.quantity:
                return ClosePositionResult(
                    success=False,
                    asset=command.asset,
                    quantity_closed=Quantity(0),
                    exit_price=None,
                    realized_pnl=None,
                    trade_result=None,
                    message=f"Cannot close {quantity_to_close}. Position only has {position.quantity}"
                )
            
            # Create sell order
            trade_request = TradeExecutionRequest(
                pair=TradingPair(command.asset, "USD"),  # Assume USD pairs
                side=OrderSide.SELL,
                quantity=quantity_to_close,
                order_type=command.order_type,
                limit_price=command.limit_price,
                notes=f"Position close: {command.reason}"
            )
            
            # Execute trade
            trade_result = await self._execute_trade_use_case.execute(trade_request)
            
            if trade_result.status.value == "SUCCESS":
                # Calculate realized P&L
                entry_value = float(position.entry_price.value) * float(quantity_to_close.value)
                # Handle both Price object and float (defensive)
                if hasattr(trade_result.executed_price, 'value'):
                    exit_price_value = float(trade_result.executed_price.value)
                else:
                    exit_price_value = float(trade_result.executed_price)
                exit_value = exit_price_value * float(quantity_to_close.value)
                
                # Handle fees safely - fees might be None or a Money object
                fees = 0.0
                if trade_result.fees:
                    if hasattr(trade_result.fees, 'amount'):
                        fees = float(trade_result.fees.amount)
                    else:
                        fees = float(trade_result.fees)
                
                realized_pnl = exit_value - entry_value - fees
                
                # Publish event
                await self._event_bus.publish(
                    PositionClosedEvent(
                        asset=command.asset,
                        quantity=quantity_to_close,
                        entry_price=position.entry_price,
                        exit_price=trade_result.executed_price,
                        realized_pnl=realized_pnl,
                        reason=command.reason
                    )
                )
                
                self._logger.success(
                    f"Position closed successfully for {command.asset}",
                    quantity=float(quantity_to_close.value),
                    realized_pnl=realized_pnl
                )
                
                return ClosePositionResult(
                    success=True,
                    asset=command.asset,
                    quantity_closed=quantity_to_close,
                    exit_price=trade_result.executed_price,
                    realized_pnl=realized_pnl,
                    trade_result=trade_result,
                    message="Position closed successfully"
                )
            else:
                return ClosePositionResult(
                    success=False,
                    asset=command.asset,
                    quantity_closed=Quantity(0),
                    exit_price=None,
                    realized_pnl=None,
                    trade_result=trade_result,
                    message=f"Failed to close position: {trade_result.message}"
                )