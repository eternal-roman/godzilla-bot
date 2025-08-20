"""Mock exchange adapter for testing and backtesting."""

from typing import Dict, Any, List, Optional
from datetime import datetime
import random

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Volume
from godzillabot.core.entities import MarketData
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class MockExchangeAdapter:
    """Mock exchange adapter for backtesting."""
    
    def __init__(self):
        """Initialize mock exchange."""
        self._logger = StructuredLogger(__name__)
        self._balances = {
            'USD': 10000.0,
            'BTC': 0.0,
            'ADA': 0.0
        }
        self._orders = []
        self._order_id_counter = 1000
        
        # Mock market prices with realistic values
        self._prices = {
            'BTC/USD': 117500.0,  # Current BTC price range
            'ADA/USD': 0.9108,    # Current ADA price
            'ADA/BTC': 0.00000775  # ADA/BTC ratio (requires high precision)
        }
        
        self._logger.info(
            f"{Colors.INFO}[Mock Exchange]{Colors.RESET} Initialized with $10,000 USD"
        )
    
    async def initialize(self) -> None:
        """Initialize mock exchange."""
        self._logger.info(
            f"{Colors.SUCCESS}[Mock Exchange]{Colors.RESET} Connected (Mock Mode)"
        )
    
    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get account balance.
        
        Args:
            currency: Optional specific currency
            
        Returns:
            Balance dictionary
        """
        # Ensure all required currencies exist
        required_currencies = ['USD', 'BTC', 'ADA']
        for curr in required_currencies:
            if curr not in self._balances:
                self._balances[curr] = 0.0
        
        if currency:
            return {currency: self._balances.get(currency, 0.0)}
        return self._balances.copy()
    
    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get mock market data.
        
        Args:
            pair: Trading pair
            
        Returns:
            Market data
        """
        symbol = f"{pair.base}/{pair.quote}"
        if symbol not in self._prices:
            raise ValueError(f"No market data available for {symbol}. Mock exchange only supports: {list(self._prices.keys())}")
        base_price = self._prices[symbol]
        
        # Add some random variation
        variation = random.uniform(-0.01, 0.01)
        current_price = base_price * (1 + variation)
        
        # Create realistic bid/ask spread
        spread = current_price * 0.001  # 0.1% spread
        bid = current_price - spread/2
        ask = current_price + spread/2
        
        # Mock 24h data
        high_24h = current_price * 1.02
        low_24h = current_price * 0.98
        volume = random.uniform(100, 1000)
        
        return MarketData(
            pair=pair,
            timestamp=datetime.now(),
            bid=Price(bid),
            ask=Price(ask),
            last=Price(current_price),
            volume=Volume(volume),
            high_24h=Price(high_24h),
            low_24h=Price(low_24h),
            vwap_24h=Price(current_price)
        )
    
    async def create_order(
        self,
        symbol: str,
        type: str,
        side: str,
        amount: float,
        price: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Create a mock order.
        
        Args:
            symbol: Trading symbol
            type: Order type
            side: Buy or sell
            amount: Order amount
            price: Limit price
            params: Additional parameters
            
        Returns:
            Order result
        """
        params = params or {}
        
        # Check if validation only
        if params.get('dry_run'):
            self._logger.info(
                f"{Colors.INFO}[Mock Order]{Colors.RESET} Validation passed"
            )
            return {'id': 'VALIDATE', 'status': 'validated'}
        
        # Generate order ID
        order_id = f"MOCK{self._order_id_counter}"
        self._order_id_counter += 1
        
        # Get current price
        current_price = self._prices.get(symbol, 1000.0)
        execution_price = price if price else current_price
        
        # Calculate cost
        base_currency = symbol.split('/')[0]
        quote_currency = symbol.split('/')[1]
        
        # Ensure currencies exist in balances
        if base_currency not in self._balances:
            self._balances[base_currency] = 0.0
        if quote_currency not in self._balances:
            self._balances[quote_currency] = 0.0
        
        if side.lower() == 'buy':
            cost = amount * execution_price
            if self._balances[quote_currency] >= cost:
                self._balances[quote_currency] -= cost
                self._balances[base_currency] += amount
                status = 'closed'
            else:
                status = 'rejected'
                self._logger.error(
                    f"{Colors.ERROR}[Mock Order]{Colors.RESET} Insufficient balance"
                )
        else:  # sell
            if self._balances[base_currency] >= amount:
                self._balances[base_currency] -= amount
                self._balances[quote_currency] += amount * execution_price
                status = 'closed'
            else:
                status = 'rejected'
                self._logger.error(
                    f"{Colors.ERROR}[Mock Order]{Colors.RESET} Insufficient balance"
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
            'fee': {'cost': amount * execution_price * 0.001, 'currency': quote_currency}
        }
        
        self._orders.append(order)
        
        self._logger.info(
            f"{Colors.SUCCESS}[Mock Order]{Colors.RESET} {side.upper()} {amount} "
            f"{base_currency} @ ${execution_price:,.2f} - {status.upper()}"
        )
        
        return order
    
    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        """Cancel an order.
        
        Args:
            order_id: Order ID
            symbol: Trading symbol
            
        Returns:
            True if cancelled
        """
        for order in self._orders:
            if order['id'] == order_id and order['status'] == 'open':
                order['status'] = 'cancelled'
                self._logger.info(
                    f"{Colors.WARNING}[Mock Order]{Colors.RESET} Cancelled {order_id}"
                )
                return True
        return False
    
    async def get_order_status(self, order_id: str, symbol: str) -> Dict[str, Any]:
        """Get order status.
        
        Args:
            order_id: Order ID
            symbol: Trading symbol
            
        Returns:
            Order details
        """
        for order in self._orders:
            if order['id'] == order_id:
                return order
        
        return {
            'id': order_id,
            'status': 'not_found'
        }
    
    async def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get open orders.
        
        Args:
            symbol: Optional symbol filter
            
        Returns:
            List of open orders
        """
        open_orders = [o for o in self._orders if o['status'] == 'open']
        
        if symbol:
            open_orders = [o for o in open_orders if o['symbol'] == symbol]
        
        return open_orders
    
    async def get_trading_fees(self) -> Dict[str, float]:
        """Get trading fees.
        
        Returns:
            Fee structure
        """
        return {
            'maker': 0.001,  # 0.1%
            'taker': 0.001   # 0.1%
        }