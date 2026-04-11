"""Application configuration - single source of truth."""

import json
import logging
from dataclasses import dataclass, field
from typing import List
from pathlib import Path


logger = logging.getLogger(__name__)


@dataclass
class TradingConfig:
    """Trading configuration."""
    mode: str = "dry_run"
    pairs: List[str] = field(default_factory=lambda: ["ADA/USD"])
    excluded_pairs: List[str] = field(default_factory=list)
    intervals: List[str] = field(default_factory=lambda: ["1h", "4h"])
    confidence_threshold: float = 0.65
    cycle_interval: int = 900  # seconds between trading cycles (15 min)
    position_check_interval: int = 60  # seconds between position checks (matches config.json)
    position_check_interval_rest: int = 60  # fallback interval when WS is unavailable
    min_trade_size_usd: float = 10.0
    max_trade_size_usd: float = 5000.0
    db_path: str = "data/godzillabot.db"
    scanner_enabled: bool = True
    scanner_top_n: int = 5
    ws_enabled: bool = True  # Enable WebSocket real-time feed
    ws_book_depth: int = 25  # Order book depth (10, 25, 100, 500, 1000)
    # Adaptive cycle settings
    adaptive_cycle_enabled: bool = True  # Enable adaptive cycle intervals
    cycle_interval_fast: int = 300  # 5 min during high volatility
    cycle_interval_slow: int = 1800  # 30 min during low volatility
    volatility_fast_threshold: float = 4.0  # ATR% above this = fast cycle
    volatility_slow_threshold: float = 1.0  # ATR% below this = slow cycle
    # Scanner caching
    scanner_cycle_frequency: int = 4  # full scanner runs every N cycles
    # Per-pair cooldown (in cycles)
    cooldown_hold: int = 1  # skip 1 cycle after HOLD
    cooldown_rejected: int = 2  # skip 2 cycles after risk rejection
    cooldown_stop_loss: int = 4  # skip 4 cycles after stop-loss exit
    # Regime stability
    regime_stability_required: int = 2  # consecutive observations before strategy switch
    # Limit order fill window
    limit_order_timeout: float = 120.0  # seconds to wait for limit fill
    # Trade history sync
    sync_trade_history: bool = True  # import Kraken trade history on startup
    # Grid risk (must meet same confidence floor as discretionary trades)
    grid_min_confidence: float = 0.70
    grid_fee_edge_multiplier: float = 1.5
    # Max adverse price move vs reference for market / market-fallback legs (0 = disabled)
    max_market_slippage_pct: float = 0.0
    max_emergency_slippage_pct: float = 0.0
    # Optional localhost admin API for headless halt (empty = disabled)
    admin_bind: str = ""
    # Mean reversion: when True, MR HOLD does not fall through to AI
    mean_reversion_exclusive: bool = True


@dataclass
class RiskConfig:
    """Risk management configuration."""
    max_position_pct: float = 0.10  # max 10% of portfolio per position
    max_total_invested_pct: float = 0.80  # max 80% invested
    min_cash_reserve_pct: float = 0.20  # keep 20% cash
    stop_loss_atr_multiplier: float = 2.0  # stop loss at 2x ATR
    max_daily_loss_pct: float = 0.05  # 5% max daily loss
    max_open_positions: int = 5
    risk_per_trade_pct: float = 0.02  # risk 2% per trade
    trailing_stop_enabled: bool = True
    trailing_stop_atr_multiplier: float = 1.5
    trailing_stop_base_pct: float = 0.03  # base trailing stop distance as fraction of price
    emergency_drawdown_pct: float = 0.10  # 10% circuit breaker
    # Auto-reset: 0 = disabled (default); e.g. 0.05 = resume when portfolio
    # recovers to within 5% of the peak at which the halt triggered.
    circuit_breaker_recovery_pct: float = 0.0


@dataclass
class ExchangeConfig:
    """Exchange configuration."""
    name: str = "kraken"
    rate_limit_per_minute: int = 20
    timeout: float = 30.0
    retry_attempts: int = 3
    retry_delay: float = 1.0


@dataclass
class AIConfig:
    """AI decision engine configuration."""
    enabled: bool = True
    provider: str = "xai"
    model: str = "grok-4-1-fast-reasoning"
    api_key_env: str = "XAI_API_KEY"
    base_url: str = "https://api.x.ai/v1"
    max_tokens: int = 2048
    temperature: float = 0.2  # low temperature for consistent decisions
    request_timeout: float = 60.0  # full thinking model needs more time


