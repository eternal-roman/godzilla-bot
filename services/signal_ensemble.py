"""Ensemble signal weighting by rolling Sharpe ratio.

Combines multiple signal sources (technical, AI, sentiment, etc.)
using accuracy-weighted averaging. Sources that produce better
risk-adjusted returns get higher weight; sources with negative
rolling Sharpe are excluded entirely.

This replaces the fixed hierarchy where AI confidence is used
directly. Instead, each source's historical accuracy determines
its contribution to the final decision.
"""

import logging
import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from persistence.database import Database

logger = logging.getLogger(__name__)


@dataclass
class SignalSourceResult:
    """A signal from one source."""
    source_name: str      # 'technical', 'ai', 'mean_reversion', 'sentiment'
    direction: str        # 'bullish', 'bearish', 'neutral'
    strength: float       # 0.0 to 1.0


@dataclass
class EnsembleResult:
    """Blended output from the ensemble."""
    direction: str
    confidence: float
    source_weights: Dict[str, float]
    dominant_source: str
    agreement_pct: float


class SignalEnsemble:
    """Weights signal sources by rolling Sharpe ratio."""

    def __init__(
        self,
        window_size: int = 50,
        min_observations: int = 10,
    ):
        self._window = window_size
        self._min_obs = min_observations
        # Per-source tracking: deque of (predicted_direction, actual_return_pct)
        self._history: Dict[str, deque] = {}

    def blend(self, signals: List[SignalSourceResult]) -> EnsembleResult:
        """Combine multiple signal sources using Sharpe-weighted averaging.

        Each source's signal is converted to a numeric score:
          bullish = +strength, bearish = -strength, neutral = 0
        These are weighted by each source's rolling Sharpe ratio
        (softmax over positive Sharpes).

        Returns:
            EnsembleResult with weighted direction and confidence.
        """
        if not signals:
            return EnsembleResult(
                direction='neutral', confidence=0.0,
                source_weights={}, dominant_source='none',
                agreement_pct=0.0,
            )

        weights = self.get_weights()
        source_names = [s.source_name for s in signals]

        # Compute weighted score
        weighted_score = 0.0
        total_weight = 0.0
        contributions: Dict[str, float] = {}

        for sig in signals:
            w = weights.get(sig.source_name, 1.0 / max(1, len(signals)))
            score = sig.strength if sig.direction == 'bullish' else (
                -sig.strength if sig.direction == 'bearish' else 0.0
            )
            weighted_score += score * w
            total_weight += w
            contributions[sig.source_name] = score * w

        # Normalize
        if total_weight > 0:
            weighted_score /= total_weight

        # Determine direction and confidence
        if weighted_score > 0.05:
            direction = 'bullish'
            confidence = min(1.0, abs(weighted_score))
        elif weighted_score < -0.05:
            direction = 'bearish'
            confidence = min(1.0, abs(weighted_score))
        else:
            direction = 'neutral'
            confidence = 0.0

        # Agreement: what % of sources agree with the final direction
        if direction != 'neutral':
            agreeing = sum(
                1 for s in signals if s.direction == direction
            )
            agreement_pct = agreeing / len(signals)
        else:
            agreement_pct = 0.0

        # Dominant source
        dominant = max(contributions, key=lambda k: abs(contributions[k])) if contributions else 'none'

        return EnsembleResult(
            direction=direction,
            confidence=round(confidence, 3),
            source_weights={k: round(v, 3) for k, v in weights.items() if k in source_names},
            dominant_source=dominant,
            agreement_pct=round(agreement_pct, 2),
        )

    def record_outcome(
        self,
        source_name: str,
        predicted_direction: str,
        actual_return_pct: float,
    ) -> None:
        """Record whether a source's prediction was correct.

        Called after a trade closes. Tracks directional accuracy:
        if the source predicted bullish and the trade was profitable,
        that's a correct prediction.
        """
        if source_name not in self._history:
            self._history[source_name] = deque(maxlen=self._window)

        self._history[source_name].append({
            'direction': predicted_direction,
            'return_pct': actual_return_pct,
        })

    def _compute_sharpe(self, source_name: str) -> float:
        """Compute rolling Sharpe for a source.

        Directional return = actual_return if direction was correct,
                            -|actual_return| if direction was wrong.
        Sharpe = mean / std of directional returns.
        """
        history = self._history.get(source_name)
        if not history or len(history) < self._min_obs:
            return 0.0

        directional_returns = []
        for h in history:
            direction = h['direction']
            ret = h['return_pct']
            if direction == 'neutral':
                directional_returns.append(0.0)
            elif (direction == 'bullish' and ret > 0) or (direction == 'bearish' and ret < 0):
                directional_returns.append(abs(ret))
            else:
                directional_returns.append(-abs(ret))

        if not directional_returns:
            return 0.0

        mean_ret = sum(directional_returns) / len(directional_returns)
        variance = sum((r - mean_ret) ** 2 for r in directional_returns) / len(directional_returns)
        std_ret = math.sqrt(variance) if variance > 0 else 0.0

        if std_ret == 0:
            return mean_ret * 10 if mean_ret > 0 else 0.0

        return mean_ret / std_ret

    def get_weights(self) -> Dict[str, float]:
        """Return current normalized weights for all tracked sources.

        Uses softmax over positive Sharpe ratios. Sources with
        negative Sharpe get zero weight. Sources with insufficient
        history get equal weight.
        """
        if not self._history:
            return {}

        sharpes = {}
        for source_name in self._history:
            sharpes[source_name] = self._compute_sharpe(source_name)

        # Filter to positive Sharpes
        positive = {k: v for k, v in sharpes.items() if v > 0}

        if not positive:
            # No source has positive Sharpe -- equal weights
            n = len(sharpes)
            return {k: 1.0 / n for k in sharpes} if n > 0 else {}

        # Softmax with temperature=2.0
        temperature = 2.0
        max_sharpe = max(positive.values())
        exp_sharpes = {
            k: math.exp((v - max_sharpe) / temperature)
            for k, v in positive.items()
        }
        total = sum(exp_sharpes.values())

        weights = {}
        for k in sharpes:
            if k in exp_sharpes:
                weights[k] = exp_sharpes[k] / total
            else:
                weights[k] = 0.0  # negative Sharpe = zero weight

        return weights

    async def save_state(self, db: Database) -> None:
        """Persist history to DB for restart survival."""
        for source_name, history in self._history.items():
            for h in history:
                try:
                    await db.execute(
                        "INSERT INTO signal_ensemble_history "
                        "(source_name, predicted_direction, actual_return_pct, timestamp) "
                        "VALUES (?, ?, ?, ?)",
                        (source_name, h['direction'], h['return_pct'],
                         datetime.now(timezone.utc).isoformat()),
                    )
                except Exception:
                    pass
        await db.commit()

    async def load_state(self, db: Database) -> None:
        """Load history from DB."""
        try:
            rows = await db.fetchall(
                "SELECT source_name, predicted_direction, actual_return_pct "
                "FROM signal_ensemble_history "
                "ORDER BY timestamp DESC LIMIT ?",
                (self._window * 10,),  # load extra to cover all sources
            )
            for r in rows:
                source = r['source_name']
                if source not in self._history:
                    self._history[source] = deque(maxlen=self._window)
                if len(self._history[source]) < self._window:
                    self._history[source].appendleft({
                        'direction': r['predicted_direction'],
                        'return_pct': r['actual_return_pct'],
                    })
            if self._history:
                logger.info(
                    f"[Ensemble] Loaded history for {len(self._history)} sources"
                )
        except Exception as e:
            logger.warning(f"[Ensemble] Failed to load state: {e}")
