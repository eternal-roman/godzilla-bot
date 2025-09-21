"""Advanced order configuration models for professional trading."""

from typing import Optional, Dict, Any
from datetime import datetime, timedelta
from decimal import Decimal
from dataclasses import dataclass
from pydantic import BaseModel, Field, field_validator, ConfigDict

from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.enums import OrderType, OrderSide, TimeInForce, OrderPriority
from godzillabot.infrastructure.logging import StructuredLogger


class AdvancedOrderConfig(BaseModel):
    """Advanced order configuration with comprehensive parameters."""
    
    # Basic order information
    pair: TradingPair
    side: OrderSide
    order_type: OrderType
    quantity: Decimal = Field(gt=0, description="Order quantity")
    
    # Price parameters
    price: Optional[Decimal] = Field(None, gt=0, description="Limit price")
    price2: Optional[Decimal] = Field(None, gt=0, description="Stop price for stop orders")
    trigger_price: Optional[Decimal] = Field(None, gt=0, description="Trigger price")
    
    # Advanced parameters
    time_in_force: TimeInForce = TimeInForce.GTC
    priority: OrderPriority = OrderPriority.NORMAL
    leverage: Optional[str] = Field(None, description="Leverage (if applicable)")
    
    # Risk management
    stop_loss: Optional[Decimal] = Field(None, gt=0, description="Stop loss price")
    take_profit: Optional[Decimal] = Field(None, gt=0, description="Take profit price")
    trailing_stop_distance: Optional[Decimal] = Field(None, gt=0, description="Trailing stop distance")
    
    # Execution parameters
    iceberg_quantity: Optional[Decimal] = Field(None, gt=0, description="Iceberg order quantity")
    reduce_only: bool = Field(False, description="Reduce only order")
    post_only: bool = Field(False, description="Post only (maker) order")
    
    # Timing
    good_till_date: Optional[datetime] = Field(None, description="Good till date (for GTD orders)")
    execution_delay: Optional[int] = Field(None, ge=0, description="Execution delay in seconds")
    
    # Metadata
    client_order_id: Optional[str] = Field(None, description="Client-side order ID")
    tags: Dict[str, str] = Field(default_factory=dict, description="Order tags for tracking")
    notes: Optional[str] = Field(None, description="Order notes")
    
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    @field_validator('price2')
    @classmethod
    def validate_price2(cls, v, info):
        """Validate price2 based on order type and side."""
        values = info.data if hasattr(info, 'data') else {}
        if 'order_type' in values and 'price' in values and v is not None:
            order_type = values['order_type']
            price = values['price']
            side = values.get('side')
            
            if order_type in [OrderType.STOP_LOSS, OrderType.STOP_LOSS_LIMIT]:
                if side == OrderSide.BUY and v <= price:
                    raise ValueError("Stop loss price2 must be above limit price for BUY orders")
                elif side == OrderSide.SELL and v >= price:
                    raise ValueError("Stop loss price2 must be below limit price for SELL orders")
            
            elif order_type in [OrderType.TAKE_PROFIT, OrderType.TAKE_PROFIT_LIMIT]:
                if side == OrderSide.BUY and v <= price:
                    raise ValueError("Take profit price2 must be above limit price for BUY orders")
                elif side == OrderSide.SELL and v >= price:
                    raise ValueError("Take profit price2 must be below limit price for SELL orders")
        
        return v
    
    @field_validator('stop_loss')
    @classmethod
    def validate_stop_loss(cls, v, info):
        """Validate stop loss price."""
        values = info.data if hasattr(info, 'data') else {}
        if v is not None and 'price' in values and values['price']:
            side = values.get('side')
            price = values['price']
            
            if side == OrderSide.BUY and v >= price:
                raise ValueError("Stop loss must be below entry price for BUY orders")
            elif side == OrderSide.SELL and v <= price:
                raise ValueError("Stop loss must be above entry price for SELL orders")
        
        return v
    
    @field_validator('take_profit')
    @classmethod
    def validate_take_profit(cls, v, info):
        """Validate take profit price."""
        values = info.data if hasattr(info, 'data') else {}
        if v is not None and 'price' in values and values['price']:
            side = values.get('side')
            price = values['price']
            
            if side == OrderSide.BUY and v <= price:
                raise ValueError("Take profit must be above entry price for BUY orders")
            elif side == OrderSide.SELL and v >= price:
                raise ValueError("Take profit must be below entry price for SELL orders")
        
        return v
    
    def to_kraken_params(self) -> Dict[str, Any]:
        """Convert to Kraken-specific order parameters."""
        params = {
            'ordertype': self._get_kraken_order_type(),
            'type': self.side.value.lower(),
            'volume': str(self.quantity),
            'timeInForce': self._get_kraken_time_in_force()
        }
        
        # Add price parameters
        if self.price is not None:
            params['price'] = str(self.price)
        
        if self.price2 is not None:
            params['price2'] = str(self.price2)
        
        # Add conditional parameters
        if self.leverage:
            params['leverage'] = self.leverage
        
        if self.stop_loss:
            params['close[ordertype]'] = 'stop-loss'
            params['close[price]'] = str(self.stop_loss)
        
        if self.take_profit:
            if 'close[ordertype]' not in params:
                params['close[ordertype]'] = 'take-profit'
                params['close[price]'] = str(self.take_profit)
            else:
                # Multiple close orders
                params['close[ordertype2]'] = 'take-profit'
                params['close[price2]'] = str(self.take_profit)
        
        if self.iceberg_quantity:
            params['displayvol'] = str(self.iceberg_quantity)
        
        if self.post_only:
            params['post'] = 'true'
        
        if self.reduce_only:
            params['reduce'] = 'true'
        
        if self.good_till_date:
            params['expiretm'] = str(int(self.good_till_date.timestamp()))
        
        # Client order ID
        if self.client_order_id:
            params['userref'] = self.client_order_id[:8]  # Kraken limit
        
        return params
    
    def _get_kraken_order_type(self) -> str:
        """Get Kraken-specific order type string."""
        type_mapping = {
            OrderType.MARKET: 'market',
            OrderType.LIMIT: 'limit',
            OrderType.STOP_LOSS: 'stop-loss',
            OrderType.TAKE_PROFIT: 'take-profit',
            OrderType.STOP_LOSS_LIMIT: 'stop-loss-limit',
            OrderType.TAKE_PROFIT_LIMIT: 'take-profit-limit',
            OrderType.TRAILING_STOP: 'trailing-stop',
            OrderType.ICEBERG: 'limit'  # Iceberg uses limit with displayvol
        }
        return type_mapping.get(self.order_type, 'market')
    
    def _get_kraken_time_in_force(self) -> str:
        """Get Kraken-specific time in force."""
        tif_mapping = {
            TimeInForce.GTC: 'GTC',
            TimeInForce.IOC: 'IOC', 
            TimeInForce.FOK: 'FOK',
            TimeInForce.GTD: 'GTD'
        }
        return tif_mapping.get(self.time_in_force, 'GTC')
    
    def calculate_estimated_cost(self, include_fees: bool = True, fee_rate: Decimal = Decimal('0.0026')) -> Decimal:
        """Calculate estimated order cost.
        
        Args:
            include_fees: Whether to include trading fees
            fee_rate: Fee rate to use for calculation
            
        Returns:
            Estimated cost in quote currency
        """
        if self.side == OrderSide.BUY:
            base_cost = self.quantity * (self.price or Decimal('0'))
            if include_fees:
                return base_cost * (Decimal('1') + fee_rate)
            return base_cost
        else:
            # For sell orders, cost is the quantity being sold
            return self.quantity
    
    def get_order_summary(self) -> Dict[str, Any]:
        """Get human-readable order summary."""
        summary = {
            'type': f"{self.side.value} {self.order_type.value}",
            'pair': str(self.pair),
            'quantity': float(self.quantity),
            'estimated_value': float(self.quantity * (self.price or Decimal('0')))
        }
        
        if self.price:
            summary['price'] = float(self.price)
        
        if self.stop_loss:
            summary['stop_loss'] = float(self.stop_loss)
        
        if self.take_profit:
            summary['take_profit'] = float(self.take_profit)
        
        if self.trailing_stop_distance:
            summary['trailing_stop'] = float(self.trailing_stop_distance)
        
        return summary


