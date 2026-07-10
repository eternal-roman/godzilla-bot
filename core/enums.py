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


TradeSide = OrderSide


class TradeStatus(Enum):
    """Trade status enumeration."""
    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class TradingMode(Enum):
    """Trading mode enumeration."""
    LIVE = "live"
    DRY_RUN = "dry_run"
    BACKTEST = "backtest"
