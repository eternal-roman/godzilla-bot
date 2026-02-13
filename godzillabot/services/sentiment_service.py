"""Sentiment data service: Fear & Greed Index for market context.

Fetches the Crypto Fear & Greed Index from CoinyBubble (primary)
with fallback to Alternative.me. No API key required for either.

The Fear & Greed Index ranges from 0 (Extreme Fear) to 100 (Extreme Greed).
Historical analysis shows:
  - Extreme Fear (0-25): often precedes bounces/recoveries
  - Fear (25-45): cautious market, potential accumulation zone
  - Greed (45-75): healthy bullish sentiment
  - Extreme Greed (75-100): often precedes corrections
"""

import asyncio
import logging
from typing import Dict, Any, Optional

import aiohttp

from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class SentimentService:
    """Fetches Fear & Greed Index and market sentiment data."""

    COINYBUBBLE_URL = "https://api.coinybubble.com/v1/latest"
    ALTERNATIVE_URL = "https://api.alternative.me/fng/"
    REQUEST_TIMEOUT = 10  # seconds

    def __init__(self):
        self._cached_data: Optional[Dict[str, Any]] = None
        self._last_fetch_time: float = 0

    async def get_fear_greed(self) -> Dict[str, Any]:
        """Fetch the current Fear & Greed Index with fallback.

        Returns:
            Dict with keys:
                'value': float (0-100)
                'previous': float or None
                'classification': str ('Extreme Fear', 'Fear', 'Greed', 'Extreme Greed')
                'source': str ('coinybubble' or 'alternative.me')
                'available': bool

            Returns a neutral default if both sources fail.
        """
        timeout = aiohttp.ClientTimeout(total=self.REQUEST_TIMEOUT)

        # Try CoinyBubble (primary)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(self.COINYBUBBLE_URL) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        result = {
                            'value': float(data.get('actual_value', 50)),
                            'previous': float(data.get('previous_value', 50)),
                            'classification': self._classify(float(data.get('actual_value', 50))),
                            'source': 'coinybubble',
                            'available': True,
                        }
                        self._cached_data = result
                        logger.debug(
                            f"[Sentiment] CoinyBubble F&G: "
                            f"{result['value']:.1f} ({result['classification']})"
                        )
                        return result
        except Exception as e:
            logger.debug(f"[Sentiment] CoinyBubble failed: {e}")

        # Fallback to Alternative.me
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(self.ALTERNATIVE_URL) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        items = data.get('data', [])
                        if items:
                            val = int(items[0].get('value', 50))
                            result = {
                                'value': float(val),
                                'previous': None,
                                'classification': items[0].get(
                                    'value_classification',
                                    self._classify(val),
                                ),
                                'source': 'alternative.me',
                                'available': True,
                            }
                            self._cached_data = result
                            logger.debug(
                                f"[Sentiment] Alternative.me F&G: "
                                f"{result['value']:.1f} ({result['classification']})"
                            )
                            return result
        except Exception as e:
            logger.debug(f"[Sentiment] Alternative.me failed: {e}")

        # Both failed -- return cached or neutral
        if self._cached_data:
            logger.warning(
                f"{Colors.WARNING}[Sentiment]{Colors.RESET} "
                f"Both APIs failed, using cached data"
            )
            return self._cached_data

        logger.warning(
            f"{Colors.WARNING}[Sentiment]{Colors.RESET} "
            f"Sentiment data unavailable, returning neutral"
        )
        return {
            'value': 50.0,
            'previous': None,
            'classification': 'Neutral',
            'source': 'default',
            'available': False,
        }

    @staticmethod
    def _classify(value: float) -> str:
        """Classify Fear & Greed Index value into a category.

        Args:
            value: F&G index value (0-100).

        Returns:
            Classification string.
        """
        if value <= 25:
            return 'Extreme Fear'
        elif value <= 45:
            return 'Fear'
        elif value <= 75:
            return 'Greed'
        return 'Extreme Greed'

    def format_for_prompt(self, data: Dict[str, Any]) -> str:
        """Format sentiment data for inclusion in AI prompts.

        Args:
            data: Sentiment dict from get_fear_greed().

        Returns:
            Formatted string for AI context.
        """
        if not data.get('available', False):
            return "  Sentiment data unavailable."

        lines = [
            f"  Fear & Greed Index: {data['value']:.0f}/100 "
            f"({data['classification']})",
        ]

        if data.get('previous') is not None:
            change = data['value'] - data['previous']
            direction = 'rising' if change > 0 else 'falling' if change < 0 else 'stable'
            lines.append(f"  Trend: {direction} (prev: {data['previous']:.0f})")

        # Historical context
        val = data['value']
        if val <= 25:
            lines.append(
                "  Context: Extreme fear historically precedes bounces. "
                "Contrarian signal: potential buying opportunity."
            )
        elif val <= 45:
            lines.append(
                "  Context: Fear zone. Markets cautious but not panicking. "
                "Watch for accumulation patterns."
            )
        elif val <= 75:
            lines.append(
                "  Context: Greed zone. Bullish sentiment supports upward momentum. "
                "Monitor for overextension."
            )
        else:
            lines.append(
                "  Context: Extreme greed historically precedes corrections. "
                "Contrarian signal: potential selling/tightening stops."
            )

        lines.append(f"  Source: {data.get('source', 'unknown')}")
        return "\n".join(lines)
