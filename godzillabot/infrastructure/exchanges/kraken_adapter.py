"""Kraken exchange adapter implementation."""

import asyncio
from typing import Dict, Any, Optional, List
from decimal import Decimal
from datetime import datetime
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
    """Adapter for Kraken exchange using CCXT."""
    
    def __init__(self, api_key: str, api_secret: str):
        """Initialize Kraken adapter."""
        self._api_key = api_key
        self._api_secret = self._fix_base64_padding(api_secret)  # Fix padding
        self._logger = StructuredLogger(__name__)
        
        self._exchange = ccxt.kraken({
            'apiKey': api_key,
            'secret': self._api_secret,
            'enableRateLimit': True,
            'rateLimit': 1000,
            'options': {
                'adjustForTimeDifference': True,
                'recvWindow': 10000
            }
        })
    
    def _fix_base64_padding(self, secret: str) -> str:
        """Fix base64 padding for Kraken API secret.
        
        Args:
            secret: Raw API secret
            
        Returns:
            API secret with proper base64 padding
        """
        # Remove any whitespace
        secret = secret.strip()
        
        # Add padding if needed
        padding_needed = 4 - (len(secret) % 4)
        if padding_needed != 4:
            secret += "=" * padding_needed
            
        return secret
    
    async def initialize(self) -> None:
        """Initialize the exchange connection."""
        try:
            await self._exchange.load_markets()
            await self._exchange.fetch_balance()
            self._logger.info(f"{Colors.SUCCESS}[Exchange]{Colors.RESET} Kraken connection established")
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Exchange]{Colors.RESET} Failed to initialize Kraken: {e}")
            raise
    
    async def close(self) -> None:
        """Close exchange connection."""
        if self._exchange:
            await self._exchange.close()
    
    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get account balances."""
        try:
            balances = await self._exchange.fetch_balance()
            result = {}
            
            for asset, balance_info in balances['total'].items():
                if balance_info > 0:
                    base_asset, suffix = KrakenAssetMapper.parse_balance_asset(asset)
                    
                    # Aggregate tradeable balances
                    if suffix in ['', 'F', 'M', 'B']:
                        if base_asset not in result:
                            result[base_asset] = 0.0
                        result[base_asset] += float(balance_info)
            
            if currency:
                return {currency: result.get(currency, 0.0)}
            
            return result
            
        except Exception as e:
            self._logger.error(f"Failed to fetch balance: {e}")
            raise
    
    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get current market data for a trading pair."""
        try:
            symbol = f"{pair.base}/{pair.quote}"
            
            # Debug logging for troubleshooting
            self._logger.debug(f"Fetching ticker for {symbol}")
            ticker = await self._exchange.fetch_ticker(symbol)
            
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
            
            order = await self._exchange.create_order(
                symbol=symbol,
                type=type if type not in ['stop_loss', 'take_profit'] else 'limit',
                side=side,
                amount=amount,
                price=price,
                params=kraken_params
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
        try:
            await self._exchange.cancel_order(order_id, symbol)
            self._logger.info(f"{Colors.INFO}[Order]{Colors.RESET} Order {order_id} cancelled")
            return True
        except Exception as e:
            self._logger.error(f"Failed to cancel order {order_id}: {e}")
            return False
    
    async def get_order_status(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get order status."""
        try:
            order = await self._exchange.fetch_order(order_id, symbol)
            return order
        except Exception as e:
            self._logger.error(f"Failed to fetch order {order_id}: {e}")
            raise
    
    async def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get open orders."""
        try:
            orders = await self._exchange.fetch_open_orders(symbol)
            return orders
        except Exception as e:
            self._logger.error(f"Failed to fetch open orders: {e}")
            raise
    
    async def get_trading_fees(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get trading fee structure."""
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