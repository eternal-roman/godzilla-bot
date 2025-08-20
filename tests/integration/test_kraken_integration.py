"""Integration tests for Kraken exchange adapter."""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch
from datetime import datetime

from godzillabot.infrastructure.exchanges.kraken_adapter import (
    KrakenExchangeAdapter,
    KrakenAssetMapper
)
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Volume
from godzillabot.core.entities_ext import MarketData


class TestKrakenAssetMapper:
    """Test Kraken asset mapping."""
    
    def test_to_kraken_btc(self):
        """Test BTC conversion to XBT."""
        assert KrakenAssetMapper.to_kraken('BTC') == 'XBT'
    
    def test_to_kraken_other_assets(self):
        """Test other asset conversions."""
        assert KrakenAssetMapper.to_kraken('ETH') == 'ETH'
        assert KrakenAssetMapper.to_kraken('USD') == 'USD'
    
    def test_from_kraken_mappings(self):
        """Test reverse mapping from Kraken format."""
        assert KrakenAssetMapper.from_kraken('XBT') == 'BTC'
        assert KrakenAssetMapper.from_kraken('XXBT') == 'BTC'
        assert KrakenAssetMapper.from_kraken('XETH') == 'ETH'
        assert KrakenAssetMapper.from_kraken('ZUSD') == 'USD'
    
    def test_parse_balance_asset(self):
        """Test parsing balance assets with suffixes."""
        base, suffix = KrakenAssetMapper.parse_balance_asset('XBT.F')
        assert base == 'BTC'
        assert suffix == 'F'
        
        base, suffix = KrakenAssetMapper.parse_balance_asset('ADA.M')
        assert base == 'ADA'
        assert suffix == 'M'
        
        base, suffix = KrakenAssetMapper.parse_balance_asset('ETH')
        assert base == 'ETH'
        assert suffix == ''


