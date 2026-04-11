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

import logging
import time
from typing import Dict, Any, Optional

import aiohttp

from constants import Colors

logger = logging.getLogger(__name__)

# Maximum age (seconds) for stale cached sentiment data to still be served
# as a fallback when both upstream APIs are unavailable. After this the
# service returns a fresh neutral default flagged as unavailable.
MAX_CACHE_AGE_SECONDS = 3600


class SentimentService:
    """Fetches Fear & Greed Index and market sentiment data."""

    COINYBUBBLE_URL = "https://api.coinybubble.com/v1/latest"
    ALTERNATIVE_URL = "https://api.alternative.me/fng/"
    REQUEST_TIMEOUT = 10  # seconds

    def __init__(self):
        self._cached_data: Optional[Dict[str, Any]] = None
        self._cache_timestamp: float = 0.0
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Return a lazily-created, reusable aiohttp session.

        Keeping a single connector pool across calls avoids TCP handshake
        overhead on every sentiment refresh (F-19).
        """
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.REQUEST_TIMEOUT)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self) -> None:
        """Close the underlying HTTP session."""
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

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
        session = await self._get_session()

        # Try CoinyBubble (primary)
        try:
            async with session.get(self.COINYBUBBLE_URL) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if 'actual_value' not in data or data.get('actual_value') is None:
                        # Do not silently present fake neutral data as
                        # "available" -- raise so the fallback source is tried.
                        raise ValueError(
                            "CoinyBubble response missing 'actual_value'"
                        )
                    raw_actual = data.get('actual_value')
                    actual = float(raw_actual)
                    raw_prev = data.get('previous_value')
                    if raw_prev is None:
                        previous: Optional[float] = None
                    else:
                        previous = float(raw_prev)
                    result = {
                        'value': actual,
                        'previous': previous,
                        'classification': self._classify(actual),
                        'source': 'coinybubble',
                        'available': True,
                    }
                    self._cached_data = result
                    self._cache_timestamp = time.time()
                    logger.debug(
                        f"[Sentiment] CoinyBubble F&G: "
                        f"{result['value']:.1f} ({result['classification']})"
                    )
                    return result
        except Exception as e:
            logger.debug(f"[Sentiment] CoinyBubble failed: {e}")

        # Fallback to Alternative.me (reuses the same shared session)
        try:
            async with session.get(self.ALTERNATIVE_URL) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    items = data.get('data', [])
                    if not items:
                        logger.warning(
                            f"{Colors.WARNING}[Sentiment]{Colors.RESET} "
                            f"Alternative.me response has no 'data' items, "
                            f"skipping"
                        )
                    if items:
                        raw_val = items[0].get('value')
                        if raw_val is None:
                            raise ValueError(
                                "Alternative.me response missing 'value'"
                            )
                        val = int(raw_val)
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
                        self._cache_timestamp = time.time()
                        logger.debug(
                            f"[Sentiment] Alternative.me F&G: "
                            f"{result['value']:.1f} ({result['classification']})"
                        )
                        return result
        except Exception as e:
            logger.debug(f"[Sentiment] Alternative.me failed: {e}")

        # Both failed -- return cached if still fresh, else neutral default.
        # _cache_timestamp == 0.0 means the cache was seeded directly
        # (e.g., in tests) or never written; in that case skip the TTL check.
        if self._cached_data and (
            self._cache_timestamp == 0.0
            or time.time() - self._cache_timestamp < MAX_CACHE_AGE_SECONDS
        ):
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
            # "Neutral" is an explicit "no data available" sentinel —
            # distinct from _classify(50) which returns a real bucket label.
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

