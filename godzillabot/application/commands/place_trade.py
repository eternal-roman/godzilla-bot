"""Place trade command and handler."""

from dataclasses import dataclass
from typing import Optional

from godzillabot.application.commands.base import Command, CommandHandler, ValidationError
from godzillabot.application.use_cases.execute_trade import (
    ExecuteTradeUseCase,
    TradeExecutionRequest,
    TradeExecutionResult
)
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.enums import OrderType, OrderSide
from godzillabot.infrastructure.logging import StructuredLogger, LogContext


@dataclass(kw_only=True)
class PlaceTradeCommand(Command):
    """Command to place a trade."""
    
    pair: TradingPair
    side: OrderSide
    quantity: Quantity
    order_type: OrderType
    limit_price: Optional[Price] = None
    stop_price: Optional[Price] = None
    stop_loss: Optional[Price] = None
    take_profit: Optional[Price] = None
    confidence: float = 0.0
    strategy_id: Optional[str] = None
    notes: Optional[str] = None
    
    def validate(self) -> None:
        """Validate the command.
        
        Raises:
            ValidationError: If validation fails
        """
        # Validate quantity
        if self.quantity.value <= 0:
            raise ValidationError("Quantity must be positive")
        
        # Validate limit orders have price
        if self.order_type == OrderType.LIMIT and not self.limit_price:
            raise ValidationError("Limit orders require a limit price")
        
        # Validate stop orders have stop price
        if self.order_type == OrderType.STOP_LOSS and not self.stop_price:
            raise ValidationError("Stop orders require a stop price")
        
        # Validate confidence
        if not 0 <= self.confidence <= 1:
            raise ValidationError("Confidence must be between 0 and 1")
        
        # Validate risk parameters
        if self.stop_loss and self.side == OrderSide.BUY:
            if self.limit_price and self.stop_loss >= self.limit_price:
                raise ValidationError("Stop loss must be below limit price for buy orders")
        
        if self.take_profit and self.side == OrderSide.BUY:
            if self.limit_price and self.take_profit <= self.limit_price:
                raise ValidationError("Take profit must be above limit price for buy orders")


class PlaceTradeCommandHandler(CommandHandler[PlaceTradeCommand, TradeExecutionResult]):
    """Handler for place trade command."""
    
    def __init__(
        self,
        execute_trade_use_case: ExecuteTradeUseCase,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize handler.
        
        Args:
            execute_trade_use_case: The trade execution use case
            logger: Optional logger
        """
        self._execute_trade_use_case = execute_trade_use_case
        self._logger = logger or StructuredLogger(__name__)
    
    async def handle(self, command: PlaceTradeCommand) -> TradeExecutionResult:
        """Handle place trade command.
        
        Args:
            command: The command to handle
            
        Returns:
            Trade execution result
            
        Raises:
            ValidationError: If command validation fails
        """
        with LogContext(
            command_id=command.command_id,
            pair=str(command.pair),
            side=command.side.value,
            quantity=float(command.quantity.value)
        ):
            # Validate command
            command.validate()
            
            self._logger.info(f"Processing place trade command for {command.pair}")
            
            # Convert to execution request
            request = TradeExecutionRequest(
                pair=command.pair,
                side=command.side,
                quantity=command.quantity,
                order_type=command.order_type,
                limit_price=command.limit_price,
                stop_price=command.stop_price,
                stop_loss=command.stop_loss,
                take_profit=command.take_profit,
                confidence=command.confidence,
                strategy_id=command.strategy_id,
                notes=command.notes
            )
            
            # Execute trade
            result = await self._execute_trade_use_case.execute(request)
            
            if result.status.value == "SUCCESS":
                # Handle fees safely - fees might be None, Money object, or float
                fees_value = None
                if result.fees:
                    if hasattr(result.fees, 'amount'):
                        fees_value = float(result.fees.amount)
                    elif isinstance(result.fees, (int, float)):
                        fees_value = float(result.fees)
                
                # Handle executed_price safely - might be Price object, float, or string
                executed_price_value = None
                if result.executed_price:
                    if hasattr(result.executed_price, 'value'):
                        executed_price_value = float(result.executed_price.value)
                    elif isinstance(result.executed_price, (int, float)):
                        executed_price_value = float(result.executed_price)
                    elif isinstance(result.executed_price, str):
                        try:
                            executed_price_value = float(result.executed_price)
                        except (ValueError, TypeError):
                            self._logger.warning(
                                f"Could not parse executed_price: {result.executed_price}"
                            )
                
                self._logger.success(
                    f"Trade executed successfully: {result.exchange_order_id}",
                    executed_price=executed_price_value,
                    fees=fees_value
                )
            else:
                self._logger.warning(
                    f"Trade execution {result.status.value}: {result.message}",
                    status=result.status.value
                )
            
            return result