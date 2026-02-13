"""Risk management: position sizing, risk gates, stop loss management.

All trading decisions pass through here before execution.
Uses ATR-based volatility-normalized position sizing.
"""

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Any
from decimal import Decimal

from godzillabot.config import RiskConfig
from godzillabot.services.ai_decision_engine import AIDecision
from godzillabot.services.fee_calculator import calculate_fees
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class RiskAssessment:
    """Result of risk gate evaluation."""
    approved: bool
    position_size_usd: float  # approved trade size in USD
    position_size_qty: float  # approved quantity of asset
    stop_loss_price: float
    take_profit_price: float
    risk_usd: float  # max loss if stop hit
    reward_usd: float  # potential gain at target
    reward_risk_ratio: float
    rejection_reason: Optional[str] = None


class RiskManager:
    """Validates and sizes trades based on risk parameters."""

    def __init__(self, config: RiskConfig):
        self._config = config
        self._daily_pnl: float = 0.0  # track daily P&L

    def assess_trade(
        self,
        decision: AIDecision,
        current_price: float,
        atr: Optional[float],
        portfolio_value: float,
        cash_available: float,
        current_positions: Dict[str, float],  # asset -> value in USD
    ) -> RiskAssessment:
        """Evaluate a trade decision against risk rules.

        Args:
            decision: AI decision to validate.
            current_price: Current market price.
            atr: Average True Range (for volatility-based sizing). Can be None.
            portfolio_value: Total portfolio value in USD.
            cash_available: Available cash in USD.
            current_positions: Map of asset -> USD value of open positions.

        Returns:
            RiskAssessment with approved size and levels, or rejection.
        """
        if decision.action == 'HOLD':
            return RiskAssessment(
                approved=False, position_size_usd=0, position_size_qty=0,
                stop_loss_price=0, take_profit_price=0,
                risk_usd=0, reward_usd=0, reward_risk_ratio=0,
                rejection_reason="HOLD decision - no trade needed",
            )

        # -- Gate 1: Confidence threshold --
        if decision.confidence < 0.6:
            return self._reject(f"Confidence too low: {decision.confidence:.0%} < 60%")

        # -- Gate 2: Daily loss limit --
        if self._daily_pnl < -(portfolio_value * self._config.max_daily_loss_pct):
            return self._reject(
                f"Daily loss limit reached: ${self._daily_pnl:,.2f} "
                f"(limit: ${portfolio_value * self._config.max_daily_loss_pct:,.2f})"
            )

        # -- Gate 3: Max open positions --
        if decision.action == 'BUY' and len(current_positions) >= self._config.max_open_positions:
            return self._reject(f"Max positions reached: {len(current_positions)}/{self._config.max_open_positions}")

        # -- Gate 4: Cash reserve --
        min_cash = portfolio_value * self._config.min_cash_reserve_pct
        investable_cash = max(0, cash_available - min_cash)

        if decision.action == 'BUY' and investable_cash <= 0:
            return self._reject(f"Insufficient cash after reserve: ${cash_available:,.2f} (reserve: ${min_cash:,.2f})")

        # -- Position sizing --
        if decision.action == 'BUY':
            position_size_usd = self._calculate_position_size(
                decision, current_price, atr, portfolio_value, investable_cash,
            )
        else:
            # For SELL, size is determined by current holding (handled by caller)
            position_size_usd = 0  # placeholder

        # -- Stop loss and take profit --
        stop_loss_pct = decision.stop_loss_pct or self._default_stop_loss_pct(atr, current_price)
        take_profit_pct = decision.take_profit_pct or (stop_loss_pct * 2.5)  # min 2.5:1 R:R

        if decision.action == 'BUY':
            stop_loss_price = current_price * (1 - stop_loss_pct)
            take_profit_price = current_price * (1 + take_profit_pct)
        else:  # SELL
            stop_loss_price = current_price * (1 + stop_loss_pct)
            take_profit_price = current_price * (1 - take_profit_pct)

        # -- Gate 5: Reward/Risk ratio --
        risk_usd = position_size_usd * stop_loss_pct
        reward_usd = position_size_usd * take_profit_pct
        rr_ratio = (reward_usd / risk_usd) if risk_usd > 0 else 0

        if decision.action == 'BUY' and rr_ratio < 1.5:
            return self._reject(f"R:R ratio too low: {rr_ratio:.1f} < 1.5")

        # -- Gate 6: Fee viability --
        fees = calculate_fees(Decimal(str(position_size_usd)))
        if float(fees.break_even_pct) > take_profit_pct * 100 * 0.3:
            return self._reject(
                f"Fees eat too much of profit: break-even {float(fees.break_even_pct):.2f}% "
                f"vs target {take_profit_pct * 100:.2f}%"
            )

        position_size_qty = position_size_usd / current_price if current_price > 0 else 0

        logger.info(
            f"{Colors.SUCCESS}[Risk]{Colors.RESET} "
            f"APPROVED: ${position_size_usd:,.2f} ({position_size_qty:.6f} units) "
            f"| SL: {stop_loss_pct:.1%} | TP: {take_profit_pct:.1%} | R:R={rr_ratio:.1f}"
        )

        return RiskAssessment(
            approved=True,
            position_size_usd=position_size_usd,
            position_size_qty=position_size_qty,
            stop_loss_price=stop_loss_price,
            take_profit_price=take_profit_price,
            risk_usd=risk_usd,
            reward_usd=reward_usd,
            reward_risk_ratio=rr_ratio,
        )

    def _calculate_position_size(
        self,
        decision: AIDecision,
        current_price: float,
        atr: Optional[float],
        portfolio_value: float,
        investable_cash: float,
    ) -> float:
        """Calculate position size using ATR-based volatility normalization.

        Core formula: position_size = (risk_budget) / (atr * multiplier)
        Capped by max position size and available cash.
        """
        # Risk budget: % of portfolio we're willing to risk per trade
        risk_budget = portfolio_value * self._config.risk_per_trade_pct

        # ATR-based sizing (if ATR available)
        if atr and atr > 0 and current_price > 0:
            # How many ATRs is our stop loss?
            stop_distance = atr * self._config.stop_loss_atr_multiplier
            # Position size = risk budget / stop distance (in price terms)
            # This normalizes position size by volatility
            qty = risk_budget / stop_distance
            size_usd = qty * current_price
        else:
            # Fallback: use AI's suggested size scaled by confidence
            size_usd = investable_cash * decision.suggested_size_pct * decision.confidence

        # Cap by max position size
        max_size = portfolio_value * self._config.max_position_pct
        size_usd = min(size_usd, max_size)

        # Cap by available cash
        size_usd = min(size_usd, investable_cash)

        # Floor by minimum trade size
        if size_usd < 10.0:
            size_usd = 0  # below minimum

        return round(size_usd, 2)

    def _default_stop_loss_pct(self, atr: Optional[float], current_price: float) -> float:
        """Calculate default stop loss percentage from ATR."""
        if atr and current_price > 0:
            return min(0.15, (atr * self._config.stop_loss_atr_multiplier) / current_price)
        return 0.05  # 5% default fallback

    def record_pnl(self, pnl_usd: float) -> None:
        """Record realized P&L for daily tracking."""
        self._daily_pnl += pnl_usd

    def reset_daily(self) -> None:
        """Reset daily P&L counter (call at start of each trading day)."""
        self._daily_pnl = 0.0

    def _reject(self, reason: str) -> RiskAssessment:
        logger.info(f"{Colors.WARNING}[Risk]{Colors.RESET} REJECTED: {reason}")
        return RiskAssessment(
            approved=False, position_size_usd=0, position_size_qty=0,
            stop_loss_price=0, take_profit_price=0,
            risk_usd=0, reward_usd=0, reward_risk_ratio=0,
            rejection_reason=reason,
        )
