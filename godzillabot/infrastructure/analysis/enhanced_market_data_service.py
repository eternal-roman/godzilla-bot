"""Enhanced market data service for comprehensive AI analysis."""

import asyncio
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from dataclasses import dataclass
import pandas as pd
import ccxt.async_support as ccxt

from godzillabot.core.value_objects import TradingPair, Price, Volume
from godzillabot.core.entities import MarketData
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


@dataclass
class OHLCVData:
    """OHLCV candlestick data."""
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class OrderBookLevel:
    """Order book level data."""
    price: float
    amount: float
    side: str  # 'bid' or 'ask'


@dataclass
class RecentTrade:
    """Recent trade data."""
    timestamp: datetime
    price: float
    amount: float
    side: str  # 'buy' or 'sell'


@dataclass
class ComprehensiveMarketData:
    """Comprehensive market data package for AI analysis."""
    pair: TradingPair
    timestamp: datetime
    
    # Current ticker data
    current_ticker: MarketData
    
    # Historical OHLCV data
    ohlcv_1m: List[OHLCVData]
    ohlcv_5m: List[OHLCVData]
    ohlcv_15m: List[OHLCVData]
    ohlcv_1h: List[OHLCVData]
    ohlcv_4h: List[OHLCVData]
    ohlcv_1d: List[OHLCVData]
    
    # Order book data
    order_book_bids: List[OrderBookLevel]
    order_book_asks: List[OrderBookLevel]
    
    # Recent trades
    recent_trades: List[RecentTrade]
    
    # Market metrics
    volume_profile: Dict[str, float]
    spread_analysis: Dict[str, float]
    volatility_metrics: Dict[str, float]


