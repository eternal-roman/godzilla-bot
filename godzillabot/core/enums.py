"""Core enumerations used throughout the application."""

from enum import Enum


class OrderType(Enum):
    """Order type enumeration."""
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_LOSS = "STOP-LOSS"
    TAKE_PROFIT = "TAKE-PROFIT"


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
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class ExecutionStatus(Enum):
    """Trade execution status."""
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PENDING = "PENDING"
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