class TestKrakenExchangeAdapter:
    """Test Kraken exchange adapter."""
    
    @pytest.fixture
    def mock_ccxt(self):
        """Create mock CCXT exchange."""
        with patch('godzillabot.infrastructure.exchanges.kraken_adapter.ccxt') as mock:
            yield mock
    
    @pytest.fixture
    async def adapter(self, mock_ccxt):
        """Create adapter instance."""
        mock_exchange = AsyncMock()
        mock_ccxt.kraken.return_value = mock_exchange
        
        adapter = KrakenExchangeAdapter(
            api_key='test_key',
            api_secret='test_secret',
            testnet=False
        )
        adapter._exchange = mock_exchange
        
        return adapter
    
    async def test_initialize(self, adapter):
        """Test adapter initialization."""
        adapter._exchange.load_markets = AsyncMock()
        adapter._exchange.fetch_balance = AsyncMock(return_value={'total': {}})
        
        await adapter.initialize()
        
        adapter._exchange.load_markets.assert_called_once()
        adapter._exchange.fetch_balance.assert_called_once()
    
    async def test_get_balance(self, adapter):
        """Test balance fetching with asset aggregation."""
        # Mock balance response
        adapter._exchange.fetch_balance = AsyncMock(return_value={
            'total': {
                'XBT': 0.5,
                'XBT.F': 0.2,
                'XBT.S': 0.1,  # Staked, not tradeable
                'ADA': 1000,
                'ADA.M': 500,
                'USD': 10000
            }
        })
        
        balances = await adapter.get_balance()
        
        # Should aggregate tradeable balances
        assert balances['BTC'] == 0.7  # XBT + XBT.F
        assert balances['ADA'] == 1500  # ADA + ADA.M
        assert balances['USD'] == 10000
        assert 'BTC.S' not in balances  # Staked not included
    
    async def test_get_market_data(self, adapter):
        """Test market data fetching."""
        pair = TradingPair('BTC', 'USD')
        
        # Mock ticker response
        adapter._exchange.fetch_ticker = AsyncMock(return_value={
            'symbol': 'BTC/USD',
            'timestamp': 1234567890000,
            'bid': 50000,
            'ask': 50100,
            'last': 50050,
            'baseVolume': 100.5,
            'high': 51000,
            'low': 49000,
            'vwap': 50200
        })
        
        adapter._exchange.fetch_order_book = AsyncMock(return_value={
            'bids': [[50000, 1]],
            'asks': [[50100, 1]]
        })
        
        market_data = await adapter.get_market_data(pair)
        
        assert isinstance(market_data, MarketData)
        assert market_data.pair == pair
        assert market_data.bid == Price(50000)
        assert market_data.ask == Price(50100)
        assert market_data.last == Price(50050)
        assert market_data.volume == Volume(100.5)
        assert market_data.high_24h == Price(51000)
        assert market_data.low_24h == Price(49000)
        assert market_data.vwap_24h == Price(50200)
    
    async def test_create_order_market(self, adapter):
        """Test market order creation."""
        adapter._exchange.create_order = AsyncMock(return_value={
            'id': 'ORDER123',
            'status': 'closed',
            'filled': 0.1,
            'average': 50000,
            'cost': 5000,
            'fee': {'cost': 5, 'currency': 'USD'}
        })
        
        order = await adapter.create_order(
            symbol='BTC/USD',
            type='market',
            side='buy',
            amount=0.1
        )
        
        assert order['id'] == 'ORDER123'
        adapter._exchange.create_order.assert_called_once()
    
    async def test_create_order_stop_loss(self, adapter):
        """Test stop loss order with Kraken naming."""
        adapter._exchange.create_order = AsyncMock(return_value={'id': 'ORDER124'})
        
        await adapter.create_order(
            symbol='BTC/USD',
            type='stop_loss',  # Using underscore
            side='sell',
            amount=0.1,
            params={'stopPrice': 48000}
        )
        
        # Should convert to Kraken format
        call_args = adapter._exchange.create_order.call_args
        assert call_args[1]['params']['ordertype'] == 'stop-loss'
        assert call_args[1]['params']['price'] == 48000
        assert 'stopPrice' not in call_args[1]['params']
    
    async def test_create_order_validation(self, adapter):
        """Test order validation mode."""
        adapter._exchange.create_order = AsyncMock(return_value={'id': 'VALIDATE'})
        
        await adapter.create_order(
            symbol='BTC/USD',
            type='limit',
            side='buy',
            amount=0.1,
            price=50000,
            params={'validate': True}
        )
        
        # Should convert validate to dry_run
        call_args = adapter._exchange.create_order.call_args
        assert call_args[1]['params']['dry_run'] is True
        assert 'validate' not in call_args[1]['params']
    
    async def test_cancel_order(self, adapter):
        """Test order cancellation."""
        adapter._exchange.cancel_order = AsyncMock()
        
        result = await adapter.cancel_order('ORDER123', 'BTC/USD')
        
        assert result is True
        adapter._exchange.cancel_order.assert_called_once_with('ORDER123', 'BTC/USD')
    
    async def test_cancel_order_not_found(self, adapter):
        """Test cancelling non-existent order."""
        from ccxt.base.errors import OrderNotFound
        
        adapter._exchange.cancel_order = AsyncMock(side_effect=OrderNotFound('Order not found'))
        
        result = await adapter.cancel_order('INVALID', 'BTC/USD')
        
        assert result is False
    
    async def test_get_order_status(self, adapter):
        """Test fetching order status."""
        adapter._exchange.fetch_order = AsyncMock(return_value={
            'id': 'ORDER123',
            'status': 'open',
            'filled': 0.05,
            'remaining': 0.05
        })
        
        order = await adapter.get_order_status('ORDER123', 'BTC/USD')
        
        assert order['id'] == 'ORDER123'
        assert order['status'] == 'open'
        assert order['filled'] == 0.05
    
    async def test_get_open_orders(self, adapter):
        """Test fetching open orders."""
        adapter._exchange.fetch_open_orders = AsyncMock(return_value=[
            {'id': 'ORDER1', 'symbol': 'BTC/USD', 'side': 'buy'},
            {'id': 'ORDER2', 'symbol': 'ETH/USD', 'side': 'sell'}
        ])
        
        orders = await adapter.get_open_orders()
        
        assert len(orders) == 2
        assert orders[0]['id'] == 'ORDER1'
        assert orders[1]['id'] == 'ORDER2'
    
    async def test_get_trading_fees(self, adapter):
        """Test fetching trading fees."""
        adapter._exchange.fees = {
            'trading': {
                'maker': 0.0016,
                'taker': 0.0026
            }
        }
        
        fees = await adapter.get_trading_fees()
        
        assert fees['maker'] == 0.0016
        assert fees['taker'] == 0.0026
    
    async def test_error_handling(self, adapter):
        """Test error handling for API failures."""
        from ccxt.base.errors import NetworkError
        
        adapter._exchange.fetch_balance = AsyncMock(side_effect=NetworkError('Connection failed'))
        
        with pytest.raises(NetworkError):
            await adapter.get_balance()