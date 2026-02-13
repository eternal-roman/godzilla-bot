"""Dynamic pair scanner: evaluates and ranks crypto pairs by opportunity quality.

Scans a configurable watchlist, computes quick indicators, and returns
the top N pairs ranked by opportunity score. Filters out low-quality
setups (high spread, low volume, choppy price action).
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.core.value_objects import TradingPair
from godzillabot.services.technical_analysis import (
    compute_rsi, compute_macd, compute_atr, compute_volume_analysis,
)
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class PairOpportunity:
    """Scored opportunity for a trading pair."""
    pair: str
    score: float  # 0-100 overall opportunity score
    signal: str  # 'bullish', 'bearish', 'neutral'
    current_price: float
    spread_pct: float
    volume_ratio: float  # current volume vs average
    atr_pct: float  # ATR as % of price (volatility)
    rsi: Optional[float] = None
    macd_signal: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


class PairScanner:
    """Scans and ranks multiple crypto pairs for opportunity quality."""

    # Default watchlist of major Kraken pairs
    DEFAULT_WATCHLIST = [
        'ADA/USD', 'SOL/USD', 'DOT/USD', 'AVAX/USD', 'LINK/USD',
        'ATOM/USD', 'MATIC/USD', 'XRP/USD', 'ETH/USD', 'BTC/USD',
        'NEAR/USD', 'FTM/USD', 'ALGO/USD', 'MANA/USD', 'SAND/USD',
    ]

    # Minimum thresholds for quality filtering
    MAX_SPREAD_PCT = 0.5     # reject pairs with spread > 0.5%
    MIN_ATR_PCT = 0.5        # need at least 0.5% ATR for profitable moves
    MIN_VOLUME_RATIO = 0.5   # at least 50% of average volume

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        watchlist: Optional[List[str]] = None,
        top_n: int = 5,
    ):
        self._exchange = exchange
        self._watchlist = watchlist or self.DEFAULT_WATCHLIST
        self._top_n = top_n

    async def scan(self, excluded_pairs: Optional[List[str]] = None) -> List[PairOpportunity]:
        """Scan all watchlist pairs and return top opportunities.

        Args:
            excluded_pairs: Pairs to skip (already holding, etc.).

        Returns:
            List of PairOpportunity sorted by score descending, top N only.
        """
        excluded = set(excluded_pairs or [])
        candidates = [p for p in self._watchlist if p not in excluded]

        if not candidates:
            return []

        # Scan all pairs concurrently (with rate limiting)
        opportunities = []
        # Process in batches of 5 to respect rate limits
        batch_size = 5
        for i in range(0, len(candidates), batch_size):
            batch = candidates[i:i + batch_size]
            tasks = [self._evaluate_pair(pair) for pair in batch]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for pair, result in zip(batch, results):
                if isinstance(result, Exception):
                    logger.debug(f"Scanner: skip {pair}: {result}")
                elif result is not None:
                    opportunities.append(result)

            # Small delay between batches for rate limiting
            if i + batch_size < len(candidates):
                await asyncio.sleep(1.0)

        # Filter out low-quality pairs
        filtered = [
            opp for opp in opportunities
            if opp.spread_pct <= self.MAX_SPREAD_PCT
            and opp.atr_pct >= self.MIN_ATR_PCT
            and opp.volume_ratio >= self.MIN_VOLUME_RATIO
            and opp.signal != 'neutral'
        ]

        # Sort by score descending
        filtered.sort(key=lambda x: x.score, reverse=True)

        top = filtered[:self._top_n]

        if top:
            logger.info(
                f"{Colors.INFO}[Scanner]{Colors.RESET} "
                f"Scanned {len(candidates)} pairs, "
                f"{len(filtered)} passed filters, top {len(top)}:"
            )
            for opp in top:
                logger.info(
                    f" {Colors.SUBTREE}{opp.pair}: score={opp.score:.0f}/100 "
                    f"[{opp.signal.upper()}] "
                    f"spread={opp.spread_pct:.3f}% "
                    f"vol={opp.volume_ratio:.1f}x "
                    f"atr={opp.atr_pct:.2f}%"
                )
        else:
            logger.info(
                f"{Colors.INFO}[Scanner]{Colors.RESET} "
                f"Scanned {len(candidates)} pairs -- no strong opportunities found"
            )

        return top

    async def _evaluate_pair(self, pair: str) -> Optional[PairOpportunity]:
        """Evaluate a single pair for opportunity quality.

        Args:
            pair: Trading pair symbol (e.g., 'ADA/USD').

        Returns:
            PairOpportunity or None if data unavailable.
        """
        try:
            trading_pair = TradingPair.from_symbol(pair)

            # Fetch ticker for spread and current price
            market_data = await self._exchange.get_market_data(trading_pair)
            current_price = float(market_data.last.value)
            bid = float(market_data.bid.value)
            ask = float(market_data.ask.value)

            if current_price <= 0:
                return None

            spread_pct = ((ask - bid) / current_price * 100) if current_price > 0 else 999

            # Fetch OHLCV for quick indicators
            ohlcv = await self._exchange.fetch_ohlcv(pair, '4h', limit=60)
            if not ohlcv or len(ohlcv) < 30:
                return None

            closes = [c[4] for c in ohlcv]
            highs = [c[2] for c in ohlcv]
            lows = [c[3] for c in ohlcv]
            volumes = [c[5] for c in ohlcv]

            # Compute quick indicators
            rsi_result = compute_rsi(closes)
            macd_result = compute_macd(closes)
            atr_value = compute_atr(highs, lows, closes)
            vol_result = compute_volume_analysis(volumes)

            rsi_val = rsi_result.value if rsi_result else 50.0
            rsi_signal = rsi_result.signal if rsi_result else 'neutral'
            macd_signal = macd_result.signal if macd_result else 'neutral'
            atr_pct = (atr_value / current_price * 100) if atr_value and current_price > 0 else 0
            vol_ratio = vol_result.details.get('volume_ratio', 1.0) if vol_result else 1.0

            # ----------------------------------------------------------
            # Scoring system (0-100)
            # ----------------------------------------------------------
            score = 50.0  # base score

            # Signal alignment bonus (+/- 20)
            signals = [rsi_signal, macd_signal]
            bullish = sum(1 for s in signals if s == 'bullish')
            bearish = sum(1 for s in signals if s == 'bearish')
            if bullish == 2:
                score += 20  # strong bullish alignment
            elif bearish == 2:
                score += 20  # strong bearish alignment (can short or time sells)
            elif bullish > bearish:
                score += 10
            elif bearish > bullish:
                score += 10
            else:
                score -= 10  # no alignment = bad

            # Volume confirmation (+/- 15)
            if vol_ratio >= 2.0:
                score += 15  # volume surge
            elif vol_ratio >= 1.3:
                score += 10  # above average
            elif vol_ratio >= 1.0:
                score += 5
            elif vol_ratio < 0.5:
                score -= 15  # dead volume

            # RSI extremes bonus (+10 for oversold/overbought)
            if rsi_val <= 30:
                score += 10  # oversold = buy opportunity
            elif rsi_val >= 70:
                score += 5   # overbought = sell opportunity
            elif 45 <= rsi_val <= 55:
                score -= 5   # no-man's land

            # MACD crossover bonus (+10)
            if macd_result and macd_result.details.get('crossover'):
                score += 10

            # Spread penalty
            if spread_pct > 0.3:
                score -= 10
            elif spread_pct > 0.1:
                score -= 5

            # Volatility: need enough for profit but not crazy
            if 1.0 <= atr_pct <= 5.0:
                score += 5   # sweet spot
            elif atr_pct > 8.0:
                score -= 10  # too volatile
            elif atr_pct < 0.3:
                score -= 10  # too tight for profit

            # Clamp to 0-100
            score = max(0.0, min(100.0, score))

            # Determine overall signal from indicators
            if bullish > bearish:
                overall_signal = 'bullish'
            elif bearish > bullish:
                overall_signal = 'bearish'
            else:
                overall_signal = 'neutral'

            return PairOpportunity(
                pair=pair,
                score=round(score, 1),
                signal=overall_signal,
                current_price=current_price,
                spread_pct=round(spread_pct, 4),
                volume_ratio=round(vol_ratio, 2),
                atr_pct=round(atr_pct, 2),
                rsi=round(rsi_val, 2) if rsi_result else None,
                macd_signal=macd_signal,
                details={
                    'rsi': rsi_val,
                    'macd_crossover': macd_result.details.get('crossover') if macd_result else False,
                    'volume_surge': vol_ratio >= 2.0,
                },
            )

        except Exception as e:
            logger.debug(f"Scanner error for {pair}: {e}")
            return None
