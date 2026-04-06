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
from typing import Dict, Any, Optional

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
