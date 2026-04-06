"""Market data fetching, caching, and distribution service.

Supports two data sources:
  - REST API polling (default fallback, always available)
  - WebSocket v2 real-time feed (sub-second updates when connected)

The WebSocket feed is optional. When available, `get_realtime_price()`
returns instant data from the in-memory cache. When unavailable, the
service transparently falls back to REST polling.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from decimal import Decimal

from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.entities import MarketData
from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.persistence.repositories import MarketDataRepository
from godzillabot.services.websocket_feed import KrakenWebSocketFeed
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class MarketDataService:
    """Fetches and caches market data from exchange with optional WebSocket."""

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        market_repo: MarketDataRepository,
        ws_feed: Optional[KrakenWebSocketFeed] = None,
    ):
        self._exchange = exchange
        self._market_repo = market_repo
        self._ws_feed = ws_feed
        self._price_cache: Dict[str, MarketData] = {}
        self._ohlcv_cache: Dict[str, List[List[float]]] = {}
        self._MAX_OHLCV_CACHE_ENTRIES = 50

    @property
    def ws_feed(self) -> Optional[KrakenWebSocketFeed]:
        """Access the WebSocket feed (may be None)."""
        return self._ws_feed

    async def get_realtime_price(self, symbol: str) -> Optional[MarketData]:
        """Get real-time price from WebSocket cache, falling back to REST.

        This is the preferred method for fast reads (position monitor,
        grid trading). It avoids a REST API call when WebSocket data
        is available.

        Args:
            symbol: Trading pair (e.g., 'BTC/USD').

        Returns:
            MarketData if available, otherwise None.
        """
        # Try WebSocket first
        if self._ws_feed and self._ws_feed.connected:
            tick = await self._ws_feed.get_price(symbol)
            if tick:
                try:
                    bid = float(tick.get("bid", 0))
                    ask = float(tick.get("ask", 0))
                    last = float(tick.get("last", 0))
                    # Validate that key prices are positive before using
                    if bid <= 0 or ask <= 0 or last <= 0:
                        logger.warning(
                            f"[MarketData] Skipping WS tick for {symbol}: "
                            f"invalid prices (bid={bid}, ask={ask}, last={last})"
                        )
                        # Fall through to REST cache / API below
                    else:
                        pair = TradingPair.from_symbol(symbol)
                        md = MarketData(
                            pair=pair,
                            timestamp=datetime.now(timezone.utc),
                            bid=Price(bid),
                            ask=Price(ask),
                            last=Price(last),
                            volume=Quantity(float(tick.get("volume", 0))),
                            high_24h=Price(float(tick.get("high", 0))),
                            low_24h=Price(float(tick.get("low", 0))),
                            vwap_24h=Price(float(tick.get("vwap", 0))),
                        )
                        self._price_cache[symbol] = md
                        return md
                except Exception as e:
                    logger.debug(f"WS price parse error for {symbol}: {e}")

        # Fallback to REST cache (with staleness check)
        stale_data = None
        if symbol in self._price_cache:
            cached = self._price_cache[symbol]
            age = datetime.now(timezone.utc) - cached.timestamp
            if age > timedelta(minutes=5):
                logger.warning(
                    f"[MarketData] Cached data for {symbol} is stale "
                    f"(age: {age.total_seconds():.0f}s), forcing REST refresh"
                )
                stale_data = cached  # keep as last resort if REST also fails
            else:
                return cached

        # Fallback to REST API call
        try:
            pair = TradingPair.from_symbol(symbol)
            data = await self._exchange.get_market_data(pair)
            self._price_cache[symbol] = data
            return data
        except Exception as e:
            logger.debug(f"REST price fetch failed for {symbol}: {e}")
            if stale_data:
                logger.warning(f"[MarketData] REST failed for {symbol}, returning stale cache")
                return stale_data
            return None

    def get_order_book_imbalance(self, symbol: str, depth: int = 10) -> float:
        """Get bid/ask imbalance from WebSocket order book.

        Args:
            symbol: Trading pair.
            depth: Number of levels to consider.

        Returns:
            Imbalance ratio (>1 = buy pressure, <1 = sell pressure, 1.0 = neutral/no data).
        """
        if self._ws_feed and self._ws_feed.connected:
            return self._ws_feed.get_bid_ask_imbalance(symbol, depth)
        return 1.0  # neutral when no WS data

    def get_spread_info(self, symbol: str) -> Optional[dict]:
        """Get current bid/ask spread from WebSocket ticker.

        Returns:
            Dict with bid, ask, spread, spread_pct, or None.
        """
        if self._ws_feed and self._ws_feed.connected:
            return self._ws_feed.get_spread(symbol)
        return None

    async def fetch_prices(self, pairs: List[str]) -> Dict[str, MarketData]:
        """Fetch current prices for all configured trading pairs.

        Uses WebSocket data when available, otherwise falls back to REST.

        Args:
            pairs: List of pair symbols (e.g., ['ADA/USD', 'BTC/USD']).

        Returns:
            Dict mapping pair symbol to MarketData.
        """
        results = {}

        # If WebSocket is connected, try to serve from cache first
        ws_hits = set()
        if self._ws_feed and self._ws_feed.connected:
            for symbol in pairs:
                md = await self.get_realtime_price(symbol)
                if md:
                    results[symbol] = md
                    ws_hits.add(symbol)

        # REST fetch for any pairs not served by WebSocket
        rest_pairs = [s for s in pairs if s not in ws_hits]
        for symbol in rest_pairs:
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
                # Move to end on access (LRU behavior: delete and re-insert)
                if cache_key in self._ohlcv_cache:
                    del self._ohlcv_cache[cache_key]
                self._ohlcv_cache[cache_key] = candles
                # Evict least-recently-used entries if cache is too large
                while len(self._ohlcv_cache) > self._MAX_OHLCV_CACHE_ENTRIES:
                    oldest_key = next(iter(self._ohlcv_cache))
                    del self._ohlcv_cache[oldest_key]

                # Save to DB
                try:
                    tp = TradingPair.from_symbol(pair)
                    await self._market_repo.save_ohlcv(tp, timeframe, candles)
                except Exception as e:
                    logger.debug(f"Failed to save OHLCV for {pair}: {e}")

            return candles or []
        except Exception as e:
            logger.warning(f"Failed to fetch OHLCV for {pair} ({timeframe}): {e}")
            cached = self._ohlcv_cache.get(cache_key, [])
            if cached:
                # Move to end on access (LRU behavior)
                del self._ohlcv_cache[cache_key]
                self._ohlcv_cache[cache_key] = cached
                logger.info(f"Using cached OHLCV for {pair} ({len(cached)} candles)")
            return cached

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
