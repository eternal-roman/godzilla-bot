"""Core enumerations used throughout the application."""

from enum import Enum


class OrderType(Enum):
    """Order type enumeration."""
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_LOSS = "STOP_LOSS"
    TAKE_PROFIT = "TAKE_PROFIT"


class OrderSide(Enum):
    """Order side enumeration."""
    BUY = "BUY"
    SELL = "SELL"


class TradeSide(Enum):
    """Trade side enumeration."""
    BUY = "BUY"
    SELL = "SELL"


class TradeStatus(Enum):
    """Trade status enumeration."""
    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class PositionStatus(Enum):
    """Position status enumeration."""
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class ExecutionStatus(Enum):
    """Trade execution status."""
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"


class MarketCondition(Enum):
    """Market condition enumeration."""
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    VOLATILE = "VOLATILE"


class TechnicalSignal(Enum):
    """Technical analysis signal."""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class TradingMode(Enum):
    """Trading mode enumeration."""
    LIVE = "live"
    DRY_RUN = "dry_run"
    BACKTEST = "backtest"


class TradingState(Enum):
    """Trading state enumeration."""
    IDLE = "IDLE"
    FETCHING_MARKET_DATA = "FETCHING_MARKET_DATA"
    ANALYZING_MARKET = "ANALYZING_MARKET"
    REQUESTING_AI_DECISION = "REQUESTING_AI_DECISION"
    EVALUATING_DECISION = "EVALUATING_DECISION"
    EXECUTING_TRADE = "EXECUTING_TRADE"
    MONITORING_POSITIONS = "MONITORING_POSITIONS"
    ERROR = "ERROR"
    SHUTDOWN = "SHUTDOWN"


class AIConfidenceLevel(Enum):
    """AI confidence level enumeration."""
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"