"""Core domain entities for the trading system."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Dict, List, Optional
from .value_objects import (
    Price,
    Quantity,
    Money,
    TradingPair,
    TradeId,
    Percentage,
)
from .events import (
    DomainEvent,
    TradeCreatedEvent,
    TradeExecutedEvent,
    TradeCancelledEvent,
    PositionOpenedEvent,
    PositionClosedEvent,
    PositionUpdatedEvent,
)
from .enums import TradeSide, TradeStatus, OrderType, PositionStatus, OrderSide



@dataclass
class Trade:
    """Represents a trade order."""
    
    id: TradeId
    pair: TradingPair
    side: TradeSide
    quantity: Quantity
    price: Price
    order_type: OrderType
    status: TradeStatus
    created_at: datetime = field(default_factory=datetime.now)
    executed_at: Optional[datetime] = None
    executed_price: Optional[Price] = None
    stop_loss: Optional[Price] = None
    take_profit: Optional[Price] = None
    cancel_reason: Optional[str] = None
    
    @classmethod
    def create_market_buy(
        cls,
        pair: TradingPair,
        quantity: Quantity,
        price: Price,
        stop_loss: Optional[Price] = None,
        take_profit: Optional[Price] = None
    ) -> 'Trade':
        """Create a market buy order."""
        return cls(
            id=TradeId.generate(),
            pair=pair,
            side=TradeSide.BUY,
            quantity=quantity,
            price=price,
            order_type=OrderType.MARKET,
            status=TradeStatus.PENDING,
            stop_loss=stop_loss,
            take_profit=take_profit
        )
    
    @classmethod
    def create_market_sell(
        cls,
        pair: TradingPair,
        quantity: Quantity,
        price: Price,
        stop_loss: Optional[Price] = None,
        take_profit: Optional[Price] = None
    ) -> 'Trade':
        """Create a market sell order."""
        return cls(
            id=TradeId.generate(),
            pair=pair,
            side=TradeSide.SELL,
            quantity=quantity,
            price=price,
            order_type=OrderType.MARKET,
            status=TradeStatus.PENDING,
            stop_loss=stop_loss,
            take_profit=take_profit
        )
    
    @classmethod
    def create_limit_buy(
        cls,
        pair: TradingPair,
        quantity: Quantity,
        price: Price,
        stop_loss: Optional[Price] = None,
        take_profit: Optional[Price] = None
    ) -> 'Trade':
        """Create a limit buy order."""
        return cls(
            id=TradeId.generate(),
            pair=pair,
            side=TradeSide.BUY,
            quantity=quantity,
            price=price,
            order_type=OrderType.LIMIT,
            status=TradeStatus.PENDING,
            stop_loss=stop_loss,
            take_profit=take_profit
        )
    
    @classmethod
    def create_limit_sell(
        cls,
        pair: TradingPair,
        quantity: Quantity,
        price: Price,
        stop_loss: Optional[Price] = None,
        take_profit: Optional[Price] = None
    ) -> 'Trade':
        """Create a limit sell order."""
        return cls(
            id=TradeId.generate(),
            pair=pair,
            side=TradeSide.SELL,
            quantity=quantity,
            price=price,
            order_type=OrderType.LIMIT,
            status=TradeStatus.PENDING,
            stop_loss=stop_loss,
            take_profit=take_profit
        )
    
    def execute(self, executed_price: Price) -> List[DomainEvent]:
        """Execute the trade."""
        if self.status != TradeStatus.PENDING:
            raise ValueError(f"Cannot execute trade in status {self.status}")
        
        self.status = TradeStatus.EXECUTED
        self.executed_at = datetime.now()
        self.executed_price = executed_price
        
        return [TradeExecutedEvent(
            trade_id=self.id,
            executed_price=executed_price,
            executed_at=self.executed_at
        )]
    
    def cancel(self, reason: str) -> List[DomainEvent]:
        """Cancel the trade."""
        if self.status != TradeStatus.PENDING:
            raise ValueError(f"Cannot cancel trade in status {self.status}")
        
        self.status = TradeStatus.CANCELLED
        self.cancel_reason = reason
        
        return [TradeCancelledEvent(
            trade_id=self.id,
            reason=reason,
            cancelled_at=datetime.now()
        )]
    
    def calculate_value(self) -> Money:
        """Calculate the total value of the trade."""
        amount = self.quantity.value * self.price.value
        return Money(amount, self.pair.quote)


@dataclass
class Position:
    """Represents a trading position."""
    
    asset: str
    quantity: Quantity
    entry_price: Price
    is_closed: bool = False
    exit_price: Optional[Price] = None
    realized_pnl: Optional[Money] = None
    stop_loss: Optional[Price] = None
    take_profit: Optional[Price] = None
    created_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    
    @property
    def cost_basis(self) -> Money:
        """Calculate the cost basis of the position."""
        return Money(self.quantity.value * self.entry_price.value, "USD")
    
    def calculate_unrealized_pnl(self, current_price: Price) -> Money:
        """Calculate unrealized P&L."""
        if self.is_closed:
            return Money(0, "USD")
        
        current_value = self.quantity.value * current_price.value
        cost_basis = self.quantity.value * self.entry_price.value
        pnl = current_value - cost_basis
        
        return Money(pnl, "USD")
    
    def calculate_unrealized_pnl_percentage(self, current_price: Price) -> Percentage:
        """Calculate unrealized P&L percentage."""
        if self.is_closed:
            return Percentage(0)
        
        pnl = self.calculate_unrealized_pnl(current_price)
        cost_basis = self.cost_basis
        
        if cost_basis.amount == 0:
            return Percentage(0)
        
        pnl_pct = (pnl.amount / cost_basis.amount) * 100
        return Percentage(pnl_pct)
    
    @property
    def unrealized_pnl_percentage(self) -> Optional[Percentage]:
        """Get cached unrealized P&L percentage (requires current price to be set)."""
        # This is a property that position monitoring expects to exist
        # It would be set by the monitoring system after calculating with current price
        return getattr(self, '_unrealized_pnl_percentage', None)
    
    @unrealized_pnl_percentage.setter
    def unrealized_pnl_percentage(self, value: Percentage) -> None:
        """Set cached unrealized P&L percentage."""
        self._unrealized_pnl_percentage = value
    
    @property
    def unrealized_pnl(self) -> Optional[Money]:
        """Get cached unrealized P&L (requires current price to be set)."""
        return getattr(self, '_unrealized_pnl', None)
    
    @unrealized_pnl.setter
    def unrealized_pnl(self, value: Money) -> None:
        """Set cached unrealized P&L."""
        self._unrealized_pnl = value
    
    @property
    def current_price(self) -> Optional[Price]:
        """Get cached current market price."""
        return getattr(self, '_current_price', None)
    
    @current_price.setter
    def current_price(self, value: Price) -> None:
        """Set cached current market price."""
        self._current_price = value
    
    @property
    def current_value(self) -> Optional[Money]:
        """Get cached current position value."""
        return getattr(self, '_current_value', None)
    
    @current_value.setter
    def current_value(self, value: Money) -> None:
        """Set cached current position value."""
        self._current_value = value
    
    def calculate_current_value(self, current_price: Price) -> Money:
        """Calculate current position value."""
        return Money(self.quantity.value * current_price.value, "USD")
    
    def update_price(self, current_price: Price) -> None:
        """Update position with current market price (for monitoring)."""
        # This method is used for monitoring positions with current market prices
        # It doesn't change the position itself, just provides current price tracking
        # The actual price updates are handled through P&L calculations
        pass
    
    def add_to_position(self, quantity: Quantity, price: Price) -> List[DomainEvent]:
        """Add to an existing position (average in)."""
        if self.is_closed:
            raise ValueError("Cannot add to a closed position")
        
        # Calculate new average price
        total_cost = self.quantity.value * self.entry_price.value + quantity.value * price.value
        total_quantity = self.quantity.value + quantity.value
        new_avg_price = Price(total_cost / total_quantity)
        
        # Update position
        old_quantity = self.quantity
        self.quantity = Quantity(total_quantity)
        self.entry_price = new_avg_price
        
        return [PositionUpdatedEvent(
            asset=self.asset,
            old_quantity=old_quantity,
            new_quantity=self.quantity,
            new_avg_price=new_avg_price
        )]
    
    def close(self, exit_price: Price) -> List[DomainEvent]:
        """Close the position."""
        if self.is_closed:
            raise ValueError("Position is already closed")
        
        self.is_closed = True
        self.exit_price = exit_price
        
        # Calculate realized P&L
        exit_value = self.quantity.value * exit_price.value
        entry_value = self.quantity.value * self.entry_price.value
        self.realized_pnl = Money(exit_value - entry_value, "USD")
        
        return [PositionClosedEvent(
            asset=self.asset,
            quantity=self.quantity,
            entry_price=self.entry_price,
            exit_price=exit_price,
            realized_pnl=self.realized_pnl
        )]


@dataclass
class Portfolio:
    """Represents a trading portfolio."""
    
    positions: Dict[str, Position] = field(default_factory=dict)
    
    def add_position(self, position: Position) -> List[DomainEvent]:
        """Add a new position to the portfolio."""
        if position.asset in self.positions:
            # Merge with existing position
            existing = self.positions[position.asset]
            return existing.add_to_position(position.quantity, position.entry_price)
        else:
            # New position
            self.positions[position.asset] = position
            return [PositionOpenedEvent(
                asset=position.asset,
                quantity=position.quantity,
                entry_price=position.entry_price
            )]
    
    def get_position(self, asset: str) -> Optional[Position]:
        """Get a specific position."""
        return self.positions.get(asset)
    
    def remove_position(self, asset: str) -> Optional[Position]:
        """Remove a position from the portfolio."""
        return self.positions.pop(asset, None)
    
    def calculate_total_value(self, market_prices: Dict[str, Price]) -> Money:
        """Calculate total portfolio value."""
        total = Decimal(0)
        
        for asset, position in self.positions.items():
            if not position.is_closed and asset in market_prices:
                value = position.calculate_current_value(market_prices[asset])
                total += value.amount
        
        return Money(total, "USD")
    
    def calculate_allocation(self, market_prices: Dict[str, Price]) -> Dict[str, Percentage]:
        """Calculate portfolio allocation percentages."""
        allocations = {}
        total_value = self.calculate_total_value(market_prices)
        
        if total_value.amount == 0:
            return allocations
        
        for asset, position in self.positions.items():
            if not position.is_closed and asset in market_prices:
                position_value = position.calculate_current_value(market_prices[asset])
                allocation_pct = (position_value.amount / total_value.amount) * 100
                allocations[asset] = Percentage(allocation_pct)
        
        return allocations


@dataclass
class MarketData:
    """Represents market data for a trading pair."""
    
    pair: TradingPair
    bid: Price
    ask: Price
    last: Price
    volume: Quantity
    timestamp: datetime
    high_24h: Optional[Price] = None
    low_24h: Optional[Price] = None
    vwap_24h: Optional[Price] = None
    
    def calculate_spread(self) -> Price:
        """Calculate bid-ask spread."""
        return Price(self.ask.value - self.bid.value)
    
    def calculate_spread_percentage(self) -> Percentage:
        """Calculate bid-ask spread as percentage of mid price."""
        spread = self.calculate_spread()
        mid_price = self.calculate_mid_price()
        
        if mid_price.value == 0:
            return Percentage(0)
        
        spread_pct = (spread.value / mid_price.value) * 100
        return Percentage(spread_pct)
    
    def calculate_mid_price(self) -> Price:
        """Calculate mid price between bid and ask."""
        return Price((self.bid.value + self.ask.value) / 2)