@dataclass
class OrderValidationResult:
    """Result of order validation."""
    is_valid: bool
    errors: list[str]
    warnings: list[str]
    suggested_corrections: Dict[str, Any]
    
    def has_errors(self) -> bool:
        """Check if validation has errors."""
        return len(self.errors) > 0
    
    def has_warnings(self) -> bool:
        """Check if validation has warnings."""
        return len(self.warnings) > 0


class AdvancedOrderValidator:
    """Validator for advanced order configurations."""
    
    def __init__(self, logger: Optional[StructuredLogger] = None):
        """Initialize order validator.
        
        Args:
            logger: Optional logger
        """
        self._logger = logger or StructuredLogger(__name__)
    
    def validate_order(
        self,
        order_config: AdvancedOrderConfig,
        current_balance: Dict[str, Decimal],
        current_market_price: Optional[Decimal] = None
    ) -> OrderValidationResult:
        """Validate advanced order configuration.
        
        Args:
            order_config: Order configuration to validate
            current_balance: Current account balances
            current_market_price: Current market price for price validation
            
        Returns:
            Validation result with errors and suggestions
        """
        errors = []
        warnings = []
        suggestions = {}
        
        # Basic quantity validation
        if order_config.quantity <= 0:
            errors.append("Order quantity must be positive")
        
        # Balance validation
        balance_error = self._validate_balance(order_config, current_balance)
        if balance_error:
            errors.append(balance_error)
        
        # Price validation
        price_errors, price_warnings = self._validate_prices(order_config, current_market_price)
        errors.extend(price_errors)
        warnings.extend(price_warnings)
        
        # Risk validation
        risk_warnings = self._validate_risk_parameters(order_config)
        warnings.extend(risk_warnings)
        
        # Order type specific validation
        type_errors = self._validate_order_type_specific(order_config)
        errors.extend(type_errors)
        
        return OrderValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            suggested_corrections=suggestions
        )
    
    def _validate_balance(
        self,
        order_config: AdvancedOrderConfig,
        balances: Dict[str, Decimal]
    ) -> Optional[str]:
        """Validate sufficient balance for order."""
        if order_config.side == OrderSide.BUY:
            quote_currency = order_config.pair.quote
            available = balances.get(quote_currency, Decimal('0'))
            required = order_config.calculate_estimated_cost()
            
            if available < required:
                return f"Insufficient {quote_currency} balance: {available} < {required}"
        
        else:  # SELL
            base_currency = order_config.pair.base
            available = balances.get(base_currency, Decimal('0'))
            required = order_config.quantity
            
            if available < required:
                return f"Insufficient {base_currency} balance: {available} < {required}"
        
        return None
    
    def _validate_prices(
        self,
        order_config: AdvancedOrderConfig,
        current_price: Optional[Decimal]
    ) -> tuple[list[str], list[str]]:
        """Validate price parameters."""
        errors = []
        warnings = []
        
        if current_price and order_config.price:
            price_diff_pct = abs(order_config.price - current_price) / current_price * 100
            
            if price_diff_pct > 10:  # More than 10% from market
                warnings.append(f"Order price {price_diff_pct:.1f}% from market price")
            
            if order_config.order_type == OrderType.MARKET and order_config.price:
                warnings.append("Market orders typically don't need price specification")
        
        # Validate stop loss and take profit relationships
        if order_config.stop_loss and order_config.take_profit:
            if order_config.side == OrderSide.BUY:
                if order_config.stop_loss >= order_config.take_profit:
                    errors.append("Stop loss must be below take profit for BUY orders")
            else:
                if order_config.stop_loss <= order_config.take_profit:
                    errors.append("Stop loss must be above take profit for SELL orders")
        
        return errors, warnings
    
    def _validate_risk_parameters(self, order_config: AdvancedOrderConfig) -> list[str]:
        """Validate risk management parameters."""
        warnings = []
        
        if order_config.order_type in [OrderType.MARKET, OrderType.LIMIT]:
            if not order_config.stop_loss:
                warnings.append("No stop loss specified - consider adding risk management")
        
        if order_config.trailing_stop_distance:
            if order_config.trailing_stop_distance > order_config.price * Decimal('0.1'):
                warnings.append("Trailing stop distance seems large (>10% of price)")
        
        return warnings
    
    def _validate_order_type_specific(self, order_config: AdvancedOrderConfig) -> list[str]:
        """Validate order type specific requirements."""
        errors = []
        
        if order_config.order_type == OrderType.LIMIT and not order_config.price:
            errors.append("Limit orders require price specification")
        
        if order_config.order_type in [OrderType.STOP_LOSS, OrderType.STOP_LOSS_LIMIT]:
            if not order_config.price2:
                errors.append("Stop loss orders require price2 (trigger price)")
        
        if order_config.order_type in [OrderType.TAKE_PROFIT, OrderType.TAKE_PROFIT_LIMIT]:
            if not order_config.price2:
                errors.append("Take profit orders require price2 (trigger price)")
        
        if order_config.order_type == OrderType.ICEBERG:
            if not order_config.iceberg_quantity:
                errors.append("Iceberg orders require iceberg_quantity specification")
            elif order_config.iceberg_quantity >= order_config.quantity:
                errors.append("Iceberg quantity must be less than total quantity")
        
        if order_config.time_in_force == TimeInForce.GTD and not order_config.good_till_date:
            errors.append("GTD orders require good_till_date specification")
        
        return errors


@dataclass 
class OrderExecutionResult:
    """Result of order execution."""
    success: bool
    order_id: Optional[str] = None
    executed_price: Optional[Price] = None
    executed_quantity: Optional[Quantity] = None
    fees: Optional[Decimal] = None
    error_message: Optional[str] = None
    exchange_response: Optional[Dict[str, Any]] = None
    execution_time_ms: Optional[float] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging."""
        return {
            'success': self.success,
            'order_id': self.order_id,
            'executed_price': float(self.executed_price.value) if self.executed_price else None,
            'executed_quantity': float(self.executed_quantity.value) if self.executed_quantity else None,
            'fees': float(self.fees) if self.fees else None,
            'error_message': self.error_message,
            'execution_time_ms': self.execution_time_ms
        }
