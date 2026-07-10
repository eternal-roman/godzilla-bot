"""Real-time Kraken market data via WebSocket v2.

Provides sub-second price updates and Level 2 order book data using
the python-kraken-sdk SpotWSClient. Caches latest ticker and book
snapshots in memory for fast reads by the trading loop and position
monitor without additional API calls.
"""

import asyncio
import logging
import zlib
from typing import Callable, Dict, List, Optional, Awaitable

from constants import Colors

logger = logging.getLogger(__name__)


class KrakenWebSocketFeed:
    """Real-time Kraken market data via WebSocket v2.

    Maintains in-memory caches of ticker and order book data that are
    updated by the WebSocket stream and read by trading components.
    """

    MAX_RECONNECT_DELAY = 300.0  # 5 minutes ceiling for backoff
    MAX_RECONNECT_ATTEMPTS = 50  # give up after this many tries

    def __init__(self):
        self._ws_client = None
        self._price_cache: Dict[str, dict] = {}   # symbol -> ticker data
        self._book_cache: Dict[str, dict] = {}     # symbol -> orderbook
        self._lock = asyncio.Lock()
        self._callbacks: List[Callable[[dict], Awaitable[None]]] = []
        self._connected = False
        self._subscribed_symbols: List[str] = []
        self._reconnect_task: Optional[asyncio.Task] = None
        self._book_depth: int = 25

    @property
    def connected(self) -> bool:
        """Whether the WebSocket connection is currently active."""
        return self._connected

    async def start(
        self,
        symbols: List[str],
        book_depth: int = 25,
    ) -> None:
        """Connect to Kraken WebSocket v2 and subscribe to market data.

        Args:
            symbols: List of trading pair symbols (e.g., ['BTC/USD', 'ADA/USD']).
            book_depth: Number of order book levels (10, 25, 100, 500, 1000).
        """
        self._subscribed_symbols = symbols
        self._book_depth = book_depth

        try:
            from kraken.spot import SpotWSClient

            self._ws_client = SpotWSClient(callback=self._on_message)
            await self._ws_client.start()

            # Subscribe to ticker for each symbol with bbo event trigger
            await self._ws_client.subscribe(
                params={"channel": "ticker", "symbol": symbols, "event_trigger": "bbo"}
            )

            # Subscribe to order book at specified depth
            await self._ws_client.subscribe(
                params={"channel": "book", "symbol": symbols, "depth": book_depth}
            )

            self._connected = True
            logger.info(
                f"{Colors.SUCCESS}[WebSocket]{Colors.RESET} "
                f"Connected to Kraken WS v2 | "
                f"Symbols: {', '.join(symbols)} | Book depth: {book_depth}"
            )

        except ImportError:
            logger.warning(
                f"{Colors.WARNING}[WebSocket]{Colors.RESET} "
                f"python-kraken-sdk not installed. "
                f"WebSocket feed unavailable -- using REST fallback."
            )
        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[WebSocket]{Colors.RESET} "
                f"Failed to connect: {e}"
            )
            # Schedule reconnect only if we are NOT already inside the
            # reconnect loop. The reconnect loop calls start() directly,
            # so a naive schedule here would spawn nested reconnect
            # tasks on every failed attempt (F-18).
            if self._reconnect_task is None or self._reconnect_task.done():
                self._schedule_reconnect()

    async def stop(self) -> None:
        """Disconnect from the WebSocket."""
        self._connected = False
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.debug(f"Reconnect task cleanup error (non-critical): {e}")
        self._reconnect_task = None
        if self._ws_client:
            try:
                # stop() is synchronous in python-kraken-sdk v3.x
                self._ws_client.stop()
            except Exception as e:
                logger.debug(f"WebSocket close error (non-critical): {e}")
            self._ws_client = None
        logger.info(
            f"{Colors.SYSTEM}[WebSocket]{Colors.RESET} Disconnected"
        )

    async def _on_message(self, message: dict) -> None:
        """Handle incoming WebSocket messages.

        Routes ticker and book updates to the appropriate caches.
        Silently ignores heartbeat and pong messages.
        """
        if not isinstance(message, dict):
            logger.debug(f"Dropping non-dict WebSocket message: {type(message).__name__}")
            return

        # Ignore heartbeat/pong
        method = message.get("method", "")
        if method == "pong":
            return
        channel = message.get("channel", "")
        if channel == "heartbeat":
            return

        if channel == "ticker" and "data" in message:
            for tick in message["data"]:
                symbol = tick.get("symbol", "")
                if symbol:
                    async with self._lock:
                        self._price_cache[symbol] = tick
                    for cb in self._callbacks:
                        cb_name = getattr(cb, "__qualname__", None) or getattr(cb, "__name__", repr(cb))
                        try:
                            await cb(tick)
                        except Exception as e:
                            logger.error(
                                f"{Colors.ERROR}[WebSocket]{Colors.RESET} "
                                f"Ticker callback '{cb_name}' failed for {symbol}: {e}"
                            )

        elif channel == "book" and "data" in message:
            msg_type = message.get("type", "")
            for book in message["data"]:
                symbol = book.get("symbol", "")
                if not symbol:
                    continue
                async with self._lock:
                    if msg_type == "snapshot":
                        # Full snapshot -- replace entire book
                        self._book_cache[symbol] = book
                    elif msg_type == "update":
                        # Incremental update -- merge into existing
                        existing = self._book_cache.get(symbol, {})
                        self._apply_book_update(existing, book)
                        self._book_cache[symbol] = existing
                    # Verify CRC32 checksum if provided; drop cache on mismatch
                    # so the next snapshot can resync the book cleanly.
                    current = self._book_cache.get(symbol)
                    if current and current.get("checksum") is not None:
                        if not self._verify_checksum(current):
                            # Debug: frequent under load; avoid flooding Logs UI
                            logger.debug(
                                f"[WebSocket] Book checksum mismatch on {symbol} "
                                f"-- clearing cache, resync required"
                            )
                            self._book_cache.pop(symbol, None)

        elif channel == "status":
            status = message.get("data", [{}])[0] if message.get("data") else {}
            conn_status = status.get("system", "unknown")
            logger.info(
                f"{Colors.INFO}[WebSocket]{Colors.RESET} "
                f"System status: {conn_status}"
            )

    def _apply_book_update(self, existing: dict, update: dict) -> None:
        """Apply incremental book update to existing snapshot.

        Merges bid/ask level updates: qty=0 means remove the level,
        otherwise insert/update at the correct price.
        """
        for side in ("bids", "asks"):
            updates = update.get(side, [])
            if not updates:
                continue
            try:
                levels = {lvl["price"]: lvl for lvl in existing.get(side, [])}
                for lvl in updates:
                    price = lvl["price"]
                    if lvl.get("qty", 0) == 0:
                        levels.pop(price, None)
                    else:
                        levels[price] = lvl
                # Sort: bids descending, asks ascending
                reverse = (side == "bids")
                sorted_levels = sorted(
                    levels.values(), key=lambda x: x["price"], reverse=reverse
                )
                existing[side] = sorted_levels[:self._book_depth]
            except KeyError as e:
                logger.debug(
                    f"Malformed book level on {side}, missing key {e} -- skipping update"
                )

        # Update checksum and timestamp if provided
        if "checksum" in update:
            existing["checksum"] = update["checksum"]
        if "timestamp" in update:
            existing["timestamp"] = update["timestamp"]

    @staticmethod
    def _format_level_for_checksum(value) -> str:
        """Format a price or qty per Kraken WS v2 checksum spec.

        Remove the decimal point and strip leading zeros. Values such as
        "0.52123" become "52123", "1234.56" becomes "123456", and
        "0.00001200" becomes "1200".
        """
        s = str(value)
        # Strip sign if present; Kraken book values are non-negative anyway.
        if s.startswith("-"):
            s = s[1:]
        s = s.replace(".", "")
        s = s.lstrip("0")
        return s if s else "0"

    def _verify_checksum(self, book: dict) -> bool:
        """Validate a book snapshot against its Kraken CRC32 checksum.

        Per Kraken WS v2 spec, the checksum is computed by concatenating
        the first 10 bid levels followed by the first 10 ask levels. Each
        level contributes its price string followed by its qty string,
        both with the decimal point removed and leading zeros stripped.
        The ASCII encoding of the resulting string is fed to CRC32 and
        compared to the unsigned 32-bit checksum provided by Kraken.
        """
        expected = book.get("checksum")
        if expected is None:
            return True
        try:
            expected_int = int(expected)
        except (TypeError, ValueError):
            return True

        bids = book.get("bids", [])[:10]
        asks = book.get("asks", [])[:10]
        # Need a full top-of-book to verify; incomplete depth cannot be
        # checked against a checksum produced over the top 10 levels.
        if len(bids) < 10 or len(asks) < 10:
            return True

        parts: List[str] = []
        for lvl in bids:
            parts.append(self._format_level_for_checksum(lvl.get("price", 0)))
            parts.append(self._format_level_for_checksum(lvl.get("qty", 0)))
        for lvl in asks:
            parts.append(self._format_level_for_checksum(lvl.get("price", 0)))
            parts.append(self._format_level_for_checksum(lvl.get("qty", 0)))

        payload = "".join(parts).encode("ascii", errors="ignore")
        computed = zlib.crc32(payload) & 0xFFFFFFFF
        return computed == (expected_int & 0xFFFFFFFF)

    async def get_price(self, symbol: str) -> Optional[dict]:
        """Get the latest ticker data for a symbol.

        Args:
            symbol: Trading pair (e.g., 'BTC/USD').

        Returns:
            Ticker dict with bid, ask, last, volume, etc., or None.
        """
        async with self._lock:
            return self._price_cache.get(symbol)

    async def get_book(self, symbol: str) -> Optional[dict]:
        """Get the latest order book snapshot for a symbol.

        Returns a shallow copy (with copied bid/ask lists) so callers can
        iterate without racing concurrent WebSocket updates that mutate
        the cached book in place.

        Args:
            symbol: Trading pair.

        Returns:
            Book dict with bids and asks arrays, or None.
        """
        async with self._lock:
            book = self._book_cache.get(symbol)
            if book is None:
                return None
            return {
                "bids": list(book.get("bids", [])),
                "asks": list(book.get("asks", [])),
                "checksum": book.get("checksum"),
                "timestamp": book.get("timestamp"),
                "symbol": book.get("symbol", symbol),
            }

    async def get_bid_ask_imbalance(self, symbol: str, depth: int = 10) -> float:
        """Compute bid/ask volume imbalance from L2 order book.

        Values > 1.0 indicate buy pressure (more bid volume than ask).
        Values < 1.0 indicate sell pressure.
        Value of 1.0 is neutral or no data available.

        Args:
            symbol: Trading pair.
            depth: Number of levels to consider (default 10).

        Returns:
            Bid/ask volume ratio.
        """
        async with self._lock:
            book = self._book_cache.get(symbol)
        if not book:
            return 1.0

        bids = book.get("bids", [])[:depth]
        asks = book.get("asks", [])[:depth]

        bid_vol = sum(float(lvl.get("qty", 0)) for lvl in bids)
        ask_vol = sum(float(lvl.get("qty", 0)) for lvl in asks)

        # Either side at zero volume is degenerate data, not "max pressure"
        # in one direction. Treat both symmetrically as neutral so downstream
        # decisions don't see a spurious 0.0 or infinite ratio.
        if ask_vol <= 0 or bid_vol <= 0:
            return 1.0
        return bid_vol / ask_vol

    async def get_spread(self, symbol: str) -> Optional[dict]:
        """Get current bid/ask spread from cached ticker.

        Returns:
            Dict with 'bid', 'ask', 'spread', 'spread_pct', or None.
        """
        async with self._lock:
            tick = self._price_cache.get(symbol)
        if not tick:
            return None
        bid = float(tick.get("bid", 0))
        ask = float(tick.get("ask", 0))
        if bid <= 0 or ask <= 0:
            return None
        mid = (bid + ask) / 2
        spread = ask - bid
        spread_pct = (spread / mid) * 100 if mid > 0 else 0
        return {
            "bid": bid,
            "ask": ask,
            "spread": spread,
            "spread_pct": spread_pct,
        }

    def _schedule_reconnect(self, delay: float = 5.0) -> None:
        """Schedule a reconnection attempt after a delay."""
        if self._reconnect_task and not self._reconnect_task.done():
            return
        self._reconnect_task = asyncio.create_task(
            self._reconnect_loop(delay)
        )

    async def _reconnect_loop(self, initial_delay: float = 5.0) -> None:
        """Attempt to reconnect with exponential backoff."""
        delay = initial_delay
        max_delay = self.MAX_RECONNECT_DELAY
        max_attempts = self.MAX_RECONNECT_ATTEMPTS
        attempt = 0

        while not self._connected and attempt < max_attempts:
            attempt += 1
            logger.info(
                f"{Colors.WARNING}[WebSocket]{Colors.RESET} "
                f"Reconnecting in {delay:.0f}s..."
            )
            await asyncio.sleep(delay)
            try:
                await self.start(self._subscribed_symbols, self._book_depth)
                if self._connected:
                    return
            except Exception as e:
                logger.warning(
                    f"{Colors.WARNING}[WebSocket]{Colors.RESET} "
                    f"Reconnect failed: {e}"
                )
            delay = min(delay * 2, max_delay)

        if not self._connected:
            logger.error(
                f"{Colors.ERROR}[WebSocket]{Colors.RESET} "
                f"Gave up reconnecting after {max_attempts} attempts. "
                f"Falling back to REST-only mode."
            )
