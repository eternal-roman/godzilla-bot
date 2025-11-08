"""Paper trading adapter that uses live market data but simulates trading."""

from typing import Dict, Any, Optional, List
from datetime import datetime

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Volume
from godzillabot.core.entities import MarketData
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class PaperTradingAdapter:
    """Adapter that uses live market data but simulates order execution."""
    
    def __init__(self, real_exchange_adapter):
        """Initialize paper trading adapter.
        
        Args:
            real_exchange_adapter: Real exchange adapter for market data
        """
        self._real_exchange = real_exchange_adapter
        self._logger = StructuredLogger(__name__)
        
        # Paper trading balances - will be initialized from real exchange
        self._paper_balances = {}
        self._initialized_balances = False
        self._order_id_counter = 1000
        self._orders = []
        
        self._logger.info(
            f"{Colors.SUCCESS}[Paper Trading]{Colors.RESET} Initialized with Live Market Data (will sync real balances)"
        )
    
    @property
    def _exchange(self):
        """Expose the underlying CCXT exchange for OHLCV data fetching.
        
        This property allows DonchianChannelsService and other services to access
        the real Kraken CCXT exchange for fetching historical OHLCV data.
        
        Returns:
            The CCXT exchange instance from the real Kraken adapter
        """
        if hasattr(self._real_exchange, '_exchange'):
            return self._real_exchange._exchange
        return None
    
    async def initialize(self) -> None:
        """Initialize the adapter."""
        # Initialize the real exchange for market data
        await self._real_exchange.initialize()
        
        # Initialize balances from real exchange
        await self._initialize_balances_from_real_exchange()
        
        self._logger.info(
            f"{Colors.SUCCESS}[Paper Trading]{Colors.RESET} Using live Kraken market data"
        )
    
    async def _initialize_balances_from_real_exchange(self) -> None:
        """Initialize paper trading balances from real Kraken account."""
        try:
            # Get real balances from Kraken
            real_balances = await self._real_exchange.get_balance()
            
            # Copy real balances to paper trading (these will be modified for simulation)
            self._paper_balances = real_balances.copy()
            
            # Ensure we have entries for common trading currencies
            required_currencies = ['USD', 'BTC', 'ADA']
            for currency in required_currencies:
                if currency not in self._paper_balances:
                    self._paper_balances[currency] = 0.0
            
            self._initialized_balances = True
            
            # Log real balance information
            total_usd = sum(balance for currency, balance in self._paper_balances.items() if balance > 0)
            non_zero_balances = {k: v for k, v in self._paper_balances.items() if v > 0}
            
            self._logger.info(
                f"{Colors.SUCCESS}[Paper Trading]{Colors.RESET} "
                f"Synced real Kraken balances: {non_zero_balances}"
            )
            
        except Exception as e:
            self._logger.warning(
                f"{Colors.WARNING}[Paper Trading]{Colors.RESET} "
                f"Failed to sync real balances: {e}. Using fallback balances."
            )
            # Fallback to basic balances if real balances can't be fetched
            self._paper_balances = {
                'USD': 10000.0,
                'BTC': 0.0,
                'ADA': 0.0
            }
            self._initialized_balances = True
    
    async def close(self) -> None:
        """Close the adapter."""
        if self._real_exchange:
            await self._real_exchange.close()
    
    async def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = '4h',
        since: Optional[int] = None,
        limit: Optional[int] = None
    ) -> List[List[float]]:
        """Fetch OHLCV candlestick data from the real exchange.
        
        Paper trading uses live market data, so this delegates to the real exchange.
        
        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USD')
            timeframe: Timeframe ('1m', '5m', '15m', '1h', '4h', '1d', etc.)
            since: Timestamp in milliseconds to fetch from (optional)
            limit: Maximum number of candles to fetch (optional, default 100)
            
        Returns:
            List of OHLCV candles in CCXT format: [timestamp, open, high, low, close, volume]
        """
        # Delegate to real exchange - paper trading uses live data
        if hasattr(self._real_exchange, 'fetch_ohlcv'):
            return await self._real_exchange.fetch_ohlcv(symbol, timeframe, since, limit)
        elif hasattr(self._real_exchange, '_exchange') and self._real_exchange._exchange:
            # Fallback to CCXT exchange directly
            return await self._real_exchange._exchange.fetch_ohlcv(symbol, timeframe, since, limit)
        else:
            raise ValueError(f"Cannot fetch OHLCV data - exchange not properly initialized")
    
    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get LIVE market data from real exchange.
        
        Args:
            pair: Trading pair
            
        Returns:
            Live market data from Kraken
        """
        # Use real exchange for live market data
        return await self._real_exchange.get_market_data(pair)
    
    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get paper trading balance (initialized from real Kraken balances).
        
        Args:
            currency: Optional specific currency
            
        Returns:
            Paper trading balance dictionary based on real Kraken balances
        """
        # Ensure balances are initialized
        if not self._initialized_balances:
            await self._initialize_balances_from_real_exchange()
        
        # Ensure all required currencies exist
        required_currencies = ['USD', 'BTC', 'ADA']
        for curr in required_currencies:
            if curr not in self._paper_balances:
                self._paper_balances[curr] = 0.0
        
        if currency:
            return {currency: self._paper_balances.get(currency, 0.0)}
        return self._paper_balances.copy()
    
    async def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Simulate order creation using live market prices.
        
        Args:
            symbol: Trading symbol
            type: Order type
            side: Buy or sell
            amount: Order amount
            price: Limit price
            params: Additional parameters
            
        Returns:
            Simulated order result
        """
        params = params or {}
        
        # Check if validation only
        if params.get('dry_run'):
            self._logger.info(
                f"{Colors.INFO}[Paper Order]{Colors.RESET} Validation passed for {side} {amount} {symbol}"
            )
            return {'id': 'VALIDATE', 'status': 'validated'}
        
        # Get LIVE market price for execution
        try:
            base, quote = symbol.split('/')
            pair = TradingPair(base, quote)
            live_market_data = await self._real_exchange.get_market_data(pair)
            
            # Use live market price for realistic simulation
            if type.lower() == 'market':
                if side.lower() == 'buy':
                    execution_price = float(live_market_data.ask.value)  # Buy at ask
                else:
                    execution_price = float(live_market_data.bid.value)  # Sell at bid
            else:
                execution_price = price if price else float(live_market_data.last.value)
            
        except Exception as e:
            self._logger.error(f"Failed to get live price for {symbol}: {e}")
            raise Exception(f"Cannot execute paper trade without live market data for {symbol}: {e}")
        
        # Generate order ID
        order_id = f"PAPER{self._order_id_counter}"
        self._order_id_counter += 1
        
        # Simulate order execution with live prices
        base_currency = symbol.split('/')[0]
        quote_currency = symbol.split('/')[1]
        
        # Ensure currencies exist in balances
        if base_currency not in self._paper_balances:
            self._paper_balances[base_currency] = 0.0
        if quote_currency not in self._paper_balances:
            self._paper_balances[quote_currency] = 0.0
        
        if side.lower() == 'buy':
            cost = amount * execution_price
            if self._paper_balances[quote_currency] >= cost:
                self._paper_balances[quote_currency] -= cost
                self._paper_balances[base_currency] += amount
                status = 'closed'
                self._logger.success(
                    f"{Colors.SUCCESS}[Paper Trade]{Colors.RESET} BUY {amount} {base_currency} "
                    f"@ ${execution_price:,.9f} (Live Price)"
                )
            else:
                status = 'rejected'
                self._logger.error(
                    f"{Colors.ERROR}[Paper Trade]{Colors.RESET} Insufficient balance for {symbol}"
                )
        else:  # sell
            if self._paper_balances[base_currency] >= amount:
                self._paper_balances[base_currency] -= amount
                self._paper_balances[quote_currency] += amount * execution_price
                status = 'closed'
                self._logger.success(
                    f"{Colors.SUCCESS}[Paper Trade]{Colors.RESET} SELL {amount} {base_currency} "
                    f"@ ${execution_price:,.9f} (Live Price)"
                )
            else:
                status = 'rejected'
                self._logger.error(
                    f"{Colors.ERROR}[Paper Trade]{Colors.RESET} Insufficient {base_currency} balance"
                )
        
        order = {
            'id': order_id,
            'symbol': symbol,
            'type': type,
            'side': side,
            'amount': amount,
            'price': execution_price,
            'status': status,
            'filled': amount if status == 'closed' else 0,
            'remaining': 0 if status == 'closed' else amount,
            'cost': amount * execution_price,
            'fee': {'cost': amount * execution_price * 0.0026, 'currency': quote_currency}  # Kraken taker fee
        }
        
        self._orders.append(order)
        return order
    
    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        """Cancel a paper trading order."""
        for order in self._orders:
            if order['id'] == order_id and order['status'] == 'open':
                order['status'] = 'cancelled'
                self._logger.info(
                    f"{Colors.WARNING}[Paper Order]{Colors.RESET} Cancelled {order_id}"
                )
                return True
        return False
    
    async def get_order_status(self, order_id: str, symbol: str) -> Dict[str, Any]:
        """Get paper trading order status."""
        for order in self._orders:
            if order['id'] == order_id:
                return order
        
        return {'id': order_id, 'status': 'not_found'}
    
    async def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get open paper trading orders."""
        open_orders = [o for o in self._orders if o['status'] == 'open']
        
        if symbol:
            open_orders = [o for o in open_orders if o['symbol'] == symbol]
        
        return open_orders
    
    async def get_trading_fees(self) -> Dict[str, float]:
        """Get simulated trading fees (Kraken rates)."""
        return {
            'maker': 0.0016,  # Kraken maker fee
            'taker': 0.0026   # Kraken taker fee
        }
