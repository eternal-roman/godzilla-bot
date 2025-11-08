"""Kraken exchange adapter implementation."""

import asyncio
import warnings
import time
import threading
from typing import Dict, Any, Optional, List
from decimal import Decimal
from datetime import datetime
from contextlib import asynccontextmanager
import ccxt.async_support as ccxt

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money, Volume
from godzillabot.core.entities import MarketData
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class KrakenAssetMapper:
    """Maps Kraken asset naming conventions."""
    
    KRAKEN_TO_STANDARD = {
        'XXBT': 'BTC', 'XBT': 'BTC',
        'XETH': 'ETH', 'XADA': 'ADA',
        'ZUSD': 'USD', 'ZEUR': 'EUR'
    }
    
    STANDARD_TO_KRAKEN = {v: k for k, v in KRAKEN_TO_STANDARD.items()}
    
    @classmethod
    def to_kraken(cls, asset: str) -> str:
        """Convert standard asset to Kraken format."""
        if asset == 'BTC':
            return 'XBT'
        return cls.STANDARD_TO_KRAKEN.get(asset, asset)
    
    @classmethod
    def from_kraken(cls, asset: str) -> str:
        """Convert Kraken asset to standard format."""
        base_asset = asset.split('.')[0]
        return cls.KRAKEN_TO_STANDARD.get(base_asset, base_asset)
    
    @classmethod
    def parse_balance_asset(cls, asset: str) -> tuple[str, str]:
        """Parse Kraken balance asset into base and suffix."""
        parts = asset.split('.')
        base = cls.from_kraken(parts[0])
        suffix = parts[1] if len(parts) > 1 else ''
        return base, suffix