@dataclass
class LoggingConfig:
    """Logging configuration."""
    level: str = "INFO"
    console_enabled: bool = True
    file_enabled: bool = True
    log_file: str = "data/godzillabot.log"


@dataclass
class ReconciliationConfig:
    """Startup exchange vs DB reconciliation."""
    enabled: bool = True
    auto_repair: bool = False


@dataclass
class Settings:
    """Main application settings."""
    trading: TradingConfig = field(default_factory=TradingConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    exchange: ExchangeConfig = field(default_factory=ExchangeConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    reconciliation: ReconciliationConfig = field(default_factory=ReconciliationConfig)
    # Backtest friction (optional)
    backtest_slippage_pct: float = 0.0
    backtest_half_spread_pct: float = 0.0


def load_settings(config_path: str = "config.json") -> Settings:
    """Load settings from config file and environment variables.

    Args:
        config_path: Path to config JSON file.

    Returns:
        Settings instance.
    """
    settings = Settings()

    if Path(config_path).exists():
        try:
            with open(config_path, 'r') as f:
                data = json.load(f)

            # Trading
            trading = data.get('trading', {})
            settings.trading.mode = trading.get('mode', settings.trading.mode)
            settings.trading.pairs = trading.get('pairs', settings.trading.pairs)
            settings.trading.excluded_pairs = trading.get('excluded_pairs', settings.trading.excluded_pairs)
            settings.trading.intervals = trading.get('intervals', settings.trading.intervals)
            settings.trading.confidence_threshold = trading.get('confidence_threshold', settings.trading.confidence_threshold)
            settings.trading.cycle_interval = trading.get(
                'cycle_interval', trading.get('query_interval', settings.trading.cycle_interval))
            settings.trading.position_check_interval = trading.get('position_check_interval', settings.trading.position_check_interval)
            settings.trading.min_trade_size_usd = trading.get('min_trade_size_usd', settings.trading.min_trade_size_usd)
            settings.trading.max_trade_size_usd = trading.get('max_trade_size_usd', settings.trading.max_trade_size_usd)
            settings.trading.db_path = trading.get('db_path', settings.trading.db_path)
            settings.trading.scanner_enabled = trading.get('scanner_enabled', settings.trading.scanner_enabled)
            settings.trading.scanner_top_n = trading.get('scanner_top_n', settings.trading.scanner_top_n)
            settings.trading.position_check_interval_rest = trading.get('position_check_interval_rest', settings.trading.position_check_interval_rest)
            settings.trading.ws_enabled = trading.get('ws_enabled', settings.trading.ws_enabled)
            settings.trading.ws_book_depth = trading.get('ws_book_depth', settings.trading.ws_book_depth)
            settings.trading.adaptive_cycle_enabled = trading.get('adaptive_cycle_enabled', settings.trading.adaptive_cycle_enabled)
            settings.trading.cycle_interval_fast = trading.get('cycle_interval_fast', settings.trading.cycle_interval_fast)
            settings.trading.cycle_interval_slow = trading.get('cycle_interval_slow', settings.trading.cycle_interval_slow)
            settings.trading.volatility_fast_threshold = trading.get('volatility_fast_threshold', settings.trading.volatility_fast_threshold)
            settings.trading.volatility_slow_threshold = trading.get('volatility_slow_threshold', settings.trading.volatility_slow_threshold)
            settings.trading.scanner_cycle_frequency = trading.get('scanner_cycle_frequency', settings.trading.scanner_cycle_frequency)
            settings.trading.cooldown_hold = trading.get('cooldown_hold', settings.trading.cooldown_hold)
            settings.trading.cooldown_rejected = trading.get('cooldown_rejected', settings.trading.cooldown_rejected)
            settings.trading.cooldown_stop_loss = trading.get('cooldown_stop_loss', settings.trading.cooldown_stop_loss)
            settings.trading.regime_stability_required = trading.get('regime_stability_required', settings.trading.regime_stability_required)
            settings.trading.limit_order_timeout = trading.get('limit_order_timeout', settings.trading.limit_order_timeout)
            settings.trading.sync_trade_history = trading.get('sync_trade_history', settings.trading.sync_trade_history)
            settings.trading.grid_min_confidence = trading.get(
                'grid_min_confidence', settings.trading.grid_min_confidence)
            settings.trading.grid_fee_edge_multiplier = trading.get(
                'grid_fee_edge_multiplier', settings.trading.grid_fee_edge_multiplier)
            settings.trading.max_market_slippage_pct = float(trading.get(
                'max_market_slippage_pct', settings.trading.max_market_slippage_pct))
            settings.trading.max_emergency_slippage_pct = float(trading.get(
                'max_emergency_slippage_pct', settings.trading.max_emergency_slippage_pct))
            settings.trading.admin_bind = trading.get('admin_bind', settings.trading.admin_bind)
            settings.trading.mean_reversion_exclusive = trading.get(
                'mean_reversion_exclusive', settings.trading.mean_reversion_exclusive)

            # Risk
            risk = data.get('risk', {})
            settings.risk.max_position_pct = risk.get(
                'max_position_pct', risk.get('max_position_size', settings.risk.max_position_pct))
            settings.risk.stop_loss_atr_multiplier = risk.get('stop_loss_atr_multiplier', settings.risk.stop_loss_atr_multiplier)
            settings.risk.max_daily_loss_pct = risk.get(
                'max_daily_loss_pct', risk.get('max_daily_loss', settings.risk.max_daily_loss_pct))
            settings.risk.max_open_positions = risk.get('max_open_positions', settings.risk.max_open_positions)
            settings.risk.trailing_stop_enabled = risk.get('trailing_stop_enabled', settings.risk.trailing_stop_enabled)
            settings.risk.trailing_stop_atr_multiplier = risk.get('trailing_stop_atr_multiplier', settings.risk.trailing_stop_atr_multiplier)
            settings.risk.trailing_stop_base_pct = risk.get('trailing_stop_base_pct', settings.risk.trailing_stop_base_pct)
            settings.risk.emergency_drawdown_pct = risk.get('emergency_drawdown_pct', settings.risk.emergency_drawdown_pct)
            settings.risk.circuit_breaker_recovery_pct = float(risk.get('circuit_breaker_recovery_pct', settings.risk.circuit_breaker_recovery_pct))
            settings.risk.max_total_invested_pct = risk.get('max_total_invested_pct', settings.risk.max_total_invested_pct)
            settings.risk.min_cash_reserve_pct = risk.get('min_cash_reserve_pct', settings.risk.min_cash_reserve_pct)
            settings.risk.risk_per_trade_pct = risk.get('risk_per_trade_pct', settings.risk.risk_per_trade_pct)

            # Exchange
            exchange = data.get('exchange', {})
            settings.exchange.name = exchange.get('name', settings.exchange.name)
            settings.exchange.timeout = exchange.get('timeout', settings.exchange.timeout)
            settings.exchange.retry_attempts = exchange.get('retry_attempts', settings.exchange.retry_attempts)
            settings.exchange.rate_limit_per_minute = exchange.get('rate_limit_per_minute', settings.exchange.rate_limit_per_minute)
            settings.exchange.retry_delay = exchange.get('retry_delay', settings.exchange.retry_delay)

            # AI
            ai = data.get('ai', {})
            settings.ai.enabled = ai.get('enabled', settings.ai.enabled)
            settings.ai.provider = ai.get('provider', settings.ai.provider)
            settings.ai.model = ai.get('model', settings.ai.model)
            settings.ai.temperature = ai.get('temperature', settings.ai.temperature)
            settings.ai.api_key_env = ai.get('api_key_env', settings.ai.api_key_env)
            settings.ai.base_url = ai.get('base_url', settings.ai.base_url)
            settings.ai.max_tokens = ai.get('max_tokens', settings.ai.max_tokens)
            settings.ai.request_timeout = ai.get('request_timeout', settings.ai.request_timeout)

            # Logging
            log_cfg = data.get('logging', {})
            settings.logging.level = log_cfg.get('level', settings.logging.level)
            settings.logging.console_enabled = log_cfg.get('console_enabled', settings.logging.console_enabled)
            settings.logging.file_enabled = log_cfg.get('file_enabled', settings.logging.file_enabled)
            settings.logging.log_file = log_cfg.get('log_file', settings.logging.log_file)

            recon = data.get('reconciliation', {})
            settings.reconciliation.enabled = recon.get(
                'enabled', settings.reconciliation.enabled)
            settings.reconciliation.auto_repair = recon.get(
                'auto_repair', settings.reconciliation.auto_repair)

            backtest_cfg = data.get('backtest', {})
            settings.backtest_slippage_pct = float(backtest_cfg.get(
                'slippage_pct', settings.backtest_slippage_pct))
            settings.backtest_half_spread_pct = float(backtest_cfg.get(
                'half_spread_pct', settings.backtest_half_spread_pct))

        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(
                f"Error parsing config file {config_path}: {e} — settings may be partially populated, using defaults for unparsed fields",
                exc_info=True,
            )
        except Exception as e:
            logger.error(
                f"Unexpected error loading config file {config_path}: {e} — settings may be partially populated, using defaults for unparsed fields",
                exc_info=True,
            )

    # -- Validate loaded settings --
    # Track which values were clamped so callers can surface warnings
    clamped: list[dict] = []

    def _clamp(val, lo, hi, name, default=None):
        if val is None:
            # Null input -- surface this as a clamping warning so operators
            # don't get silent value substitution from a JSON `null`.
            applied = default if default is not None else lo
            clamped.append({
                'field': name,
                'original': None,
                'clamped_to': applied,
                'range': [lo, hi],
            })
            logger.warning(
                f"Config '{name}' = null, substituting {applied}"
            )
            return applied
        if val < lo or val > hi:
            clamped.append({
                'field': name,
                'original': val,
                'clamped_to': max(lo, min(hi, val)),
                'range': [lo, hi],
            })
            logger.warning(f"Config '{name}' = {val} out of range [{lo}, {hi}], clamping")
            return max(lo, min(hi, val))
        return val

    settings.risk.max_position_pct = _clamp(settings.risk.max_position_pct, 0.01, 1.0, 'max_position_pct', default=settings.risk.max_position_pct)
    settings.risk.risk_per_trade_pct = _clamp(settings.risk.risk_per_trade_pct, 0.001, 0.10, 'risk_per_trade_pct', default=settings.risk.risk_per_trade_pct)
    settings.risk.max_daily_loss_pct = _clamp(settings.risk.max_daily_loss_pct, 0.01, 0.50, 'max_daily_loss_pct', default=settings.risk.max_daily_loss_pct)
    settings.risk.min_cash_reserve_pct = _clamp(settings.risk.min_cash_reserve_pct, 0.0, 0.95, 'min_cash_reserve_pct', default=settings.risk.min_cash_reserve_pct)
    settings.risk.max_total_invested_pct = _clamp(settings.risk.max_total_invested_pct, 0.05, 1.0, 'max_total_invested_pct', default=settings.risk.max_total_invested_pct)
    settings.risk.max_open_positions = _clamp(settings.risk.max_open_positions, 1, 100, 'max_open_positions', default=settings.risk.max_open_positions)
    settings.risk.stop_loss_atr_multiplier = _clamp(settings.risk.stop_loss_atr_multiplier, 0.5, 10.0, 'stop_loss_atr_multiplier')
    settings.trading.confidence_threshold = _clamp(settings.trading.confidence_threshold, 0.0, 1.0, 'confidence_threshold')
    settings.trading.grid_min_confidence = _clamp(
        settings.trading.grid_min_confidence, 0.0, 1.0, 'grid_min_confidence')
    settings.trading.grid_fee_edge_multiplier = _clamp(
        settings.trading.grid_fee_edge_multiplier, 1.0, 5.0, 'grid_fee_edge_multiplier')
    settings.trading.max_market_slippage_pct = _clamp(
        settings.trading.max_market_slippage_pct, 0.0, 50.0, 'max_market_slippage_pct')
    settings.trading.max_emergency_slippage_pct = _clamp(
        settings.trading.max_emergency_slippage_pct, 0.0, 50.0, 'max_emergency_slippage_pct')
    settings.backtest_slippage_pct = _clamp(
        settings.backtest_slippage_pct, 0.0, 10.0, 'backtest_slippage_pct')
    settings.backtest_half_spread_pct = _clamp(
        settings.backtest_half_spread_pct, 0.0, 5.0, 'backtest_half_spread_pct')

    # Attach clamping warnings to settings for API consumers
    settings._clamped_warnings = clamped  # type: ignore[attr-defined]

    return settings
