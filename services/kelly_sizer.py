"""Kelly criterion position sizing with per-strategy tracking.

Replaces the crude "halve if win rate < 40%" Gate 8 with proper
Kelly-optimal position sizing. Uses half-Kelly for safety, with
sample-size discounting when trade history is sparse.

Kelly formula: f* = W - (1 - W) / R
where W = win rate, R = avg_win / avg_loss ratio.

Half-Kelly achieves 75% of optimal growth with dramatically
reduced drawdown risk. Further discounted by sample size.
"""

import logging
from dataclasses import dataclass
from typing import Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class KellyResult:
    """Output of Kelly criterion calculation."""
    full_kelly_fraction: float
    applied_fraction: float
    strategy: str
    win_rate: float
    avg_win_loss_ratio: float
    sample_size: int
    confidence_discount: float


class KellySizer:
    """Per-strategy Kelly criterion position sizer."""

    def __init__(
        self,
        min_sample_size: int = 20,
        max_kelly_fraction: float = 0.25,
        kelly_multiplier: float = 0.5,
        default_fraction: float = 0.02,
    ):
        self._min_sample = min_sample_size
        self._max_fraction = max_kelly_fraction
        self._kelly_mult = kelly_multiplier
        self._default = default_fraction

    def compute(
        self,
        strategy: str,
        win_rate: float,
        avg_win_pct: float,
        avg_loss_pct: float,
        sample_size: int,
    ) -> KellyResult:
        """Compute Kelly-optimal position fraction for a strategy.

        Args:
            strategy: Strategy name.
            win_rate: Historical win rate (0-1).
            avg_win_pct: Average winning trade return (positive, e.g. 3.5).
            avg_loss_pct: Average losing trade |return| (positive, e.g. 2.0).
            sample_size: Number of completed trades.

        Returns:
            KellyResult with recommended fraction.
        """
        if avg_loss_pct <= 0 or win_rate <= 0 or sample_size < 1:
            return KellyResult(
                full_kelly_fraction=0.0,
                applied_fraction=self._default,
                strategy=strategy,
                win_rate=win_rate,
                avg_win_loss_ratio=0.0,
                sample_size=sample_size,
                confidence_discount=0.0,
            )

        R = avg_win_pct / avg_loss_pct
        W = win_rate
        full_kelly = W - (1 - W) / R

        # Sample-size discount: ramp up confidence with more data
        discount = min(1.0, sample_size / self._min_sample)

        # Apply half-Kelly (or configured multiplier) with discount
        applied = full_kelly * self._kelly_mult * discount

        # Clamp to [0, max_fraction]
        applied = max(0.0, min(self._max_fraction, applied))

        return KellyResult(
            full_kelly_fraction=round(full_kelly, 4),
            applied_fraction=round(applied, 4),
            strategy=strategy,
            win_rate=win_rate,
            avg_win_loss_ratio=round(R, 4),
            sample_size=sample_size,
            confidence_discount=round(discount, 4),
        )

    def get_position_risk_pct(
        self,
        strategy: str,
        win_rate: float,
        avg_win_pct: float,
        avg_loss_pct: float,
        sample_size: int,
        base_risk_pct: float = 0.02,
    ) -> float:
        """Return risk-per-trade percentage, blending Kelly with the base.

        If sample_size < min_sample, returns base_risk_pct.
        Otherwise returns Kelly fraction clamped to
        [base_risk_pct * 0.5, max_kelly_fraction].
        """
        if sample_size < self._min_sample:
            return base_risk_pct

        result = self.compute(strategy, win_rate, avg_win_pct, avg_loss_pct, sample_size)

        if result.full_kelly_fraction <= 0:
            # Kelly says don't trade this strategy -- use minimum
            return base_risk_pct * 0.5

        # Clamp to at least half the base risk
        return max(base_risk_pct * 0.5, result.applied_fraction)
