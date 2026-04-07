"""Risk assessment shared between live trading and backtests (no AI)."""

from typing import Dict, Optional

from services.ai_decision_engine import AIDecision
from services.risk_manager import RiskManager
from services.technical_analysis import SessionContext


def assess_buy_like_trade(
    risk: RiskManager,
    pair: str,
    confidence: float,
    stop_loss_pct: float,
    take_profit_pct: float,
    suggested_size_pct: float,
    current_price: float,
    atr: Optional[float],
    portfolio_value_usd: float,
    cash_available: float,
    current_positions: Dict[str, float],
    session: Optional[SessionContext],
):
    """Build a synthetic BUY decision and run ``RiskManager.assess_trade``."""
    decision = AIDecision(
        action='BUY',
        confidence=confidence,
        reasoning='pipeline',
        pair=pair,
        suggested_size_pct=suggested_size_pct,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
    )
    return risk.assess_trade(
        decision,
        current_price,
        atr,
        portfolio_value_usd,
        cash_available,
        current_positions,
        session=session,
    )
