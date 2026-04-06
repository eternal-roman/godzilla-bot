"""Minimal config for Research backtester."""

from dataclasses import dataclass


@dataclass
class RiskConfig:
    max_position_pct: float = 0.10
    max_total_invested_pct: float = 0.80
    min_cash_reserve_pct: float = 0.20
    stop_loss_atr_multiplier: float = 2.0
    max_daily_loss_pct: float = 0.05
    max_open_positions: int = 5
    risk_per_trade_pct: float = 0.02
    trailing_stop_enabled: bool = True
    trailing_stop_atr_multiplier: float = 1.5
    emergency_drawdown_pct: float = 0.10
