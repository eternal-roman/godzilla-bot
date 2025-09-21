"""Advanced trading service with comprehensive order management."""

from typing import Dict, Any, Optional, List, Callable, Awaitable
from datetime import datetime
from decimal import Decimal
import time

from godzillabot.core.models.advanced_order import (
    AdvancedOrderConfig,
    AdvancedOrderValidator,
    OrderExecutionResult,
    OrderValidationResult
)
from godzillabot.core.value_objects import Price, Quantity, TradingPair
from godzillabot.core.services.fee_calculator import KrakenFeeService, FeeCalculationResult
from godzillabot.shared.trading_constants import TradingConstants
from godzillabot.infrastructure.logging import StructuredLogger, DualLoggingAdapter
from godzillabot.shared.constants import Colors


class AdvancedTradingService:
    """Advanced trading service with comprehensive order management."""
    
    def __init__(
        self,
        exchange_adapter,  # Exchange adapter for order execution
        fee_service: KrakenFeeService,
        trading_constants: TradingConstants,
        get_balance_fn: Callable[[], Awaitable[Dict[str, float]]],
        get_market_data_fn: Callable[[TradingPair], Awaitable[Any]],
        dual_logger: Optional[DualLoggingAdapter] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize advanced trading service.
        
        Args:
            exchange_adapter: Exchange adapter for order execution
            fee_service: Fee calculation service
            trading_constants: Centralized trading constants
            get_balance_fn: Function to get account balances
            get_market_data_fn: Function to get market data
            dual_logger: Optional dual logging adapter
            logger: Optional structured logger
        """
        self._exchange = exchange_adapter
        self._fee_service = fee_service
        self._constants = trading_constants
        self._get_balance = get_balance_fn
        self._get_market_data = get_market_data_fn
        self._dual_logger = dual_logger
        self._logger = logger or StructuredLogger(__name__)
        
        # Initialize validator
        self._validator = AdvancedOrderValidator(logger)
        
        # Order tracking
        self._pending_orders: Dict[str, AdvancedOrderConfig] = {}
        self._executed_orders: List[OrderExecutionResult] = []
        
        self._logger.info("Advanced trading service initialized with comprehensive order management")
    
    async def place_advanced_order(
        self,
        order_config: AdvancedOrderConfig,
        dry_run: bool = False
    ) -> OrderExecutionResult:
        """Place an advanced order with comprehensive validation and execution.
        
        Args:
            order_config: Advanced order configuration
            dry_run: Whether to validate only (no actual execution)
            
        Returns:
            Order execution result
        """
        start_time = time.time()
        
        try:
            # Pre-execution validation
            validation_result = await self._validate_order_comprehensive(order_config)
            
            if not validation_result.is_valid:
                error_msg = f"Order validation failed: {', '.join(validation_result.errors)}"
                self._log_order_failure(order_config, error_msg)
                
                return OrderExecutionResult(
                    success=False,
                    error_message=error_msg,
                    execution_time_ms=(time.time() - start_time) * 1000
                )
            
            # Log validation warnings
            if validation_result.has_warnings():
                for warning in validation_result.warnings:
                    self._logger.warning(f"Order warning: {warning}")
            
            # Balance validation with live prices
            balance_check = await self._validate_balance_with_live_prices(order_config)
            if not balance_check['is_valid']:
                error_msg = f"Balance validation failed: {balance_check['reason']}"
                self._log_order_failure(order_config, error_msg)
                
                return OrderExecutionResult(
                    success=False,
                    error_message=error_msg,
                    execution_time_ms=(time.time() - start_time) * 1000
                )
            
            # Fee analysis
            fee_analysis = await self._analyze_order_fees(order_config)
            
            # Log order details with visual formatting
            self._log_order_placement(order_config, fee_analysis, dry_run)
            
            if dry_run:
                return OrderExecutionResult(
                    success=True,
                    order_id="DRY_RUN",
                    execution_time_ms=(time.time() - start_time) * 1000
                )
            
            # Execute the order
            result = await self._execute_order(order_config)
            
            # Record execution metrics
            execution_time = (time.time() - start_time) * 1000
            result.execution_time_ms = execution_time
            
            # Store result
            self._executed_orders.append(result)
            
            # Log execution result
            self._log_order_execution(order_config, result)
            
            return result
            
        except Exception as e:
            error_msg = f"Order execution failed: {str(e)}"
            self._log_order_failure(order_config, error_msg)
            
            return OrderExecutionResult(
                success=False,
                error_message=error_msg,
                execution_time_ms=(time.time() - start_time) * 1000
            )
    
    async def _validate_order_comprehensive(
        self,
        order_config: AdvancedOrderConfig
    ) -> OrderValidationResult:
        """Comprehensive order validation."""
        # Get current balances
        balances = await self._get_balance()
        balance_dict = {k: Decimal(str(v)) for k, v in balances.items()}
        
        # Get current market price
        market_data = await self._get_market_data(order_config.pair)
        current_price = Decimal(str(market_data.last.value)) if market_data else None
        
        return self._validator.validate_order(order_config, balance_dict, current_price)
    
    async def _validate_balance_with_live_prices(
        self,
        order_config: AdvancedOrderConfig
    ) -> Dict[str, Any]:
        """Validate balance using live market prices for accurate cost calculation."""
        try:
            # Get live market data
            market_data = await self._get_market_data(order_config.pair)
            if not market_data:
                return {
                    'is_valid': False,
                    'reason': f'No market data available for {order_config.pair}'
                }
            
            # Use live price for cost calculation
            if order_config.side.value == 'BUY':
                # For market buys, use ask price; for limit buys, use specified price
                if order_config.order_type.value == 'MARKET':
                    execution_price = Decimal(str(market_data.ask.value))
                else:
                    execution_price = order_config.price or Decimal(str(market_data.last.value))
                
                cost = order_config.quantity * execution_price
                
                # Add fee buffer
                fee_result = self._fee_service.calculate_two_way_fee_cost(cost)
                total_cost = cost + fee_result.entry_fee.amount
                
                # Check balance
                balances = await self._get_balance()
                available = balances.get(order_config.pair.quote, 0.0)
                
                if available < float(total_cost):
                    return {
                        'is_valid': False,
                        'reason': f'Insufficient {order_config.pair.quote} balance. '
                                f'Required: ${float(total_cost):,.2f}, Available: ${available:,.2f}'
                    }
            
            else:  # SELL
                # Check base currency balance
                balances = await self._get_balance()
                available = balances.get(order_config.pair.base, 0.0)
                required = float(order_config.quantity)
                
                if available < required:
                    return {
                        'is_valid': False,
                        'reason': f'Insufficient {order_config.pair.base} balance. '
                                f'Required: {required}, Available: {available}'
                    }
            
            return {'is_valid': True, 'live_price_used': float(execution_price) if 'execution_price' in locals() else None}
            
        except Exception as e:
            return {
                'is_valid': False,
                'reason': f'Balance validation error: {str(e)}'
            }
    
    async def _analyze_order_fees(self, order_config: AdvancedOrderConfig) -> FeeCalculationResult:
        """Analyze fees for the order."""
        # Estimate order value
        market_data = await self._get_market_data(order_config.pair)
        price = order_config.price or Decimal(str(market_data.last.value))
        order_value_usd = order_config.quantity * price
        
        return self._fee_service.calculate_two_way_fee_cost(order_value_usd)
    
    async def _execute_order(self, order_config: AdvancedOrderConfig) -> OrderExecutionResult:
        """Execute the order on the exchange."""
        try:
            # Convert to exchange-specific parameters
            symbol = str(order_config.pair)
            order_type = order_config.order_type.value.lower().replace('-', '_')
            side = order_config.side.value.lower()
            amount = float(order_config.quantity)
            price = float(order_config.price) if order_config.price else None
            
            # Get Kraken-specific parameters
            params = order_config.to_kraken_params()
            
            # Execute on exchange
            exchange_response = await self._exchange.create_order(
                symbol=symbol,
                type=order_type,
                side=side,
                amount=amount,
                price=price,
                params=params
            )
            
            # Parse response
            if exchange_response.get('status') == 'closed':
                return OrderExecutionResult(
                    success=True,
                    order_id=exchange_response.get('id'),
                    executed_price=Price(exchange_response.get('average', price or 0)),
                    executed_quantity=Quantity(exchange_response.get('filled', amount)),
                    fees=Decimal(str(exchange_response.get('fee', {}).get('cost', 0))),
                    exchange_response=exchange_response
                )
            else:
                # Order pending or partially filled
                return OrderExecutionResult(
                    success=False,
                    order_id=exchange_response.get('id'),
                    error_message=f"Order status: {exchange_response.get('status')}",
                    exchange_response=exchange_response
                )
                
        except Exception as e:
            return OrderExecutionResult(
                success=False,
                error_message=f"Exchange execution failed: {str(e)}"
            )
    
    def _log_order_placement(
        self,
        order_config: AdvancedOrderConfig,
        fee_analysis: FeeCalculationResult,
        dry_run: bool = False
    ) -> None:
        """Log order placement with professional visual formatting."""
        # Determine colors based on side
        side_color = Colors.SUCCESS if order_config.side.value == 'BUY' else Colors.ERROR
        
        # Create order tag with type
        order_tag = f"[{order_config.side.value} | {order_config.order_type.value}]"
        
        if dry_run:
            order_tag = f"[VALIDATE | {order_tag[1:-1]}]"
            side_color = Colors.WARNING
        
        # Log main order info
        price_str = f"@ ${float(order_config.price):,.8f}" if order_config.price else "@ MARKET"
        
        log_message = (
            f"{side_color}{order_tag}{Colors.RESET} "
            f"{float(order_config.quantity):.8f} {order_config.pair} {price_str}"
        )
        
        if self._dual_logger:
            self._dual_logger.console.info(log_message)
        else:
            self._logger.info(log_message)
        
        # Log fee information
        fee_msg = f"  • Estimated fees: ${fee_analysis.total_round_trip_fee.amount:.2f} ({fee_analysis.fee_percentage:.3f}%)"
        
        if self._dual_logger:
            self._dual_logger.console.info(fee_msg)
        else:
            self._logger.info(fee_msg)
        
        # Log risk management
        if order_config.stop_loss or order_config.take_profit:
            risk_parts = []
            if order_config.stop_loss:
                risk_parts.append(f"SL: ${float(order_config.stop_loss):,.4f}")
            if order_config.take_profit:
                risk_parts.append(f"TP: ${float(order_config.take_profit):,.4f}")
            
            risk_msg = f"  • Risk management: {' | '.join(risk_parts)}"
            
            if self._dual_logger:
                self._dual_logger.console.info(risk_msg)
            else:
                self._logger.info(risk_msg)
    
    def _log_order_execution(
        self,
        order_config: AdvancedOrderConfig,
        result: OrderExecutionResult
    ) -> None:
        """Log order execution result."""
        if result.success:
            side_color = Colors.SUCCESS if order_config.side.value == 'BUY' else Colors.ERROR
            
            log_message = (
                f"{side_color}[EXECUTED]{Colors.RESET} "
                f"{order_config.side.value} {float(order_config.quantity):.8f} "
                f"{order_config.pair} @ ${float(result.executed_price.value):,.8f}"
            )
            
            if self._dual_logger:
                self._dual_logger.console.info(log_message)
                
                # Log structured data
                self._dual_logger.structured.info(
                    "Advanced order executed",
                    order_id=result.order_id,
                    pair=str(order_config.pair),
                    side=order_config.side.value,
                    order_type=order_config.order_type.value,
                    quantity=float(order_config.quantity),
                    executed_price=float(result.executed_price.value),
                    fees=float(result.fees) if result.fees else 0.0,
                    execution_time_ms=result.execution_time_ms
                )
            else:
                self._logger.info(log_message)
            
            # Log execution time if fast
            if result.execution_time_ms and result.execution_time_ms < 1000:
                time_msg = f"  • Execution time: {result.execution_time_ms:.0f}ms"
                if self._dual_logger:
                    self._dual_logger.console.info(time_msg)
                else:
                    self._logger.info(time_msg)
        
        else:
            error_msg = (
                f"{Colors.ERROR}[FAILED]{Colors.RESET} "
                f"{order_config.side.value} {order_config.pair} - {result.error_message}"
            )
            
            if self._dual_logger:
                self._dual_logger.console.error(error_msg)
            else:
                self._logger.error(error_msg)
    
    def _log_order_failure(
        self,
        order_config: AdvancedOrderConfig,
        error_message: str
    ) -> None:
        """Log order failure with clear formatting."""
        failure_msg = (
            f"{Colors.ERROR}[ORDER FAILED]{Colors.RESET} "
            f"{order_config.side.value} {order_config.pair} - {error_message}"
        )
        
        if self._dual_logger:
            self._dual_logger.console.error(failure_msg)
        else:
            self._logger.error(failure_msg)
    
    async def calculate_optimal_position_size(
        self,
        pair: TradingPair,
        confidence: float,
        current_portfolio_value: float,
        market_conditions: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Calculate optimal position size using TradingConstants methodology.
        
        Args:
            pair: Trading pair
            confidence: AI confidence level
            current_portfolio_value: Current portfolio value in USD
            market_conditions: Optional market condition data
            
        Returns:
            Position size recommendation with detailed reasoning
        """
        # Get base recommendation from trading constants
        base_recommendation = self._constants.get_position_size_recommendation(
            confidence=confidence,
            asset=pair.base,
            portfolio_value_usd=current_portfolio_value,
            current_allocation_pct=0.0,  # Would need to calculate actual allocation
            market_conditions=market_conditions
        )
        
        # Get current market data for precise calculation
        market_data = await self._get_market_data(pair)
        current_price = float(market_data.last.value)
        
        # Calculate quantity from recommended USD amount
        recommended_quantity = base_recommendation['recommended_size_usd'] / current_price
        
        # Fee impact analysis
        fee_analysis = self._fee_service.calculate_two_way_fee_cost(
            Decimal(str(base_recommendation['recommended_size_usd']))
        )
        
        # Final recommendation
        return {
            'recommended_quantity': recommended_quantity,
            'recommended_value_usd': base_recommendation['recommended_size_usd'],
            'recommended_percentage': base_recommendation['recommended_percentage'],
            'price_used': current_price,
            'confidence_factor': confidence,
            'fee_analysis': fee_analysis.to_dict(),
            'reasoning': base_recommendation['reasoning'],
            'is_viable': fee_analysis.is_viable,
            'market_conditions_applied': market_conditions is not None
        }
    
    async def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """Get status of an existing order.
        
        Args:
            order_id: Order ID to check
            
        Returns:
            Order status information
        """
        try:
            return await self._exchange.get_order_status(order_id)
        except Exception as e:
            self._logger.error(f"Failed to get order status for {order_id}: {e}")
            return {'status': 'error', 'message': str(e)}
    
    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        """Cancel an existing order.
        
        Args:
            order_id: Order ID to cancel
            symbol: Trading symbol
            
        Returns:
            True if cancelled successfully
        """
        try:
            success = await self._exchange.cancel_order(order_id, symbol)
            
            if success:
                cancel_msg = f"{Colors.WARNING}[CANCELLED]{Colors.RESET} Order {order_id[:8]}..."
                if self._dual_logger:
                    self._dual_logger.console.info(cancel_msg)
                else:
                    self._logger.info(cancel_msg)
            
            return success
            
        except Exception as e:
            self._logger.error(f"Failed to cancel order {order_id}: {e}")
            return False
    
    def get_execution_statistics(self) -> Dict[str, Any]:
        """Get order execution statistics."""
        if not self._executed_orders:
            return {
                'total_orders': 0,
                'success_rate': 0.0,
                'average_execution_time': 0.0
            }
        
        total_orders = len(self._executed_orders)
        successful_orders = sum(1 for order in self._executed_orders if order.success)
        success_rate = successful_orders / total_orders * 100
        
        execution_times = [
            order.execution_time_ms for order in self._executed_orders
            if order.execution_time_ms is not None
        ]
        
        avg_execution_time = sum(execution_times) / len(execution_times) if execution_times else 0
        
        return {
            'total_orders': total_orders,
            'successful_orders': successful_orders,
            'failed_orders': total_orders - successful_orders,
            'success_rate': success_rate,
            'average_execution_time_ms': avg_execution_time,
            'fastest_execution_ms': min(execution_times) if execution_times else 0,
            'slowest_execution_ms': max(execution_times) if execution_times else 0
        }