class EnhancedMarketDataService:
    """Service for collecting comprehensive market data for AI analysis."""
    
    def __init__(self, exchange_adapter, logger: Optional[StructuredLogger] = None):
        """Initialize enhanced market data service.
        
        Args:
            exchange_adapter: Exchange adapter (Kraken/Paper/Mock)
            logger: Optional logger
        """
        self._exchange = exchange_adapter
        self._logger = logger or StructuredLogger(__name__)
        self._ccxt_exchange = None
        
        # Initialize CCXT exchange if we have a real exchange
        if hasattr(exchange_adapter, '_exchange'):
            self._ccxt_exchange = exchange_adapter._exchange
    
    async def get_comprehensive_market_data(
        self, 
        pair: TradingPair,
        max_ohlcv_periods: int = 100
    ) -> ComprehensiveMarketData:
        """Get comprehensive market data for AI analysis.
        
        Args:
            pair: Trading pair to analyze
            max_ohlcv_periods: Maximum number of OHLCV periods to fetch
            
        Returns:
            Comprehensive market data package
        """
        try:
            self._logger.info(f"Collecting comprehensive market data for {pair}")
            
            # Get current ticker data
            current_ticker = await self._exchange.get_market_data(pair)
            
            # Collect all data in parallel for efficiency
            tasks = [
                self._get_ohlcv_data(pair, max_ohlcv_periods),
                self._get_order_book_data(pair),
                self._get_recent_trades(pair),
                self._calculate_market_metrics(pair, current_ticker)
            ]
            
            ohlcv_data, order_book_data, recent_trades, market_metrics = await asyncio.gather(*tasks)
            
            # Package comprehensive data
            comprehensive_data = ComprehensiveMarketData(
                pair=pair,
                timestamp=datetime.now(),
                current_ticker=current_ticker,
                ohlcv_1m=ohlcv_data.get('1m', []),
                ohlcv_5m=ohlcv_data.get('5m', []),
                ohlcv_15m=ohlcv_data.get('15m', []),
                ohlcv_1h=ohlcv_data.get('1h', []),
                ohlcv_4h=ohlcv_data.get('4h', []),
                ohlcv_1d=ohlcv_data.get('1d', []),
                order_book_bids=order_book_data['bids'],
                order_book_asks=order_book_data['asks'],
                recent_trades=recent_trades,
                volume_profile=market_metrics['volume_profile'],
                spread_analysis=market_metrics['spread_analysis'],
                volatility_metrics=market_metrics['volatility_metrics']
            )
            
            self._logger.info(f"Comprehensive market data collected for {pair}")
            return comprehensive_data
            
        except Exception as e:
            self._logger.error(f"Failed to collect comprehensive market data for {pair}: {e}")
            raise
    
    async def _get_ohlcv_data(self, pair: TradingPair, max_periods: int) -> Dict[str, List[OHLCVData]]:
        """Get OHLCV data for multiple timeframes."""
        if not self._ccxt_exchange:
            # Return empty data for mock/paper trading
            return {tf: [] for tf in ['1m', '5m', '15m', '1h', '4h', '1d']}
        
        symbol = f"{pair.base}/{pair.quote}"
        timeframes = ['1m', '5m', '15m', '1h', '4h', '1d']
        ohlcv_data = {}
        
        for timeframe in timeframes:
            try:
                # Fetch OHLCV data from exchange
                raw_ohlcv = await self._ccxt_exchange.fetch_ohlcv(
                    symbol, timeframe, limit=max_periods
                )
                
                # Convert to our format
                ohlcv_data[timeframe] = [
                    OHLCVData(
                        timestamp=datetime.fromtimestamp(candle[0] / 1000),
                        open=float(candle[1]),
                        high=float(candle[2]),
                        low=float(candle[3]),
                        close=float(candle[4]),
                        volume=float(candle[5])
                    )
                    for candle in raw_ohlcv
                ]
                
            except Exception as e:
                self._logger.warning(f"Failed to fetch {timeframe} OHLCV for {symbol}: {e}")
                ohlcv_data[timeframe] = []
        
        return ohlcv_data
    
    async def _get_order_book_data(self, pair: TradingPair) -> Dict[str, List[OrderBookLevel]]:
        """Get order book data."""
        if not self._ccxt_exchange:
            # Return empty data for mock/paper trading
            return {'bids': [], 'asks': []}
        
        try:
            symbol = f"{pair.base}/{pair.quote}"
            order_book = await self._ccxt_exchange.fetch_order_book(symbol, limit=10)
            
            bids = [
                OrderBookLevel(price=float(level[0]), amount=float(level[1]), side='bid')
                for level in order_book.get('bids', [])[:10]
            ]
            
            asks = [
                OrderBookLevel(price=float(level[0]), amount=float(level[1]), side='ask')
                for level in order_book.get('asks', [])[:10]
            ]
            
            return {'bids': bids, 'asks': asks}
            
        except Exception as e:
            self._logger.warning(f"Failed to fetch order book for {pair}: {e}")
            return {'bids': [], 'asks': []}
    
    async def _get_recent_trades(self, pair: TradingPair) -> List[RecentTrade]:
        """Get recent trade data."""
        if not self._ccxt_exchange:
            # Return empty data for mock/paper trading
            return []
        
        try:
            symbol = f"{pair.base}/{pair.quote}"
            trades = await self._ccxt_exchange.fetch_trades(symbol, limit=100)
            
            return [
                RecentTrade(
                    timestamp=datetime.fromtimestamp(trade['timestamp'] / 1000),
                    price=float(trade['price']),
                    amount=float(trade['amount']),
                    side=trade['side']
                )
                for trade in trades
            ]
            
        except Exception as e:
            self._logger.warning(f"Failed to fetch recent trades for {pair}: {e}")
            return []
    
    async def _calculate_market_metrics(
        self, 
        pair: TradingPair, 
        ticker: MarketData
    ) -> Dict[str, Dict[str, float]]:
        """Calculate additional market metrics."""
        try:
            # Basic spread analysis
            spread = ticker.calculate_spread()
            spread_pct = ticker.calculate_spread_percentage()
            
            spread_analysis = {
                'absolute_spread': float(spread.value),
                'percentage_spread': float(spread_pct.value),
                'mid_price': float(ticker.calculate_mid_price().value),
                'bid_ask_ratio': float(ticker.bid.value / ticker.ask.value) if ticker.ask.value > 0 else 0
            }
            
            # Volume analysis
            volume_profile = {
                'current_volume': float(ticker.volume.value) if ticker.volume else 0,
                'volume_24h': float(ticker.volume.value) if ticker.volume else 0,
                'price_volume_trend': 1.0  # Placeholder for more complex calculation
            }
            
            # Volatility metrics (basic)
            volatility_metrics = {
                'price_range_24h': float(ticker.high_24h.value - ticker.low_24h.value) if ticker.high_24h and ticker.low_24h else 0,
                'volatility_percentage': float((ticker.high_24h.value - ticker.low_24h.value) / ticker.last.value * 100) if ticker.high_24h and ticker.low_24h and ticker.last.value > 0 else 0,
                'current_position_in_range': 0.5  # Placeholder
            }
            
            return {
                'spread_analysis': spread_analysis,
                'volume_profile': volume_profile,
                'volatility_metrics': volatility_metrics
            }
            
        except Exception as e:
            self._logger.warning(f"Failed to calculate market metrics for {pair}: {e}")
            return {
                'spread_analysis': {},
                'volume_profile': {},
                'volatility_metrics': {}
            }
    
    def format_for_ai_analysis(self, data: ComprehensiveMarketData) -> Dict[str, Any]:
        """Format comprehensive market data for AI consumption.
        
        Args:
            data: Comprehensive market data
            
        Returns:
            Formatted data package for AI analysis
        """
        return {
            'pair': str(data.pair),
            'timestamp': data.timestamp.isoformat(),
            
            # Current market state
            'current_price': {
                'last': float(data.current_ticker.last.value),
                'bid': float(data.current_ticker.bid.value),
                'ask': float(data.current_ticker.ask.value),
                'spread_pct': float(data.current_ticker.calculate_spread_percentage().value),
                'volume': float(data.current_ticker.volume.value) if data.current_ticker.volume else 0
            },
            
            # Price action summary
            'price_action': {
                'high_24h': float(data.current_ticker.high_24h.value) if data.current_ticker.high_24h else None,
                'low_24h': float(data.current_ticker.low_24h.value) if data.current_ticker.low_24h else None,
                'vwap_24h': float(data.current_ticker.vwap_24h.value) if data.current_ticker.vwap_24h else None
            },
            
            # OHLCV data (recent periods)
            'ohlcv_data': {
                '1h_recent': self._format_ohlcv_recent(data.ohlcv_1h, 24),  # Last 24 hours
                '4h_recent': self._format_ohlcv_recent(data.ohlcv_4h, 12),  # Last 48 hours
                '1d_recent': self._format_ohlcv_recent(data.ohlcv_1d, 7)    # Last 7 days
            },
            
            # Order book depth
            'order_book': {
                'top_bids': [{'price': bid.price, 'amount': bid.amount} for bid in data.order_book_bids[:5]],
                'top_asks': [{'price': ask.price, 'amount': ask.amount} for ask in data.order_book_asks[:5]]
            },
            
            # Recent trading activity
            'trading_activity': {
                'recent_trades_count': len(data.recent_trades),
                'recent_trades_summary': self._summarize_recent_trades(data.recent_trades)
            },
            
            # Market metrics
            'market_metrics': {
                'spread_analysis': data.spread_analysis,
                'volume_profile': data.volume_profile,
                'volatility_metrics': data.volatility_metrics
            }
        }
    
    def _format_ohlcv_recent(self, ohlcv_list: List[OHLCVData], limit: int) -> List[Dict[str, Any]]:
        """Format recent OHLCV data for AI."""
        recent = ohlcv_list[-limit:] if len(ohlcv_list) >= limit else ohlcv_list
        return [
            {
                'timestamp': candle.timestamp.isoformat(),
                'open': candle.open,
                'high': candle.high,
                'low': candle.low,
                'close': candle.close,
                'volume': candle.volume
            }
            for candle in recent
        ]
    
    def _summarize_recent_trades(self, trades: List[RecentTrade]) -> Dict[str, Any]:
        """Summarize recent trading activity."""
        if not trades:
            return {'summary': 'No recent trade data available'}
        
        # Calculate basic statistics
        recent_trades = trades[-50:]  # Last 50 trades
        buy_trades = [t for t in recent_trades if t.side == 'buy']
        sell_trades = [t for t in recent_trades if t.side == 'sell']
        
        total_volume = sum(t.amount for t in recent_trades)
        avg_price = sum(t.price * t.amount for t in recent_trades) / total_volume if total_volume > 0 else 0
        
        return {
            'total_trades': len(recent_trades),
            'buy_trades': len(buy_trades),
            'sell_trades': len(sell_trades),
            'buy_sell_ratio': len(buy_trades) / len(sell_trades) if sell_trades else float('inf'),
            'total_volume': total_volume,
            'average_price': avg_price,
            'price_trend': 'rising' if recent_trades[-1].price > recent_trades[0].price else 'falling' if len(recent_trades) > 1 else 'stable'
        }
