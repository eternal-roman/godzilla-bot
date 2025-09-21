"""Domain events for the trading system."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from .value_objects import Price, Quantity, Money, TradeId


@dataclass
class DomainEvent:
    """Base class for all domain events."""
    
    occurred_at: datetime = field(default_factory=datetime.now, init=False)


@dataclass
class TradeCreatedEvent(DomainEvent):
    """Event raised when a trade is created."""
    
    trade_id: TradeId
    pair: str
    side: str
    quantity: Quantity
    price: Price
    order_type: str


@dataclass
class TradeExecutedEvent(DomainEvent):
    """Event raised when a trade is executed."""
    
    trade_id: TradeId
    executed_price: Price
    executed_at: datetime


@dataclass
class TradeCancelledEvent(DomainEvent):
    """Event raised when a trade is cancelled."""
    
    trade_id: TradeId
    reason: str
    cancelled_at: datetime


@dataclass
class PositionOpenedEvent(DomainEvent):
    """Event raised when a new position is opened."""
    
    asset: str
    quantity: Quantity
    entry_price: Price


@dataclass
class PositionClosedEvent(DomainEvent):
    """Event raised when a position is closed."""
    
    asset: str
    quantity: Quantity
    entry_price: Price
    exit_price: Price
    realized_pnl: Money


@dataclass
class PositionUpdatedEvent(DomainEvent):
    """Event raised when a position is updated."""
    
    asset: str
    old_quantity: Quantity
    new_quantity: Quantity
    new_avg_price: Price


@dataclass
class MarketDataUpdatedEvent(DomainEvent):
    """Event raised when market data is updated."""
    
    pair: str
    bid: Price
    ask: Price
    last: Price
    volume: Quantity


@dataclass
class RiskLimitViolatedEvent(DomainEvent):
    """Event raised when a risk limit is violated."""
    
    limit_type: str
    current_value: float
    limit_value: float
    message: str


@dataclass
class TradingSignalGeneratedEvent(DomainEvent):
    """Event raised when a trading signal is generated."""
    
    pair: str
    signal_type: str  # BUY, SELL, HOLD
    confidence: float
    reason: str


@dataclass
class SystemErrorEvent(DomainEvent):
    """Event raised when a system error occurs."""
    
    error_type: str
    message: str
    details: Optional[str] = None


@dataclass
class ErrorOccurredEvent(DomainEvent):
    """Event raised when an error occurs."""
    
    error_type: str
    service: str
    message: str
    details: Optional[str] = None


@dataclass
class MarketDataFetchedEvent(DomainEvent):
    """Event raised when market data is fetched."""
    
    pair: str
    last_price: Price
    bid: Price
    ask: Price
    volume: Quantity
    timestamp: datetime


@dataclass  
class BalanceUpdatedEvent(DomainEvent):
    """Event raised when a balance is updated."""
    
    currency: str
    old_balance: "Money"
    new_balance: "Money"
    transaction_id: str
    transaction_type: str


@dataclass
class TransactionCreatedEvent(DomainEvent):
    """Event raised when a transaction is created."""
    
    transaction_id: str
    currency: str
    amount: "Money"
    transaction_type: str
    timestamp: datetime


@dataclass
class BalanceDriftDetectedEvent(DomainEvent):
    """Event raised when balance drift is detected."""
    
    currency: str
    domain_balance: "Money"
    exchange_balance: "Money" 
    drift_percentage: float
    requires_correction: bool