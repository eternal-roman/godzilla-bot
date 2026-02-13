"""Application configuration - single source of truth."""

import json
import os
import logging
from dataclasses import dataclass, field
from typing import List, Optional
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
    position_check_interval: int = 10  # seconds between position checks (fast with WS)
    position_check_interval_rest: int = 60  # fallback interval when WS is unavailable
    min_trade_size_usd: float = 10.0
    max_trade_size_usd: float = 5000.0
    db_path: str = "data/godzillabot.db"
    scanner_enabled: bool = True
    scanner_top_n: int = 5
    ws_enabled: bool = True  # Enable WebSocket real-time feed
    ws_book_depth: int = 25  # Order book depth (10, 25, 100, 500, 1000)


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
    emergency_drawdown_pct: float = 0.10  # 10% circuit breaker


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
class Settings:
    """Main application settings."""
    trading: TradingConfig = field(default_factory=TradingConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    exchange: ExchangeConfig = field(default_factory=ExchangeConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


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
            settings.trading.cycle_interval = trading.get('query_interval', settings.trading.cycle_interval)
            settings.trading.position_check_interval = trading.get('position_check_interval', settings.trading.position_check_interval)
            settings.trading.min_trade_size_usd = trading.get('min_trade_size_usd', settings.trading.min_trade_size_usd)
            settings.trading.max_trade_size_usd = trading.get('max_trade_size_usd', settings.trading.max_trade_size_usd)
            settings.trading.db_path = trading.get('db_path', settings.trading.db_path)
            settings.trading.scanner_enabled = trading.get('scanner_enabled', settings.trading.scanner_enabled)
            settings.trading.scanner_top_n = trading.get('scanner_top_n', settings.trading.scanner_top_n)

            # Risk
            risk = data.get('risk', {})
            settings.risk.max_position_pct = risk.get('max_position_size', settings.risk.max_position_pct)
            settings.risk.stop_loss_atr_multiplier = risk.get('stop_loss_atr_multiplier', settings.risk.stop_loss_atr_multiplier)
            settings.risk.max_daily_loss_pct = risk.get('max_daily_loss', settings.risk.max_daily_loss_pct)
            settings.risk.max_open_positions = risk.get('max_open_positions', settings.risk.max_open_positions)
            settings.risk.trailing_stop_enabled = risk.get('trailing_stop_enabled', settings.risk.trailing_stop_enabled)
            settings.risk.trailing_stop_atr_multiplier = risk.get('trailing_stop_atr_multiplier', settings.risk.trailing_stop_atr_multiplier)
            settings.risk.emergency_drawdown_pct = risk.get('emergency_drawdown_pct', settings.risk.emergency_drawdown_pct)

            # Exchange
            exchange = data.get('exchange', {})
            settings.exchange.name = exchange.get('name', settings.exchange.name)
            settings.exchange.timeout = exchange.get('timeout', settings.exchange.timeout)
            settings.exchange.retry_attempts = exchange.get('retry_attempts', settings.exchange.retry_attempts)

            # AI
            ai = data.get('ai', {})
            settings.ai.enabled = ai.get('enabled', settings.ai.enabled)
            settings.ai.provider = ai.get('provider', settings.ai.provider)
            settings.ai.model = ai.get('model', settings.ai.model)
            settings.ai.temperature = ai.get('temperature', settings.ai.temperature)

            # Logging
            log_cfg = data.get('logging', {})
            settings.logging.level = log_cfg.get('level', settings.logging.level)

        except Exception as e:
            logger.warning(f"Error loading config file: {e}, using defaults")

    return settings
