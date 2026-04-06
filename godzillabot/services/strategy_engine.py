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

from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class StrategyEngine:
    """Selects the optimal trading strategy based on market regime and conditions."""

    # FUTURE_RESEARCH [MEDIUM — GATE]:
    # Add 'btc_accumulation' strategy for strong_downtrend + on-chain gate.
    # When supply_in_profit < 45% AND regime == 'strong_downtrend', zone-weighted BTC
    # DCA (see research/satstack_engine_archive.py) outperforms cash_preservation by
    # accumulating at cycle lows rather than sitting idle.
    # Concrete implementation sketch: new AccumulationStrategy class (~150 lines)
    #   mapping to a new 'btc_accumulation' entry here; references supply_in_profit
    #   from a daily on-chain data fetch (see Research/research_and_integration.md).
    # Gate: only after on-chain supply_in_profit data pipeline is built and returns
    #   live data for ≥7 consecutive days without error.
    # Do NOT implement until the gate condition is met.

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

        # Confidence check: only do mean reversion if we see strong signals
        if strategy == 'mean_reversion':
            indicators = analysis.get('indicators', {})
            rsi = indicators.get('rsi')
            bb = indicators.get('bollinger')

            # Only enter mean reversion if RSI is truly extreme
            rsi_val = rsi.value if rsi else 50
            if rsi_val > 30:
                # RSI not extreme enough for mean reversion, fall back
                strategy = 'cash_preservation'

        # Volatility check: extremely high volatility -> reduce risk
        vol_pct = analysis.get('volatility_pct', 0)
        if vol_pct > 8.0 and strategy == 'grid_trading':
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
            atr_result = indicators.get('atr')
            atr_val = atr_result if isinstance(atr_result, (int, float)) else 0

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
