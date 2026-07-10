"""Pydantic response models for the dashboard REST API."""

from decimal import Decimal
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class StatusResponse(BaseModel):
    bot_status: str
    mode: str
    cycle_count: int
    ws_connected: bool = Field(
        ...,
        description="Browser connected to dashboard /ws (not Kraken).",
    )
    kraken_market_ws_connected: bool = Field(
        default=False,
        description="Kraken Spot WebSocket ticker/book feed for the bot.",
    )
    trading_halted: bool = Field(
        default=False,
        description="Circuit breaker or emergency stop active.",
    )
    started_at: Optional[str] = None
    uptime_seconds: float = 0.0
    client_count: int = 0


class PositionResponse(BaseModel):
    asset: str
    quantity: float
    current_price: float
    current_value_usd: float
    cost_basis_per_unit: float
    total_invested_usd: float
    pnl_usd: float
    pnl_pct: float
    is_profitable: bool


class PortfolioResponse(BaseModel):
    total_value_usd: float
    cash_usd: float
    invested_usd: float
    unrealized_pnl_usd: float
    unrealized_pnl_pct: float
    is_profitable: bool
    positions: List[PositionResponse]


class TradeResponse(BaseModel):
    id: str
    pair: str
    side: str
    quantity: float
    price: float
    order_type: str
    status: str
    created_at: str
    executed_at: Optional[str] = None
    executed_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    fee_cost: Decimal = Decimal('0')  # fixed to Decimal (ledger-audit)


class DecisionResponse(BaseModel):
    id: int
    timestamp: str
    pair: str
    action: str
    confidence: float
    reasoning: str
    price: float
    portfolio_value: float
    outcome: Optional[str] = None
    outcome_pnl_usd: Optional[float] = None
    outcome_pnl_pct: Optional[float] = None
    hold_duration_hours: Optional[float] = None
    indicators: Optional[Dict[str, Any]] = None
    risk_assessment: Optional[Dict[str, Any]] = None


class PerformanceResponse(BaseModel):
    total_trades: int = 0
    win_count: int = 0
    loss_count: int = 0
    win_rate: float = 0.0
    avg_win_pct: float = 0.0
    avg_loss_pct: float = 0.0
    expectancy: float = 0.0
    profit_factor: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_estimate: float = 0.0
    best_pair: Optional[str] = None
    worst_pair: Optional[str] = None


class MarketDataResponse(BaseModel):
    pair: str
    bid: float
    ask: float
    last: float
    spread_pct: float
    volume: Optional[float] = None
    high_24h: Optional[float] = None
    low_24h: Optional[float] = None


class LogEntryResponse(BaseModel):
    level: str
    message: str
    module: str
    ts: str


class ConfigWarning(BaseModel):
    field: str
    # ``original`` may be None when the source value was null in config.json
    # and the clamp helper substituted a default.
    original: Optional[float] = None
    clamped_to: float
    range: List[float]


class ConfigResponse(BaseModel):
    config: Dict[str, Any]
    warnings: List[ConfigWarning] = []
    # True when the updated config requires a restart to take effect (the
    # live orchestrator keeps its own Settings reference).
    restart_required: bool = False


class BacktestRequest(BaseModel):
    pair: str = "BTC/USD"
    bars: int = 720
    capital: float = 600.0
    optimize: bool = False


class BacktestStatusResponse(BaseModel):
    job_id: str
    status: str  # pending | running | completed | failed
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
