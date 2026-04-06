"""Strategy engine: dynamically selects trading strategy based on market regime.

Routes trading decisions to the appropriate strategy based on the current
market regime detected by technical analysis. Enables the bot to profit
in all market conditions instead of only trending markets.

Strategies:
  - trend_following: Existing AI-driven swing trading (uptrend/strong_uptrend)
  - grid_trading: Adaptive grid of limit orders (ranging/consolidating)
  - mean_reversion: Quick scalping on oversold bounces (downtrend)
  - cash_preservation: No trading, protect capital (strong_downtrend)
"""

import logging
from dataclasses import dataclass
from typing import Dict, Any, Optional, Tuple

from constants import Colors

logger = logging.getLogger(__name__)


class StrategyEngine:
    """Selects the optimal trading strategy based on market regime and conditions."""

    # Regime -> strategy mapping
    REGIME_STRATEGY_MAP = {
        'strong_uptrend': 'trend_following',
        'uptrend': 'trend_following',
        'ranging': 'grid_trading',
        'consolidating': 'grid_trading',
        'downtrend': 'mean_reversion',
        'strong_downtrend': 'cash_preservation',
        'unknown': 'trend_following',  # insufficient data — fall back to AI-driven analysis
    }

    def __init__(self, regime_stability_required: int = 2, param_store=None):
        self._regime_stability_required = regime_stability_required
        self._param_store = param_store
        # Track consecutive regime observations per pair: {pair: (regime, count)}
        self._regime_history: Dict[str, tuple] = {}

    def get_stable_regime(self, pair: str, regime: str) -> str:
        """Return regime only if it has been observed consecutively N times.

        If the new regime hasn't stabilized yet, returns the previous stable
        regime to prevent oscillation between strategies.
        """
        prev = self._regime_history.get(pair)
        if prev is None:
            # First observation — accept immediately
            self._regime_history[pair] = (regime, 1)
            return regime

        prev_regime, count = prev
        if regime == prev_regime:
            self._regime_history[pair] = (regime, count + 1)
            return regime
        else:
            # Regime changed — start counting the new one
            self._regime_history[pair] = (regime, 1)
            if self._regime_stability_required <= 1:
                return regime
            # Not yet stable — return previous regime
            logger.info(
                f"{Colors.INFO}[Strategy]{Colors.RESET} "
                f"{pair}: regime shift {prev_regime}->{regime} "
                f"(need {self._regime_stability_required} consecutive, have 1)"
            )
            return prev_regime

    def is_regime_stable(self, pair: str) -> bool:
        """Check if the current regime has met the stability threshold."""
        prev = self._regime_history.get(pair)
        if prev is None:
            return False
        _, count = prev
        return count >= self._regime_stability_required

    def select_strategy(
        self,
        regime: str,
        analysis: Dict[str, Any],
        has_open_grid: bool = False,
    ) -> str:
        """Select the best strategy for the current market conditions.

        Args:
            regime: Market regime from technical analysis
                    ('strong_uptrend', 'uptrend', 'ranging', 'consolidating',
                     'downtrend', 'strong_downtrend', 'unknown').
            analysis: Full technical analysis dict from analyze_pair().
            has_open_grid: Whether a grid is currently active for this pair.

        Returns:
            Strategy name: 'trend_following', 'grid_trading',
                          'mean_reversion', or 'cash_preservation'.
        """
        # If a grid is already active, keep grid mode unless regime strongly shifts
        if has_open_grid and regime in ('ranging', 'consolidating', 'unknown'):
            return 'grid_trading'

        # If grid is active but regime changed to strong trend, signal that the
        # grid is stale.  Return 'trend_following' so the orchestrator cancels
        # the open grid orders and switches to trend mode.
        if has_open_grid and regime in ('strong_uptrend', 'strong_downtrend'):
            logger.warning(
                f"{Colors.WARNING}[Strategy]{Colors.RESET} "
                f"Regime shifted to {regime} -- grid is stale, switching to trend_following"
            )
            return 'trend_following'

        if regime not in self.REGIME_STRATEGY_MAP:
            logger.warning(
                f"{Colors.WARNING}[Strategy]{Colors.RESET} "
                f"Unmapped regime '{regime}' -- defaulting to cash_preservation"
            )
        strategy = self.REGIME_STRATEGY_MAP.get(regime, 'cash_preservation')

        # Note: mean_reversion strategy enforces its own RSI < 25 entry gate
        # in MeanReversionStrategy.evaluate(). No redundant pre-filter here.

        # Volatility check: extremely high volatility -> reduce risk
        vol_pct = analysis.get('volatility_pct', 0)
        vol_switch = self._param_store.get_float('strategy.grid.volatility_switch') if self._param_store else 8.0
        if vol_pct > vol_switch and strategy == 'grid_trading':
            # Too volatile for grid trading -- spreads too wide
            logger.info(
                f"{Colors.WARNING}[Strategy]{Colors.RESET} "
                f"Volatility {vol_pct:.1f}% too high for grid, "
                f"switching to trend_following"
            )
            strategy = 'trend_following'

        return strategy

    def get_strategy_params(
        self,
        strategy: str,
        analysis: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Get strategy-specific parameters based on current market conditions.

        Args:
            strategy: Selected strategy name.
            analysis: Full technical analysis dict.

        Returns:
            Dict of parameters for the strategy.
        """
        indicators = analysis.get('indicators', {})

        if strategy == 'grid_trading':
            donchian = indicators.get('donchian_20', {})
            atr_ind = indicators.get('atr')
            atr_val = atr_ind.value if atr_ind else 0

            return {
                'upper_bound': donchian.get('upper', 0),
                'lower_bound': donchian.get('lower', 0),
                'atr': atr_val,
                'regime': analysis.get('regime', 'unknown'),
            }

        elif strategy == 'mean_reversion':
            rsi = indicators.get('rsi')
            bb = indicators.get('bollinger')
            volume = indicators.get('volume')

            return {
                'rsi': rsi.value if rsi else 50,
                'bb_pct_b': bb.details.get('pct_b', 0.5) if bb else 0.5,
                'bb_middle': bb.details.get('middle', None) if bb else None,
                'volume_ratio': volume.details.get('volume_ratio', 1.0) if volume else 1.0,
                'regime': analysis.get('regime', 'unknown'),
            }

        elif strategy == 'trend_following':
            return {
                'regime': analysis.get('regime', 'unknown'),
                'confidence': analysis.get('confidence', 0.5),
                'signal': analysis.get('signal', 'neutral'),
            }

        return {'regime': analysis.get('regime', 'unknown')}

    def select_strategy_v2(
        self,
        analysis: Dict[str, Any],
        has_open_grid: bool = False,
    ) -> Tuple[str, 'StrategyAllocation', 'RegimeProbabilities']:
        """Select strategy using continuous regime detection.

        Returns:
            Tuple of (primary_strategy_name, full_allocation, regime_probs).
        """
        detector = ContinuousRegimeDetector(self._param_store)
        probs = detector.detect(analysis)
        allocation = detector.allocate_strategies(probs, has_open_grid)

        # Apply regime stability to the dominant regime
        stable_regime = self.get_stable_regime('_global', probs.dominant)

        return allocation.primary, allocation, probs


@dataclass
class RegimeProbabilities:
    """Probability distribution across regime states."""
    strong_uptrend: float = 0.0
    uptrend: float = 0.0
    ranging: float = 0.0
    consolidating: float = 0.0
    downtrend: float = 0.0
    strong_downtrend: float = 0.0

    @property
    def dominant(self) -> str:
        """Return the highest-probability regime label."""
        fields = {
            'strong_uptrend': self.strong_uptrend,
            'uptrend': self.uptrend,
            'ranging': self.ranging,
            'consolidating': self.consolidating,
            'downtrend': self.downtrend,
            'strong_downtrend': self.strong_downtrend,
        }
        return max(fields, key=fields.get)

    @property
    def trend_score(self) -> float:
        """Net trend score: +1 = strong uptrend, -1 = strong downtrend."""
        return (
            self.strong_uptrend * 1.0
            + self.uptrend * 0.5
            - self.downtrend * 0.5
            - self.strong_downtrend * 1.0
        )

    def to_dict(self) -> Dict[str, float]:
        return {
            'strong_uptrend': round(self.strong_uptrend, 3),
            'uptrend': round(self.uptrend, 3),
            'ranging': round(self.ranging, 3),
            'consolidating': round(self.consolidating, 3),
            'downtrend': round(self.downtrend, 3),
            'strong_downtrend': round(self.strong_downtrend, 3),
        }


@dataclass
class StrategyAllocation:
    """Weighted allocation across strategies."""
    trend_following: float = 0.0
    grid_trading: float = 0.0
    mean_reversion: float = 0.0
    cash_preservation: float = 0.0

    @property
    def primary(self) -> str:
        """Return the strategy with highest weight."""
        fields = {
            'trend_following': self.trend_following,
            'grid_trading': self.grid_trading,
            'mean_reversion': self.mean_reversion,
            'cash_preservation': self.cash_preservation,
        }
        return max(fields, key=fields.get)

    def to_dict(self) -> Dict[str, float]:
        return {
            'trend_following': round(self.trend_following, 3),
            'grid_trading': round(self.grid_trading, 3),
            'mean_reversion': round(self.mean_reversion, 3),
            'cash_preservation': round(self.cash_preservation, 3),
        }


class ContinuousRegimeDetector:
    """Produces probability distributions instead of discrete labels.

    Uses the same indicators as the current regime detection but outputs
    soft scores based on indicator agreement strength.
    """

    def __init__(self, param_store=None):
        self._params = param_store

    def detect(self, analysis: Dict[str, Any]) -> RegimeProbabilities:
        """Compute regime probabilities from technical analysis.

        Uses EMA stacking, BB squeeze, trend strength, MACD histogram
        to produce a probability distribution summing to 1.0.
        """
        indicators = analysis.get('indicators', {})

        # Extract raw signals
        ema = indicators.get('ema')
        bb = indicators.get('bollinger')
        trend = indicators.get('trend_strength')
        macd = indicators.get('macd')

        # Initialize raw scores (unnormalized)
        scores = {
            'strong_uptrend': 0.0,
            'uptrend': 0.0,
            'ranging': 0.0,
            'consolidating': 0.0,
            'downtrend': 0.0,
            'strong_downtrend': 0.0,
        }

        # EMA stacking (strongest signal for trend direction)
        if ema:
            details = ema.details if hasattr(ema, 'details') else (ema if isinstance(ema, dict) else {})
            if details.get('stacked_bullish'):
                scores['strong_uptrend'] += 3.0
            elif details.get('stacked_bearish'):
                scores['strong_downtrend'] += 3.0
            elif ema.signal == 'bullish' if hasattr(ema, 'signal') else False:
                scores['uptrend'] += 2.0
            elif ema.signal == 'bearish' if hasattr(ema, 'signal') else False:
                scores['downtrend'] += 2.0
            else:
                scores['ranging'] += 1.5

        # Bollinger Band squeeze (consolidation signal)
        if bb:
            details = bb.details if hasattr(bb, 'details') else (bb if isinstance(bb, dict) else {})
            if details.get('squeeze'):
                scores['consolidating'] += 3.0
                # Reduce trend scores during squeeze
                scores['strong_uptrend'] *= 0.5
                scores['strong_downtrend'] *= 0.5

        # Trend strength score
        if trend:
            trend_val = trend.value if hasattr(trend, 'value') else 0
            if trend_val >= 75:
                scores['strong_uptrend'] += 2.0
            elif trend_val >= 55:
                scores['uptrend'] += 1.5
            elif trend_val <= 25:
                scores['strong_downtrend'] += 2.0
            elif trend_val <= 45:
                scores['downtrend'] += 1.5
            else:
                scores['ranging'] += 1.0

        # MACD histogram
        if macd:
            details = macd.details if hasattr(macd, 'details') else (macd if isinstance(macd, dict) else {})
            histogram = details.get('histogram', 0)
            if histogram > 0:
                scores['uptrend'] += 1.0
                if histogram > details.get('previous_histogram', 0):
                    scores['strong_uptrend'] += 0.5
            elif histogram < 0:
                scores['downtrend'] += 1.0
                if histogram < details.get('previous_histogram', 0):
                    scores['strong_downtrend'] += 0.5

        # Volatility (high vol reduces ranging, increases trend extremes)
        vol_pct = analysis.get('volatility_pct', 0)
        if vol_pct > 6.0:
            scores['ranging'] *= 0.5
            scores['consolidating'] *= 0.5

        # Normalize to probabilities summing to 1.0
        total = sum(scores.values())
        if total <= 0:
            return RegimeProbabilities(ranging=1.0)

        return RegimeProbabilities(
            strong_uptrend=scores['strong_uptrend'] / total,
            uptrend=scores['uptrend'] / total,
            ranging=scores['ranging'] / total,
            consolidating=scores['consolidating'] / total,
            downtrend=scores['downtrend'] / total,
            strong_downtrend=scores['strong_downtrend'] / total,
        )

    def allocate_strategies(
        self,
        probs: RegimeProbabilities,
        has_open_grid: bool = False,
    ) -> StrategyAllocation:
        """Map regime probabilities to strategy weights.

        When a single regime dominates (>0.7), use single strategy.
        When mixed, blend strategy allocations.
        Grid hysteresis: boost grid weight when grid is already active.
        """
        # Direct mapping from regime probabilities to strategy weights
        trend_weight = probs.strong_uptrend + probs.uptrend
        grid_weight = probs.ranging + probs.consolidating
        mr_weight = probs.downtrend
        cash_weight = probs.strong_downtrend

        # Grid hysteresis: boost grid if already active
        if has_open_grid and grid_weight > 0.15:
            grid_weight *= 1.3

        # Cash preservation only activates strongly for strong downtrends
        if probs.strong_downtrend < 0.3:
            # Redistribute cash weight to other strategies
            trend_weight += cash_weight * 0.3
            mr_weight += cash_weight * 0.5
            grid_weight += cash_weight * 0.2
            cash_weight = 0.0

        # Normalize
        total = trend_weight + grid_weight + mr_weight + cash_weight
        if total <= 0:
            return StrategyAllocation(trend_following=1.0)

        return StrategyAllocation(
            trend_following=trend_weight / total,
            grid_trading=grid_weight / total,
            mean_reversion=mr_weight / total,
            cash_preservation=cash_weight / total,
        )
