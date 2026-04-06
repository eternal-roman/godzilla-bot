"""TVHV strategy engine: accumulation in high-value zone only, grid when ranging, else cash.

No trend_following or mean_reversion. Only: accumulation (when supply < 45% and optional
price > true_value_floor), grid_trading (when not in high-value and regime is ranging),
cash_preservation otherwise.
"""

import logging
from typing import Dict, Any

from constants import Colors

logger = logging.getLogger(__name__)


class StrategyEngine:
    """Returns accumulation | grid_trading | cash_preservation only."""

    def select_strategy(
        self,
        regime: str,
        analysis: Dict[str, Any],
        supply_high_value: bool = False,
        has_open_grid: bool = False,
    ) -> str:
        if supply_high_value:
            return "accumulation"
        if regime in ("ranging", "consolidating"):
            return "grid_trading"
        return "cash_preservation"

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
        return {"regime": analysis.get("regime", "unknown")}