class KrakenExchangeAdapter:
    """Adapter for Kraken exchange using CCXT with comprehensive resource management."""
    
    def __init__(self, api_key: str, api_secret: str, timeout: float = 30.0):
        """Initialize Kraken adapter.
        
        Args:
            api_key: Kraken API key
            api_secret: Kraken API secret
            timeout: Timeout for API calls in seconds (default 30.0)
        """
        self._api_key = api_key
        self._logger = StructuredLogger(__name__)  # Initialize logger first
        self._api_secret = self._fix_base64_padding(api_secret)  # Fix padding
        self._exchange = None
        self._initialized = False
        self._closed = False
        self._timeout = timeout  # API call timeout
        
        # Suppress Kraken close warnings during cleanup
        self._suppress_warnings = True
        
        # Nonce management for API calls
        self._nonce_lock = threading.Lock()
        self._last_nonce = 0
    
    def _fix_base64_padding(self, secret: str) -> str:
        """Fix base64 padding for Kraken API secret.
        
        Args:
            secret: Raw API secret
            
        Returns:
            API secret with proper base64 padding
        """
        import base64
        
        # Remove any whitespace
        secret = secret.strip()
        
        # Test if the secret can be decoded as-is
        try:
            base64.b64decode(secret, validate=True)
            # If it decodes successfully, return as-is
            return secret
        except Exception:
            # If decoding fails, add proper padding
            if len(secret) % 4 != 0:
                padding_needed = 4 - (len(secret) % 4)
                secret += "=" * padding_needed
            
            # Validate the result
            try:
                base64.b64decode(secret, validate=True)
                return secret
            except Exception as e:
                # If still invalid, log the issue but return the original
                self._logger.warning(f"Could not fix base64 padding for API secret: {e}")
                return secret.strip()
        
        return secret
    
    def _generate_nonce(self) -> int:
        """Generate a unique nonce for API requests.
        
        Returns:
            Unique nonce timestamp in milliseconds
        """
        with self._nonce_lock:
            # Get current timestamp in milliseconds
            current_nonce = int(time.time() * 1000)
            
            # Ensure nonce is always increasing
            if current_nonce <= self._last_nonce:
                current_nonce = self._last_nonce + 1
            
            self._last_nonce = current_nonce
            return current_nonce
    
    async def initialize(self) -> None:
        """Initialize the exchange connection."""
        if self._initialized:
            return
            
        try:
            # Create exchange instance only when needed
            self._exchange = ccxt.kraken({
                'apiKey': self._api_key,
                'secret': self._api_secret,
                'enableRateLimit': True,
                'rateLimit': 3000,  # Increased rate limit to 3 seconds
                'options': {
                    'adjustForTimeDifference': True,
                    'recvWindow': 10000,
                    'nonce': self._generate_nonce,  # Custom nonce generator
                    'timeDifference': 0  # Let CCXT handle time sync
                }
            })
            
            await asyncio.wait_for(
                self._exchange.load_markets(),
                timeout=self._timeout
            )
            await asyncio.wait_for(
                self._exchange.fetch_balance(),
                timeout=self._timeout
            )
            self._initialized = True
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Exchange]{Colors.RESET} Failed to initialize Kraken: {e}")
            # Clean up on failure
            await self._cleanup_exchange()
            raise
    
    async def _cleanup_exchange(self) -> None:
        """Internal cleanup method with warning suppression."""
        if self._exchange and not self._closed:
            try:
                # Suppress aiohttp warnings during cleanup
                if self._suppress_warnings:
                    with warnings.catch_warnings():
                        warnings.filterwarnings("ignore", category=ResourceWarning, message=".*unclosed.*")
                        warnings.filterwarnings("ignore", message=".*kraken requires to release.*")
                        await self._exchange.close()
                else:
                    await self._exchange.close()
                    
            except Exception as e:
                # Log cleanup errors but don't re-raise
                self._logger.debug(f"Exchange cleanup error (non-critical): {e}")
            finally:
                self._exchange = None
                self._closed = True
                self._initialized = False
    
    async def close(self) -> None:
        """Close exchange connection with proper resource management."""
        if self._closed:
            return
            
        try:
            self._logger.debug("Closing Kraken exchange connection...")
            await self._cleanup_exchange()
            
            # Give async operations time to complete
            await asyncio.sleep(0.1)
            
        except Exception as e:
            self._logger.warning(f"Exchange close error: {e}")
        finally:
            self._closed = True
    
    async def __aenter__(self):
        """Async context manager entry."""
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit with guaranteed cleanup."""
        await self.close()
    
    def _ensure_initialized(self):
        """Ensure the exchange is initialized before operations."""
        if not self._initialized or self._closed or not self._exchange:
            raise RuntimeError("Kraken adapter not initialized or already closed. Call initialize() first.")
    
    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get account balances with exact precision and retry logic for nonce errors."""
        self._ensure_initialized()
        max_retries = 3
        retry_delay = 1
        
        for attempt in range(max_retries):
            try:
                # Add delay between requests to prevent nonce conflicts
                if attempt > 0:
                    await asyncio.sleep(retry_delay * attempt)
                
                balances = await asyncio.wait_for(
                    self._exchange.fetch_balance(),
                    timeout=self._timeout
                )
                result = {}
                
                # Use the 'total' field which contains the actual balances
                total_balances = balances.get('total', {})
                
                for asset, balance_amount in total_balances.items():
                    if isinstance(balance_amount, (int, float)) and balance_amount > 0:
                        # Convert Kraken asset names to standard format
                        base_asset, suffix = KrakenAssetMapper.parse_balance_asset(asset)
                        
                        # Include all asset types: tradeable, staked, and others
                        if suffix in ['', 'F', 'M', 'B', 'S']:  # Added 'S' for staked assets
                            # For staked assets, use a special key to distinguish them
                            asset_key = f"{base_asset}.STAKED" if suffix == 'S' else base_asset
                            
                            if asset_key not in result:
                                result[asset_key] = 0.0
                            result[asset_key] += float(balance_amount)
                
                # Log the exact balances for debugging
                self._logger.debug(f"Raw Kraken balances: {total_balances}")
                self._logger.debug(f"Processed balances: {result}")
                
                if currency:
                    return {currency: result.get(currency, 0.0)}
                
                return result
                
            except Exception as e:
                error_msg = str(e)
                
                # Check for nonce-related errors
                if "Invalid nonce" in error_msg or "EAPI:Invalid nonce" in error_msg:
                    self._logger.warning(f"Nonce error on attempt {attempt + 1}/{max_retries}: {e}")
                    if attempt < max_retries - 1:
                        # Wait longer and regenerate nonce
                        await asyncio.sleep(retry_delay * (attempt + 1))
                        # Force nonce regeneration by updating exchange options
                        if self._exchange:
                            self._exchange.options['nonce'] = self._generate_nonce
                        continue
                    else:
                        self._logger.error(f"Failed to fetch balance after {max_retries} attempts: {e}")
                        raise
                else:
                    # Non-nonce error, don't retry
                    self._logger.error(f"Failed to fetch balance: {e}")
                    raise
        
        # This should never be reached, but just in case
        raise Exception("Unexpected error in balance fetch")
    
    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get current market data for a trading pair."""
        self._ensure_initialized()
        try:
            symbol = f"{pair.base}/{pair.quote}"
            
            # Debug logging for troubleshooting
            self._logger.debug(f"Fetching ticker for {symbol}")
            ticker = await asyncio.wait_for(
                self._exchange.fetch_ticker(symbol),
                timeout=self._timeout
            )
            
            # Validate required fields exist and are not None
            if not ticker:
                raise ValueError(f"No ticker data returned for {symbol}")
            
            # Check critical fields
            required_fields = ['bid', 'ask', 'last']
            for field in required_fields:
                if ticker.get(field) is None:
                    raise ValueError(f"Missing {field} in ticker data for {symbol}")
            
            bid = float(ticker['bid'])
            ask = float(ticker['ask'])
            last = float(ticker['last'])
            
            # Handle None timestamp from exchange
            timestamp = datetime.now()
            if ticker.get('timestamp') and ticker['timestamp'] is not None:
                try:
                    timestamp = datetime.fromtimestamp(ticker['timestamp'] / 1000)
                except (TypeError, ValueError):
                    timestamp = datetime.now()
            
            market_data = MarketData(
                pair=pair,
                timestamp=timestamp,
                bid=Price(bid),
                ask=Price(ask),
                last=Price(last),
                volume=Volume(ticker.get('baseVolume') or ticker.get('volume') or 0),
                high_24h=Price(ticker.get('high') or last),
                low_24h=Price(ticker.get('low') or last),
                vwap_24h=Price(ticker.get('vwap') or last)
            )
            
            return market_data
            
        except Exception as e:
            self._logger.error(f"Failed to fetch market data for {pair}: {e}")
            raise
    
    async def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Create an order on the exchange."""
        self._ensure_initialized()
        try:
            kraken_params = params or {}
            
            # Handle Kraken-specific order types
            if type == 'stop_loss':
                kraken_params['ordertype'] = 'stop-loss'
                if 'stopPrice' in kraken_params:
                    kraken_params['price'] = kraken_params.pop('stopPrice')
            elif type == 'take_profit':
                kraken_params['ordertype'] = 'take-profit'
            
            # Handle validation mode
            if kraken_params.get('validate'):
                kraken_params['dry_run'] = kraken_params.pop('validate')
            
            order = await asyncio.wait_for(
                self._exchange.create_order(
                    symbol=symbol,
                    type=type if type not in ['stop_loss', 'take_profit'] else 'limit',
                    side=side,
                    amount=amount,
                    price=price,
                    params=kraken_params
                ),
                timeout=self._timeout
            )
            
            self._logger.info(
                f"{Colors.SUCCESS}[Order]{Colors.RESET} {type} {side} {amount} {symbol} created",
                order_id=order.get('id')
            )
            
            return order
            
        except Exception as e:
            self._logger.error(f"Failed to create order: {e}")
            raise
    
    async def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> bool:
        """Cancel an order."""
        self._ensure_initialized()
        try:
            await asyncio.wait_for(
                self._exchange.cancel_order(order_id, symbol),
                timeout=self._timeout
            )
            self._logger.info(f"{Colors.INFO}[Order]{Colors.RESET} Order {order_id} cancelled")
            return True
        except Exception as e:
            self._logger.error(f"Failed to cancel order {order_id}: {e}")
            return False
    
    async def get_order_status(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get order status."""
        self._ensure_initialized()
        try:
            order = await asyncio.wait_for(
                self._exchange.fetch_order(order_id, symbol),
                timeout=self._timeout
            )
            return order
        except Exception as e:
            self._logger.error(f"Failed to fetch order {order_id}: {e}")
            raise
    
    async def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get open orders."""
        self._ensure_initialized()
        try:
            orders = await asyncio.wait_for(
                self._exchange.fetch_open_orders(symbol),
                timeout=self._timeout
            )
            return orders
        except Exception as e:
            self._logger.error(f"Failed to fetch open orders: {e}")
            raise
    
    async def get_trading_fees(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get trading fee structure."""
        self._ensure_initialized()
        try:
            if symbol:
                market = self._exchange.market(symbol)
                return {
                    'maker': market['maker'],
                    'taker': market['taker']
                }
            else:
                fees = self._exchange.fees['trading']
                return fees
        except Exception as e:
            self._logger.error(f"Failed to fetch trading fees: {e}")
            raise
    
    async def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = '4h',
        since: Optional[int] = None,
        limit: Optional[int] = None
    ) -> List[List[float]]:
        """Fetch OHLCV candlestick data from Kraken.
        
        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USD')
            timeframe: Timeframe ('1m', '5m', '15m', '1h', '4h', '1d', etc.)
            since: Timestamp in milliseconds to fetch from (optional)
            limit: Maximum number of candles to fetch (optional, default 100)
            
        Returns:
            List of OHLCV candles in CCXT format: [timestamp, open, high, low, close, volume]
        """
        self._ensure_initialized()
        max_retries = 3
        retry_delay = 1
        
        for attempt in range(max_retries):
            try:
                # Add delay between requests to prevent nonce conflicts
                if attempt > 0:
                    await asyncio.sleep(retry_delay * attempt)
                
                # Fetch OHLCV data using CCXT with timeout
                ohlcv = await asyncio.wait_for(
                    self._exchange.fetch_ohlcv(
                        symbol=symbol,
                        timeframe=timeframe,
                        since=since,
                        limit=limit or 100
                    ),
                    timeout=self._timeout
                )
                
                self._logger.debug(
                    f"{Colors.INFO}[OHLCV]{Colors.RESET} Fetched {len(ohlcv)} candles "
                    f"for {symbol} ({timeframe})"
                )
                
                return ohlcv
                
            except Exception as e:
                error_msg = str(e)
                
                # Check for nonce-related errors
                if "Invalid nonce" in error_msg or "EAPI:Invalid nonce" in error_msg:
                    self._logger.warning(f"Nonce error on OHLCV fetch attempt {attempt + 1}/{max_retries}: {e}")
                    if attempt < max_retries - 1:
                        await asyncio.sleep(retry_delay * (attempt + 1))
                        if self._exchange:
                            self._exchange.options['nonce'] = self._generate_nonce
                        continue
                    else:
                        self._logger.error(f"Failed to fetch OHLCV after {max_retries} attempts: {e}")
                        raise
                else:
                    # Non-nonce error, don't retry
                    self._logger.error(f"Failed to fetch OHLCV for {symbol} ({timeframe}): {e}")
                    raise
        
        # This should never be reached
        raise Exception("Unexpected error in OHLCV fetch")
    
    async def get_trade_history(self, symbol: Optional[str] = None, since: Optional[int] = None, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get historical trades from Kraken with retry logic for nonce errors.
        
        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USD')
            since: Timestamp to fetch trades since (optional)
            limit: Maximum number of trades to fetch (optional)
            
        Returns:
            List of trade dictionaries with CCXT standard format
        """
        self._ensure_initialized()
        max_retries = 3
        retry_delay = 2
        
        for attempt in range(max_retries):
            try:
                # Add delay between requests to prevent nonce conflicts
                if attempt > 0:
                    await asyncio.sleep(retry_delay * attempt)
                
                # Fetch trades from Kraken with timeout
                trades = await asyncio.wait_for(
                    self._exchange.fetch_my_trades(symbol, since, limit),
                    timeout=self._timeout
                )
                
                # Convert Kraken asset names to standard format
                standardized_trades = []
                for trade in trades:
                    # Extract symbol parts
                    if '/' in trade['symbol']:
                        base, quote = trade['symbol'].split('/')
                        base = KrakenAssetMapper.from_kraken(base)
                        quote = KrakenAssetMapper.from_kraken(quote)
                        standardized_symbol = f"{base}/{quote}"
                    else:
                        standardized_symbol = trade['symbol']
                    
                    standardized_trade = {
                        'id': trade['id'],
                        'order': trade.get('order'),
                        'symbol': standardized_symbol,
                        'type': trade.get('type'),
                        'side': trade['side'],
                        'amount': trade['amount'],
                        'price': trade['price'],
                        'cost': trade['cost'],
                        'fee': trade.get('fee', {}),
                        'timestamp': trade['timestamp'],
                        'datetime': trade['datetime'],
                        'info': trade.get('info', {})
                    }
                    standardized_trades.append(standardized_trade)
                
                self._logger.info(f"{Colors.INFO}[Trade History]{Colors.RESET} Fetched {len(standardized_trades)} trades")
                return standardized_trades
                
            except Exception as e:
                error_msg = str(e)
                
                # Check for nonce-related errors
                if "Invalid nonce" in error_msg or "EAPI:Invalid nonce" in error_msg:
                    self._logger.warning(f"Nonce error on attempt {attempt + 1}/{max_retries}: {e}")
                    if attempt < max_retries - 1:
                        # Wait longer and regenerate nonce
                        await asyncio.sleep(retry_delay * (attempt + 1))
                        # Force nonce regeneration by updating exchange options
                        if self._exchange:
                            self._exchange.options['nonce'] = self._generate_nonce
                        continue
                    else:
                        self._logger.error(f"Failed to fetch trade history after {max_retries} attempts: {e}")
                        raise
                else:
                    # Non-nonce error, don't retry
                    self._logger.error(f"Failed to fetch trade history: {e}")
                    raise
        
        # This should never be reached, but just in case
        raise Exception("Unexpected error in trade history fetch")


@asynccontextmanager
async def managed_kraken_adapter(api_key: str, api_secret: str, suppress_warnings: bool = True):
    """
    Centralized context manager for Kraken adapter with guaranteed resource cleanup.
    
    Args:
        api_key: Kraken API key
        api_secret: Kraken API secret
        suppress_warnings: Whether to suppress aiohttp cleanup warnings
        
    Yields:
        KrakenExchangeAdapter: Initialized and ready-to-use adapter
        
    Ensures:
        - Proper initialization
        - Guaranteed cleanup on exit
        - Warning suppression during cleanup
        - Exception handling
    """
    adapter = None
    try:
        # Suppress warnings during entire lifecycle if requested
        if suppress_warnings:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", category=ResourceWarning, message=".*unclosed.*")
                warnings.filterwarnings("ignore", message=".*kraken requires to release.*")
                
                adapter = KrakenExchangeAdapter(api_key, api_secret)
                adapter._suppress_warnings = True
                await adapter.initialize()
                yield adapter
        else:
            adapter = KrakenExchangeAdapter(api_key, api_secret)
            adapter._suppress_warnings = False
            await adapter.initialize()
            yield adapter
            
    except Exception as e:
        # Log and re-raise initialization errors
        import logging
        logging.getLogger(__name__).warning(f"Kraken adapter error: {e}")
        raise  # Always re-raise to prevent invalid generator state
    finally:
        if adapter:
            try:
                await adapter.close()
                # Give more time for cleanup
                await asyncio.sleep(0.2)
            except Exception as cleanup_error:
                import logging
                logging.getLogger(__name__).debug(f"Kraken cleanup error: {cleanup_error}")