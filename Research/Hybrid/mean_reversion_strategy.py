"""Mean reversion strategy. Copy for Research Camp_B."""

import logging
from dataclasses import dataclass
from typing import Dict, Any, Optional

from constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class MeanReversionSignal:
    action: str
    confidence: float
    entry_price: float
    stop_loss_price: float
    take_profit_price: float
    reasoning: str
    position_size_multiplier: float = 0.5


class MeanReversionStrategy:
    RSI_ENTRY_THRESHOLD = 35.0
    BB_PCT_B_THRESHOLD = 0.20
    VOLUME_RATIO_THRESHOLD = 1.2
    STOP_LOSS_PCT = 0.02
    POSITION_SIZE_MULT = 0.5

    def evaluate(
        self,
        current_price: float,
        rsi: float,
        bb_pct_b: float,
        bb_middle: float,
        volume_ratio: float,
        has_position: bool = False,
    ) -> MeanReversionSignal:
        if has_position:
            return self._check_exit(current_price, bb_middle, rsi)
        rsi_met = rsi < self.RSI_ENTRY_THRESHOLD
        bb_met = bb_pct_b < self.BB_PCT_B_THRESHOLD
        vol_met = volume_ratio > self.VOLUME_RATIO_THRESHOLD
        if rsi_met and bb_met and vol_met:
            stop_loss_price = current_price * (1 - self.STOP_LOSS_PCT)
            take_profit_price = bb_middle
            rsi_depth = max(0, (self.RSI_ENTRY_THRESHOLD - rsi) / self.RSI_ENTRY_THRESHOLD)
            bb_depth = max(0, (self.BB_PCT_B_THRESHOLD - bb_pct_b) / self.BB_PCT_B_THRESHOLD)
            confidence = min(0.95, 0.60 + (rsi_depth * 0.20) + (bb_depth * 0.20))
            return MeanReversionSignal(
                action="BUY",
                confidence=confidence,
                entry_price=current_price,
                stop_loss_price=stop_loss_price,
                take_profit_price=take_profit_price,
                reasoning="MEAN REVERSION ENTRY: All conditions met.",
                position_size_multiplier=self.POSITION_SIZE_MULT,
            )
        return MeanReversionSignal(
            action="HOLD",
            confidence=0.0,
            entry_price=current_price,
            stop_loss_price=0,
            take_profit_price=0,
            reasoning="Mean reversion: conditions not met.",
        )

    def _check_exit(
        self,
        current_price: float,
        bb_middle: float,
        rsi: float,
    ) -> MeanReversionSignal:
        if current_price >= bb_middle:
            return MeanReversionSignal(
                action="SELL",
                confidence=0.80,
                entry_price=current_price,
                stop_loss_price=0,
                take_profit_price=bb_middle,
                reasoning="MEAN REVERSION EXIT: Price reached BB middle.",
            )
        return MeanReversionSignal(
            action="HOLD",
            confidence=0.0,
            entry_price=current_price,
            stop_loss_price=0,
            take_profit_price=bb_middle,
            reasoning="Holding below BB middle.",
        )
