"""Execute trade use case."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any
from decimal import Decimal

from godzillabot.core.value_objects import (
    TradingPair, Price, Quantity, Money, TradeId
)
from godzillabot.core.entities import (
    Trade, TradeSide, TradeStatus, Position, OrderType
)
from godzillabot.core.enums import OrderSide, ExecutionStatus
from godzillabot.core.repositories import TradeRepository, PositionRepository, TransactionRepository, BalanceRepository
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.core.events import TradeExecutedEvent, PositionOpenedEvent
from godzillabot.core.balance import Transaction, TradingLedger
from godzillabot.infrastructure.logging import StructuredLogger, LogContext


class ExecutionError(Exception):
    """Trade execution error."""
    pass


@dataclass
class TradeExecutionRequest:
    """Request to execute a trade."""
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


@dataclass
class TradeExecutionResult:
    """Result of trade execution."""
    status: ExecutionStatus
    trade_id: Optional[TradeId] = None
    exchange_order_id: Optional[str] = None
    executed_price: Optional[Price] = None
    executed_quantity: Optional[Quantity] = None
    fees: Optional[Money] = None
    total_cost: Optional[Money] = None
    slippage: Optional[float] = None
    execution_time: Optional[datetime] = None
    message: str = ""
    warnings: List[str] = field(default_factory=list)
    stop_loss_order_id: Optional[str] = None
    take_profit_order_id: Optional[str] = None


class ExchangeService:
    """Interface for exchange service."""
    
    async def get_balance(self, currency: str = None) -> Dict[str, float]:
        """Get account balance."""
        raise NotImplementedError
    
    async def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: Optional[float] = None,
        params: Dict[str, Any] = None
    ) -> Dict[str, Any]:
        """Create an order on the exchange."""
        raise NotImplementedError


class ExecuteTradeUseCase:
    """Use case for executing trades."""
    
    def __init__(
        self,
        trade_repo: TradeRepository,
        position_repo: PositionRepository,
        exchange_service: ExchangeService,
        event_bus: AsyncEventBus,
        transaction_repo: Optional[TransactionRepository] = None,
        balance_repo: Optional[BalanceRepository] = None,
        trading_ledger: Optional[TradingLedger] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize use case.
        
        Args:
            trade_repo: Trade repository
            position_repo: Position repository
            exchange_service: Exchange service for order execution
            event_bus: Event bus for publishing events
            transaction_repo: Optional transaction repository
            balance_repo: Optional balance repository
            trading_ledger: Optional trading ledger for balance management
            logger: Optional logger
        """
        self._trade_repo = trade_repo
        self._position_repo = position_repo
        self._exchange_service = exchange_service
        self._event_bus = event_bus
        self._transaction_repo = transaction_repo
        self._balance_repo = balance_repo
        self._trading_ledger = trading_ledger
        self._logger = logger or StructuredLogger(__name__)
    
    async def execute(self, request: TradeExecutionRequest) -> TradeExecutionResult:
        """Execute a trade.
        
        Args:
            request: Trade execution request
            
        Returns:
            Trade execution result
        """
        with LogContext(
            pair=str(request.pair),
            side=request.side.value,
            quantity=float(request.quantity.value),
            order_type=request.order_type.value
        ):
            try:
                # Validate balance with timeout (non-blocking)
                await self._validate_balance(request)
                
                # Create trade entity
                trade = self._create_trade(request)
                
                # Execute on exchange IMMEDIATELY - don't wait for database saves
                result = await self._execute_on_exchange(trade, request)
                
                # Only do post-execution cleanup if successful
                if result.status == ExecutionStatus.SUCCESS:
                    try:
                        # Save trade to database (don't block execution on failure)
                        await self._trade_repo.save(trade)
                    except Exception as e:
                        self._logger.warning(f"Failed to save trade to database: {e}")
                    
                    try:
                        # Update position (don't block execution on failure)
                        await self._update_position(trade, result)
                    except Exception as e:
                        self._logger.warning(f"Failed to update position: {e}")
                    
                    try:
                        # Create transactions (don't block execution on failure)
                        if self._transaction_repo and result.executed_price:
                            await self._create_transactions_for_trade(request, result)
                    except Exception as e:
                        self._logger.warning(f"Failed to create transactions: {e}")
                    
                    try:
                        # Publish events (don't block execution on failure)
                        await self._publish_events(trade, result)
                    except Exception as e:
                        self._logger.warning(f"Failed to publish events: {e}")
                
                return result
                
            except ExecutionError as e:
                self._logger.error(f"Trade execution failed: {e}")
                raise
            except Exception as e:
                self._logger.error(f"Unexpected error during trade execution: {e}")
                return TradeExecutionResult(
                    status=ExecutionStatus.FAILED,
                    message=str(e)
                )
    
    async def _validate_balance(self, request: TradeExecutionRequest) -> None:
        """Validate sufficient balance for trade - simplified, non-blocking."""
        try:
            # Get current balances with short timeout
            import asyncio
            balances = await asyncio.wait_for(
                self._exchange_service.get_balance(),
                timeout=5.0
            )
            
            if request.side == OrderSide.BUY:
                # Need quote currency for buying
                quote_currency = request.pair.quote
                available = balances.get(quote_currency, 0.0)
                
                if available <= 0:
                    raise ExecutionError(
                        f"Insufficient {quote_currency} balance: ${available:.2f}"
                    )
            else:  # SELL
                # Need base currency for selling
                base_currency = request.pair.base
                available = balances.get(base_currency, 0.0)
                required = float(request.quantity.value)
                
                if available < required:
                    raise ExecutionError(
                        f"Insufficient {base_currency} balance. Available: {available:.6f}, Required: {required:.6f}"
                    )
        except asyncio.TimeoutError:
            # If balance check times out, log warning but proceed
            # Exchange will reject if insufficient balance
            self._logger.warning(
                f"Balance check timed out for {request.pair}, proceeding with execution"
            )
        except ExecutionError:
            # Re-raise execution errors
            raise
        except Exception as e:
            # Log other errors but don't block execution
            self._logger.warning(
                f"Balance validation failed for {request.pair}: {e}, proceeding with execution"
            )
    
    def _create_trade(self, request: TradeExecutionRequest) -> Trade:
        """Create trade entity from request."""
        # Map OrderSide to TradeSide
        trade_side = TradeSide.BUY if request.side == OrderSide.BUY else TradeSide.SELL
        
        # Create appropriate trade type
        if request.order_type == OrderType.MARKET:
            if trade_side == TradeSide.BUY:
                return Trade.create_market_buy(
                    request.pair,
                    request.quantity,
                    Price(0),  # Will be updated with actual execution price
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit
                )
            else:
                return Trade.create_market_sell(
                    request.pair,
                    request.quantity,
                    Price(0),  # Will be updated with actual execution price
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit
                )
        else:  # LIMIT
            if trade_side == TradeSide.BUY:
                return Trade.create_limit_buy(
                    request.pair,
                    request.quantity,
                    request.limit_price,
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit
                )
            else:
                return Trade.create_limit_sell(
                    request.pair,
                    request.quantity,
                    request.limit_price,
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit
                )
    
    async def _execute_on_exchange(
        self,
        trade: Trade,
        request: TradeExecutionRequest
    ) -> TradeExecutionResult:
        """Execute trade on exchange."""
        try:
            # Prepare order parameters
            params = {}
            if request.stop_price:
                params['stopPrice'] = float(request.stop_price.value)
            
            # Execute order
            order_response = await self._exchange_service.create_order(
                symbol=f"{trade.pair.base}/{trade.pair.quote}",
                type=trade.order_type.value.lower(),
                side=trade.side.value.lower(),
                amount=float(trade.quantity.value),
                price=float(trade.price.value) if trade.order_type == OrderType.LIMIT else None,
                params=params
            )
            
            # Parse response
            order_id = order_response.get('id', 'unknown')
            status = order_response.get('status', 'unknown')
            filled = order_response.get('filled', 0)
            average_price = order_response.get('average', 0)
            cost = order_response.get('cost', 0)
            fee_info = order_response.get('fee', {})
            
            # Determine execution status
            if status == 'closed':
                exec_status = ExecutionStatus.SUCCESS
                message = "Order executed successfully"
            elif status == 'open' and filled > 0:
                exec_status = ExecutionStatus.PARTIAL
                message = f"Order partially filled: {filled}/{float(trade.quantity.value)}"
            elif status == 'open':
                exec_status = ExecutionStatus.PENDING
                message = "Limit order placed, waiting for execution"
            else:
                exec_status = ExecutionStatus.FAILED
                message = f"Order failed with status: {status}"
            
            # Calculate fees
            fees = Money(
                float(fee_info.get('cost', 0)),
                fee_info.get('currency', trade.pair.quote)
            )
            
            # Calculate total cost
            total_cost = Money(float(cost) + float(fees.amount), trade.pair.quote)
            
            # Update trade entity if executed
            if exec_status == ExecutionStatus.SUCCESS and average_price > 0:
                trade.execute(Price(average_price))
                await self._trade_repo.update(trade)
            
            return TradeExecutionResult(
                status=exec_status,
                trade_id=trade.id,
                exchange_order_id=order_id,
                executed_price=Price(average_price) if average_price > 0 else None,
                executed_quantity=Quantity(filled) if filled > 0 else None,
                fees=fees,
                total_cost=total_cost,
                execution_time=datetime.now(),
                message=message
            )
            
        except Exception as e:
            self._logger.error(f"Exchange order failed: {e}")
            
            # Update trade as failed
            trade.status = TradeStatus.FAILED
            await self._trade_repo.update(trade)
            
            return TradeExecutionResult(
                status=ExecutionStatus.FAILED,
                trade_id=trade.id,
                message=str(e)
            )
    
    async def _update_position(self, trade: Trade, result: TradeExecutionResult) -> None:
        """Update position based on trade execution."""
        if result.status != ExecutionStatus.SUCCESS:
            return
        
        # Find existing position
        asset = trade.pair.base
        position = await self._position_repo.find_by_asset(asset)
        
        if trade.side == TradeSide.BUY:
            if position is None:
                # Create new position - ensure executed_price is not None
                if result.executed_price is None:
                    self._logger.error(
                        f"Cannot create position: executed_price is None for {asset}. "
                        f"Trade execution may have failed."
                    )
                    return  # Cannot create position without executed price
                
                # Create new position
                position = Position(
                    asset=asset,
                    quantity=trade.quantity,
                    entry_price=result.executed_price,
                    stop_loss=trade.stop_loss,  # Set stop loss from trade
                    take_profit=trade.take_profit  # Set take profit from trade
                )
                
                # Publish position opened event
                await self._event_bus.publish(
                    PositionOpenedEvent(
                        asset=asset,
                        quantity=trade.quantity,
                        entry_price=result.executed_price
                    )
                )
            else:
                # Update existing position - ensure executed_price is not None
                if result.executed_price is None:
                    self._logger.error(
                        f"Cannot update position: executed_price is None for {asset}. "
                        f"Trade execution may have failed."
                    )
                    return  # Cannot update position without executed price
                
                # Calculate new average price
                total_cost = (
                    float(position.quantity.value) * float(position.entry_price.value) +
                    float(trade.quantity.value) * float(result.executed_price.value)
                )
                new_quantity = float(position.quantity.value) + float(trade.quantity.value)
                new_avg_price = total_cost / new_quantity
                
                position.quantity = Quantity(new_quantity)
                position.entry_price = Price(new_avg_price)
                
                # Update stop loss and take profit if provided (use tighter values)
                if trade.stop_loss:
                    if position.stop_loss is None or trade.stop_loss.value > position.stop_loss.value:
                        position.stop_loss = trade.stop_loss
                if trade.take_profit:
                    if position.take_profit is None or trade.take_profit.value < position.take_profit.value:
                        position.take_profit = trade.take_profit
        
        else:  # SELL
            # If no position in database, create a placeholder from exchange balance
            # This allows selling assets that exist on exchange but not in local DB
            if position is None:
                self._logger.info(
                    f"No position in database for {asset}, will close position based on exchange balance"
                )
                # Create minimal position to track the close
                # Entry price will be set to executed price (no P&L calculation)
                position = Position(
                    asset=asset,
                    quantity=trade.quantity,
                    entry_price=result.executed_price if result.executed_price else trade.price,
                    stop_loss=None,
                    take_profit=None
                )
            
            # Reduce position
            new_quantity = float(position.quantity.value) - float(trade.quantity.value)
            
            if new_quantity <= 0:
                # Calculate P&L with defensive checks BEFORE closing position
                # Extract executed price value safely
                if result.executed_price is None:
                    self._logger.error(
                        f"Cannot close position: executed_price is None for {asset}. "
                        f"Using position entry price as fallback."
                    )
                    # Use position entry price as fallback for closing
                    if position.entry_price and hasattr(position.entry_price, 'value'):
                        executed_price_value = float(position.entry_price.value)
                        exit_price = position.entry_price  # Use entry price as exit price fallback
                    elif position.entry_price:
                        executed_price_value = float(position.entry_price)
                        exit_price = Price(executed_price_value)
                    else:
                        self._logger.error(
                            f"Cannot close position: both executed_price and entry_price are None for {asset}"
                        )
                        # Emergency fallback: use trade price
                        executed_price_value = float(trade.price.value) if trade.price else 0.0
                        exit_price = Price(executed_price_value) if executed_price_value > 0 else Price(0.01)
                else:
                    # Handle both Price object and float (defensive)
                    if hasattr(result.executed_price, 'value'):
                        executed_price_value = float(result.executed_price.value)
                        exit_price = result.executed_price
                    else:
                        executed_price_value = float(result.executed_price)
                        exit_price = Price(executed_price_value)
                
                # Extract entry price value safely
                if position.entry_price is None:
                    self._logger.error(
                        f"Cannot calculate P&L: position entry_price is None for {asset}"
                    )
                    entry_price_value = executed_price_value  # Use executed price as fallback
                else:
                    # Handle both Price object and float (defensive)
                    if hasattr(position.entry_price, 'value'):
                        entry_price_value = float(position.entry_price.value)
                    else:
                        entry_price_value = float(position.entry_price)
                
                # Close position with validated exit price
                position.close(exit_price)
                
                # Calculate P&L (position.close() already calculates this, but we recalculate with fees)
                # Handle fees safely - fees might be None, Money object, or float
                fees_value = 0.0
                if result.fees:
                    if hasattr(result.fees, 'amount'):
                        fees_value = float(result.fees.amount)
                    elif isinstance(result.fees, (int, float)):
                        fees_value = float(result.fees)
                    else:
                        # Unexpected type, log warning and skip fees
                        self._logger.warning(f"Unexpected fees type: {type(result.fees)}, skipping fees in P&L calculation")
                
                pnl = (
                    (executed_price_value - entry_price_value) *
                    float(trade.quantity.value) -
                    fees_value
                )
                # Override the P&L calculated by close() to include fees
                position.realized_pnl = Money(pnl, trade.pair.quote)
            else:
                # Partial sell
                position.quantity = Quantity(new_quantity)
        
        # Save updated position
        await self._position_repo.save(position)
    
    async def _handle_risk_orders(
        self,
        request: TradeExecutionRequest,
        result: TradeExecutionResult
    ) -> None:
        """Create stop loss and take profit orders."""
        if not request.stop_loss and not request.take_profit:
            return
        
        try:
            # Create stop loss order
            if request.stop_loss:
                sl_side = "sell" if request.side == OrderSide.BUY else "buy"
                sl_response = await self._exchange_service.create_order(
                    symbol=f"{request.pair.base}/{request.pair.quote}",
                    type="stop_loss",
                    side=sl_side,
                    amount=float(request.quantity.value),
                    price=None,
                    params={
                        "stopPrice": float(request.stop_loss.value),
                        "reduceOnly": True
                    }
                )
                result.stop_loss_order_id = sl_response.get('id')
            
            # Create take profit order
            if request.take_profit:
                tp_side = "sell" if request.side == OrderSide.BUY else "buy"
                tp_response = await self._exchange_service.create_order(
                    symbol=f"{request.pair.base}/{request.pair.quote}",
                    type="take_profit",
                    side=tp_side,
                    amount=float(request.quantity.value),
                    price=float(request.take_profit.value),
                    params={
                        "reduceOnly": True
                    }
                )
                result.take_profit_order_id = tp_response.get('id')
                
        except Exception as e:
            self._logger.warning(f"Failed to create risk orders: {e}")
            result.warnings.append(f"Risk orders failed: {e}")
    
    async def _create_transactions_for_trade(
        self, 
        request: TradeExecutionRequest, 
        result: TradeExecutionResult
    ) -> None:
        """Create transactions for a successful trade using the unified method.
        
        Args:
            request: Original trade request
            result: Trade execution result
        """
        try:
            trade_id = result.exchange_order_id or "unknown"
            base_asset = request.pair.base
            quote_asset = request.pair.quote
            quantity = request.quantity.value
            # Handle both Price object and float (defensive)
            if hasattr(result.executed_price, 'value'):
                executed_price = result.executed_price.value
            else:
                executed_price = float(result.executed_price)
            is_buy = request.side.value == 'BUY'
            
            # Create base asset transaction using unified method
            base_transactions = Transaction.create_trade_transaction(
                currency=base_asset,
                amount=quantity,
                is_buy=is_buy,
                trade_id=trade_id,
                description=f"{'Buy' if is_buy else 'Sell'} {quantity} {base_asset}"
            )
            
            # Create quote asset transaction using unified method
            total_cost = quantity * executed_price
            quote_transactions = Transaction.create_trade_transaction(
                currency=quote_asset,
                amount=total_cost,
                is_buy=not is_buy,  # Opposite of base asset side for quote currency
                trade_id=trade_id,
                description=f"{'Payment for' if is_buy else 'Proceeds from'} {quantity} {base_asset}"
            )
            
            # Add trade metadata
            all_transactions = base_transactions + quote_transactions
            for tx in all_transactions:
                tx.metadata = {
                    'trade_id': trade_id, 
                    'pair': f"{base_asset}/{quote_asset}",
                    'executed_price': str(executed_price)
                }
            
            # Save all transactions
            for tx in all_transactions:
                await self._transaction_repo.save(tx)
                
                # Apply to trading ledger for balance tracking if available
                if self._trading_ledger:
                    self._trading_ledger.apply_transaction(tx)
                    
            self._logger.debug(f"Created {len(all_transactions)} transactions for trade {trade_id}")
            
        except Exception as e:
            self._logger.error(f"Failed to create transactions for trade: {e}")
            # Don't raise - trade was successful, transaction creation is supplementary
    
    async def _publish_events(self, trade: Trade, result: TradeExecutionResult) -> None:
        """Publish trade execution events."""
        if result.status == ExecutionStatus.SUCCESS:
            # Publish trade executed event
            await self._event_bus.publish(
                TradeExecutedEvent(
                    trade_id=trade.id,
                    executed_price=result.executed_price,
                    executed_at=result.execution_time
                )
            )