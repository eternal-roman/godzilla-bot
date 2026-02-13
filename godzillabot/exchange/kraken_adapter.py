"""Kraken exchange adapter implementation using CCXT."""

import asyncio
import warnings
import time
import threading
import logging
from typing import Dict, Any, Optional, List
from decimal import Decimal
from datetime import datetime
from contextlib import asynccontextmanager

import ccxt.async_support as ccxt

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money, Volume
from godzillabot.core.entities import MarketData
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class KrakenAssetMapper:
    """Maps Kraken asset naming conventions."""

    KRAKEN_TO_STANDARD = {
        'XXBT': 'BTC', 'XBT': 'BTC',
        'XETH': 'ETH', 'XADA': 'ADA',
        'ZUSD': 'USD', 'ZEUR': 'EUR',
    }

    STANDARD_TO_KRAKEN = {v: k for k, v in KRAKEN_TO_STANDARD.items()}

    @classmethod
    def to_kraken(cls, asset: str) -> str:
        if asset == 'BTC':
            return 'XBT'
        return cls.STANDARD_TO_KRAKEN.get(asset, asset)

    @classmethod
    def from_kraken(cls, asset: str) -> str:
        base_asset = asset.split('.')[0]
        return cls.KRAKEN_TO_STANDARD.get(base_asset, base_asset)

    @classmethod
    def parse_balance_asset(cls, asset: str) -> tuple:
        parts = asset.split('.')
        base = cls.from_kraken(parts[0])
        suffix = parts[1] if len(parts) > 1 else ''
        return base, suffix


