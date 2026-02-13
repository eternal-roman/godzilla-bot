"""Market data fetching, caching, and distribution service."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from decimal import Decimal

from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.core.entities import MarketData
from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.persistence.repositories import MarketDataRepository
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class MarketDataService:
    """Fetches and caches market data from exchange."""

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        market_repo: MarketDataRepository,
    ):
        self._exchange = exchange
        self._market_repo = market_repo
        self._price_cache: Dict[str, MarketData] = {}
        self._ohlcv_cache: Dict[str, List[List[float]]] = {}

    async def fetch_prices(self, pairs: List[str]) -> Dict[str, MarketData]:
        """Fetch current prices for all configured trading pairs.

        Args:
            pairs: List of pair symbols (e.g., ['ADA/USD', 'BTC/USD']).

        Returns:
            Dict mapping pair symbol to MarketData.
        """
        results = {}
        for symbol in pairs:
            try:
                pair = TradingPair.from_symbol(symbol)
                data = await self._exchange.get_market_data(pair)
                results[symbol] = data
                self._price_cache[symbol] = data

                # Save to DB for historical tracking
                try:
                    await self._market_repo.save(data)
                except Exception as e:
                    logger.debug(f"Failed to save market data for {symbol}: {e}")

            except Exception as e:
                logger.warning(f"Failed to fetch price for {symbol}: {e}")
                # Use cached data if available
                if symbol in self._price_cache:
                    results[symbol] = self._price_cache[symbol]

        return results

    async def fetch_ohlcv(
        self, pair: str, timeframe: str = '4h', limit: int = 100,
    ) -> List[List[float]]:
        """Fetch OHLCV candlestick data for a trading pair.

        Args:
            pair: Trading pair symbol.
            timeframe: Candle timeframe.
            limit: Number of candles.

        Returns:
            List of [timestamp, open, high, low, close, volume] candles.
        """
        cache_key = f"{pair}_{timeframe}"
        try:
            candles = await self._exchange.fetch_ohlcv(pair, timeframe, limit=limit)
            if candles:
                self._ohlcv_cache[cache_key] = candles

                # Save to DB
                try:
                    tp = TradingPair.from_symbol(pair)
                    await self._market_repo.save_ohlcv(tp, timeframe, candles)
                except Exception as e:
                    logger.debug(f"Failed to save OHLCV for {pair}: {e}")

            return candles or []
        except Exception as e:
            logger.warning(f"Failed to fetch OHLCV for {pair} ({timeframe}): {e}")
            return self._ohlcv_cache.get(cache_key, [])

    def get_cached_price(self, pair: str) -> Optional[Price]:
        """Get last cached price for a pair."""
        data = self._price_cache.get(pair)
        return data.last if data else None

    def get_all_cached_prices(self) -> Dict[str, Price]:
        """Get all cached prices."""
        return {sym: data.last for sym, data in self._price_cache.items()}

    async def get_balances(self) -> Dict[str, float]:
        """Get account balances from exchange."""
        return await self._exchange.get_balance()
