"""Strategy engine: regime -> strategy. Copy for Research Camp_B."""

import logging
from typing import Dict, Any, Optional

from constants import Colors

logger = logging.getLogger(__name__)


class StrategyEngine:
    REGIME_STRATEGY_MAP = {
        "strong_uptrend": "trend_following",
        "uptrend": "trend_following",
        "ranging": "grid_trading",
        "consolidating": "grid_trading",
        "downtrend": "mean_reversion",
        "strong_downtrend": "cash_preservation",
    }

    def select_strategy(
        self,
        regime: str,
        analysis: Dict[str, Any],
        has_open_grid: bool = False,
    ) -> str:
        if has_open_grid and regime in ("ranging", "consolidating", "unknown"):
            return "grid_trading"
        if has_open_grid and regime in ("strong_uptrend", "strong_downtrend"):
            logger.debug("Regime shifted to %s", regime)
        strategy = self.REGIME_STRATEGY_MAP.get(regime, "trend_following")
        if strategy == "mean_reversion":
            indicators = analysis.get("indicators", {})
            rsi = indicators.get("rsi")
            rsi_val = rsi.value if rsi else 50
            if rsi_val > 35:
                strategy = "cash_preservation"
        vol_pct = analysis.get("volatility_pct", 0)
        if vol_pct > 8.0 and strategy == "grid_trading":
            strategy = "trend_following"
        return strategy

    def get_strategy_params(
        self,
        strategy: str,
        analysis: Dict[str, Any],
    ) -> Dict[str, Any]:
        indicators = analysis.get("indicators", {})
        if strategy == "grid_trading":
            donchian = indicators.get("donchian") or indicators.get("donchian_20") or {}
            atr_result = indicators.get("atr")
            atr_val = atr_result if isinstance(atr_result, (int, float)) else 0
            return {
                "upper_bound": donchian.get("upper", 0),
                "lower_bound": donchian.get("lower", 0),
                "atr": atr_val,
                "regime": analysis.get("regime", "unknown"),
            }
        elif strategy == "mean_reversion":
            rsi = indicators.get("rsi")
            bb = indicators.get("bollinger")
            volume = indicators.get("volume")
            return {
                "rsi": rsi.value if rsi else 50,
                "bb_pct_b": bb.details.get("pct_b", 0.5) if bb else 0.5,
                "bb_middle": bb.details.get("middle", None) if bb else None,
                "volume_ratio": volume.details.get("volume_ratio", 1.0) if volume else 1.0,
                "regime": analysis.get("regime", "unknown"),
            }
        elif strategy == "trend_following":
            return {
                "regime": analysis.get("regime", "unknown"),
                "confidence": analysis.get("confidence", 0.5),
                "signal": analysis.get("signal", "neutral"),
            }
        return {"regime": analysis.get("regime", "unknown")}