class KrakenExchangeAdapter:
    """Adapter for Kraken exchange using CCXT."""

    def __init__(self, api_key: str, api_secret: str, timeout: float = 30.0):
        self._api_key = api_key
        self._api_secret = self._fix_base64_padding(api_secret)
        self._exchange = None
        self._initialized = False
        self._closed = False
        self._timeout = timeout
        self._nonce_lock = threading.Lock()
        self._last_nonce = 0

    def _fix_base64_padding(self, secret: str) -> str:
        import base64
        secret = secret.strip()
        try:
            base64.b64decode(secret, validate=True)
            return secret
        except Exception:
            if len(secret) % 4 != 0:
                secret += "=" * (4 - (len(secret) % 4))
            try:
                base64.b64decode(secret, validate=True)
                return secret
            except Exception:
                return secret.strip()

    def _generate_nonce(self) -> int:
        with self._nonce_lock:
            current_nonce = int(time.time() * 1000)
            if current_nonce <= self._last_nonce:
                current_nonce = self._last_nonce + 1
            self._last_nonce = current_nonce
            return current_nonce

    async def initialize(self, require_auth: bool = True) -> None:
        if self._initialized:
            return
        try:
            self._exchange = ccxt.kraken({
                'apiKey': self._api_key,
                'secret': self._api_secret,
                'enableRateLimit': True,
                'rateLimit': 3000,
                'options': {
                    'adjustForTimeDifference': True,
                    'recvWindow': 10000,
                    'nonce': self._generate_nonce,
                    'timeDifference': 0,
                },
            })
            # Load markets (public endpoint -- always required)
            await asyncio.wait_for(self._exchange.load_markets(), timeout=self._timeout)

            # Verify auth with balance fetch
            try:
                await asyncio.wait_for(self._exchange.fetch_balance(), timeout=self._timeout)
                logger.info(f"{Colors.SUCCESS}[Exchange]{Colors.RESET} Kraken initialized (authenticated)")
            except Exception as auth_err:
                if require_auth:
                    raise
                logger.warning(
                    f"{Colors.WARNING}[Exchange]{Colors.RESET} "
                    f"Auth failed ({auth_err}). Public endpoints only."
                )

            self._initialized = True
        except Exception as e:
            logger.error(f"{Colors.ERROR}[Exchange]{Colors.RESET} Failed to initialize: {e}")
            await self._cleanup()
            raise

    async def _cleanup(self) -> None:
        if self._exchange and not self._closed:
            try:
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=ResourceWarning)
                    await self._exchange.close()
            except Exception:
                pass
            finally:
                self._exchange = None
                self._closed = True
                self._initialized = False

    async def close(self) -> None:
        if not self._closed:
            await self._cleanup()
            await asyncio.sleep(0.1)

    def _ensure_initialized(self):
        if not self._initialized or self._closed or not self._exchange:
            raise RuntimeError("Kraken adapter not initialized. Call initialize() first.")

    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get account balances."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(1.0 * attempt)
                balances = await asyncio.wait_for(
                    self._exchange.fetch_balance(), timeout=self._timeout
                )
                result = {}
                for asset, amount in balances.get('total', {}).items():
                    if isinstance(amount, (int, float)) and amount > 0:
                        base, suffix = KrakenAssetMapper.parse_balance_asset(asset)
                        if suffix in ('', 'F', 'M', 'B', 'S'):
                            asset_key = f"{base}.STAKED" if suffix == 'S' else base
                            result[asset_key] = result.get(asset_key, 0.0) + float(amount)
                if currency:
                    return {currency: result.get(currency, 0.0)}
                return result
            except Exception as e:
                if "Invalid nonce" in str(e) and attempt < max_retries - 1:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise

    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get current market data for a trading pair."""
        self._ensure_initialized()
        symbol = f"{pair.base}/{pair.quote}"
        ticker = await asyncio.wait_for(
            self._exchange.fetch_ticker(symbol), timeout=self._timeout
        )
        if not ticker:
            raise ValueError(f"No ticker data for {symbol}")
        for fld in ('bid', 'ask', 'last'):
            if ticker.get(fld) is None:
                raise ValueError(f"Missing {fld} in ticker for {symbol}")
        ts = datetime.now()
        if ticker.get('timestamp'):
            try:
                ts = datetime.fromtimestamp(ticker['timestamp'] / 1000)
            except (TypeError, ValueError):
                pass
        last = float(ticker['last'])
        return MarketData(
            pair=pair, timestamp=ts,
            bid=Price(ticker['bid']), ask=Price(ticker['ask']), last=Price(last),
            volume=Quantity(ticker.get('baseVolume') or ticker.get('volume') or 0),
            high_24h=Price(ticker.get('high') or last),
            low_24h=Price(ticker.get('low') or last),
            vwap_24h=Price(ticker.get('vwap') or last),
        )

    async def create_order(
        self, symbol: str, type: str, side: str, amount: float,
        price: Optional[float] = None, params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create an order on the exchange."""
        self._ensure_initialized()
        kraken_params = params or {}
        order = await asyncio.wait_for(
            self._exchange.create_order(
                symbol=symbol, type=type, side=side, amount=amount,
                price=price, params=kraken_params,
            ),
            timeout=self._timeout,
        )
        logger.info(
            f"{Colors.SUCCESS}[Order]{Colors.RESET} "
            f"{type} {side} {amount} {symbol} | id={order.get('id')}"
        )
        return order

    async def fetch_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Any]:
        """Fetch tickers for multiple symbols in a single API call.

        Args:
            symbols: Optional list of symbols. If None, fetches all available.

        Returns:
            Dict mapping symbol -> ticker dict (with 'bid', 'ask', 'last',
            'baseVolume', 'quoteVolume', etc.).
        """
        self._ensure_initialized()
        try:
            tickers = await asyncio.wait_for(
                self._exchange.fetch_tickers(symbols),
                timeout=self._timeout * 2,  # allow extra time for bulk fetch
            )
            return tickers or {}
        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[Exchange]{Colors.RESET} "
                f"fetch_tickers failed: {e}"
            )
            return {}

    async def fetch_ohlcv(
        self, symbol: str, timeframe: str = '4h',
        since: Optional[int] = None, limit: Optional[int] = None,
    ) -> List[List[float]]:
        """Fetch OHLCV candlestick data."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(1.0 * attempt)
                ohlcv = await asyncio.wait_for(
                    self._exchange.fetch_ohlcv(
                        symbol=symbol, timeframe=timeframe,
                        since=since, limit=limit or 100,
                    ),
                    timeout=self._timeout,
                )
                return ohlcv
            except Exception as e:
                if "Invalid nonce" in str(e) and attempt < max_retries - 1:
                    continue
                raise

    async def get_trade_history(
        self, symbol: Optional[str] = None,
        since: Optional[int] = None, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Get historical trades from Kraken."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(2.0 * attempt)
                trades = await asyncio.wait_for(
                    self._exchange.fetch_my_trades(symbol, since, limit),
                    timeout=self._timeout,
                )
                standardized = []
                for t in trades:
                    if '/' in t['symbol']:
                        base, quote = t['symbol'].split('/')
                        base = KrakenAssetMapper.from_kraken(base)
                        quote = KrakenAssetMapper.from_kraken(quote)
                        sym = f"{base}/{quote}"
                    else:
                        sym = t['symbol']
                    standardized.append({
                        'id': t['id'], 'order': t.get('order'), 'symbol': sym,
                        'type': t.get('type'), 'side': t['side'],
                        'amount': t['amount'], 'price': t['price'],
                        'cost': t['cost'], 'fee': t.get('fee', {}),
                        'timestamp': t['timestamp'], 'datetime': t['datetime'],
                    })
                return standardized
            except Exception as e:
                if "Invalid nonce" in str(e) and attempt < max_retries - 1:
                    continue
                raise

    async def get_trading_fees(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get trading fee structure."""
        self._ensure_initialized()
        if symbol:
            market = self._exchange.market(symbol)
            return {'maker': market['maker'], 'taker': market['taker']}
        return self._exchange.fees.get('trading', {})


@asynccontextmanager
async def managed_kraken_adapter(api_key: str, api_secret: str):
    """Context manager for Kraken adapter with guaranteed cleanup."""
    adapter = KrakenExchangeAdapter(api_key, api_secret)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=ResourceWarning)
            await adapter.initialize()
            yield adapter
    finally:
        try:
            await adapter.close()
            await asyncio.sleep(0.2)
        except Exception:
            pass
