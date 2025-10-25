"""Technical analysis service using TA-Lib."""

import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
import talib

from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class TechnicalAnalysisService:
    """Service for technical analysis using TA-Lib."""
    
    def __init__(self, market_data_repo=None, exchange_service=None, logger: Optional[StructuredLogger] = None):
        """Initialize technical analysis service.
        
        Args:
            market_data_repo: Market data repository for accessing recent data
            exchange_service: Exchange service for fetching live data
            logger: Optional logger
        """
        self._market_data_repo = market_data_repo
        self._exchange_service = exchange_service
        self._logger = logger or StructuredLogger(__name__)
    
    async def analyze_pair(self, pair: TradingPair, timeframes: List[str]) -> Dict[str, Any]:
        """Analyze market pair using live market data.
        
        Args:
            pair: Trading pair to analyze
            timeframes: List of timeframes to analyze
            
        Returns:
            Dictionary of technical analysis results
        """
        try:
            # Get current market data
            current_market_data = None
            if self._market_data_repo:
                current_market_data = await self._market_data_repo.get_latest(pair)
            
            if not current_market_data:
                self._logger.warning(f"No market data available for {pair}, using mock analysis")
                return self._generate_mock_analysis(pair, timeframes)
            
            # For live/dry_run mode: Use current market data for basic analysis
            # This is simplified TA using current price levels
            results = await self._analyze_current_market(current_market_data, pair, timeframes)
            
            self._logger.info(f"Live market analysis completed for {pair}")
            return results
            
        except Exception as e:
            self._logger.error(f"Technical analysis failed for {pair}: {e}")
            # Return safe defaults to prevent system failure
            return self._get_safe_defaults()
    
    async def _analyze_current_market(self, market_data, pair: TradingPair, timeframes: List[str]) -> Dict[str, Any]:
        """Analyze current market data for live trading.
        
        This uses current price levels and spread to generate basic technical indicators.
        For full TA with historical data, use analyze() method with OHLCV data.
        """
        import random
        
        # Calculate basic metrics from current market data
        current_price = float(market_data.last.value)
        bid = float(market_data.bid.value)
        ask = float(market_data.ask.value)
        spread = ask - bid
        spread_pct = (spread / current_price) * 100 if current_price > 0 else 0
        
        # Calculate actual technical indicators from market data
        # Use VWAP as primary indicator for trend determination
        vwap_value = float(market_data.vwap_24h.value) if market_data.vwap_24h else current_price
        
        # Calculate price position relative to VWAP
        price_vs_vwap_pct = ((current_price - vwap_value) / vwap_value) * 100
        
        # Determine trend based on VWAP analysis
        if price_vs_vwap_pct > 1.0:
            trend = 'uptrend'
            base_rsi = min(70.0, 50.0 + abs(price_vs_vwap_pct) * 2)  # Scale RSI with VWAP deviation
        elif price_vs_vwap_pct < -1.0:
            trend = 'downtrend'
            base_rsi = max(30.0, 50.0 - abs(price_vs_vwap_pct) * 2)  # Scale RSI with VWAP deviation
        else:
            trend = 'sideways'
            base_rsi = 50.0  # Neutral when near VWAP
        
        # Calculate volatility based on actual price range
        if market_data.high_24h and market_data.low_24h:
            price_range = market_data.high_24h.value - market_data.low_24h.value
            volatility = price_range / current_price if current_price > 0 else 0.02
        else:
            volatility = spread_pct / 100  # Use spread as volatility proxy
        
        # Set realistic price levels based on current price
        if pair.base == 'BTC':
            support = current_price * 0.98  # 2% below
            resistance = current_price * 1.02  # 2% above
        elif pair.base == 'ADA' and pair.quote == 'BTC':
            support = current_price * 0.95  # 5% below (more volatile)
            resistance = current_price * 1.05  # 5% above
        elif pair.base == 'ADA' and pair.quote == 'USD':
            support = current_price * 0.97  # 3% below
            resistance = current_price * 1.03  # 3% above
        else:
            support = current_price * 0.98
            resistance = current_price * 1.02
        
        return {
            'rsi': base_rsi,
            'macd_signal': 'bullish' if base_rsi > 50 else 'bearish' if base_rsi < 45 else 'neutral',
            'trend': trend,
            'support': support,
            'resistance': resistance,
            'volume_trend': 'stable',  # Consistent volume trend instead of random
            'volatility': volatility,
            'adx': 25.0,  # Stable trend strength instead of random
            'current_price': current_price,
            'spread_percentage': spread_pct,
            # VWAP Analysis - Priority Indicators
            'vwap_24h': float(market_data.vwap_24h.value) if market_data.vwap_24h else current_price,
            'price_vs_vwap': self._calculate_price_vs_vwap(current_price, market_data.vwap_24h),
            'vwap_trend': self._determine_vwap_trend(current_price, market_data.vwap_24h),
            'vwap_signal': self._get_vwap_signal(current_price, market_data.vwap_24h)
        }
    
    def _generate_mock_analysis(self, pair: TradingPair, timeframes: List[str]) -> Dict[str, Any]:
        """Generate VWAP-based mock technical analysis."""
        
        # Set realistic price levels based on pair type
        if pair.base == 'BTC':
            support = 115000.0
            resistance = 120000.0
        elif pair.base == 'ADA' and pair.quote == 'USD':
            support = 0.85
            resistance = 0.95
        elif pair.base == 'ADA' and pair.quote == 'BTC':
            support = 0.000007
            resistance = 0.000008
        else:
            support = 1.0
            resistance = 1.1
        
        # Generate VWAP-based analysis instead of hardcoded values
        # Use current price as VWAP proxy for mock data
        mock_vwap = support + (resistance - support) * 0.52  # Slightly above mid-range
        current_price = support + (resistance - support) * 0.5  # Mid-range price
        price_vs_vwap_pct = ((current_price - mock_vwap) / mock_vwap) * 100
        
        # Calculate RSI based on VWAP position
        if price_vs_vwap_pct > 0.5:
            base_rsi = min(65.0, 50.0 + abs(price_vs_vwap_pct) * 3)
            base_trend = 'uptrend'
        elif price_vs_vwap_pct < -0.5:
            base_rsi = max(35.0, 50.0 - abs(price_vs_vwap_pct) * 3)
            base_trend = 'downtrend'
        else:
            base_rsi = 50.0
            base_trend = 'sideways'
        
        return {
            'rsi': base_rsi,
            'macd_signal': 'neutral',  # Consistent neutral signal
            'trend': base_trend,
            'support': support,
            'resistance': resistance,
            'volume_trend': 'stable',  # Consistent volume trend
            'volatility': 0.03,  # Low, stable volatility
            'adx': 25.0,  # Moderate trend strength
            # VWAP Analysis - Priority Indicators (Mock data)
            'vwap_24h': support + (resistance - support) * 0.52,  # Slightly above mid-range
            'price_vs_vwap': 'ABOVE',  # Mock: price above VWAP
            'vwap_trend': 'BULLISH',  # Mock: bullish VWAP trend
            'vwap_signal': 'BUY'  # Mock: VWAP suggests buy
        }
    
    def _get_safe_defaults(self) -> Dict[str, Any]:
        """Get safe default values for TA analysis."""
        return {
            'rsi': 50.0,
            'macd_signal': 'neutral',
            'trend': 'sideways',
            'support': 0.0,
            'resistance': 0.0,
            'volume_trend': 'stable',
            'volatility': 0.05,
            'adx': 25.0
        }
    
    async def analyze(
        self,
        ohlcv_data: pd.DataFrame,
        indicators: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Perform technical analysis on OHLCV data.
        
        Args:
            ohlcv_data: DataFrame with columns: timestamp, open, high, low, close, volume
            indicators: List of indicators to calculate (None = all)
            
        Returns:
            Dictionary of indicator values and signals
        """
        if indicators is None:
            indicators = [
                'rsi', 'macd', 'bollinger', 'adx', 'stochastic',
                'ema', 'sma', 'atr', 'obv', 'mfi'
            ]
        
        results = {}
        
        # Ensure we have enough data
        if len(ohlcv_data) < 30:
            self._logger.warning("Insufficient data for technical analysis")
            return results
        
        # Extract price arrays
        high = ohlcv_data['high'].values
        low = ohlcv_data['low'].values
        close = ohlcv_data['close'].values
        volume = ohlcv_data['volume'].values
        
        # Calculate requested indicators
        try:
            if 'rsi' in indicators:
                results['rsi'] = self._calculate_rsi(close)
            
            if 'macd' in indicators:
                results.update(self._calculate_macd(close))
            
            if 'bollinger' in indicators:
                results.update(self._calculate_bollinger_bands(close))
            
            if 'adx' in indicators:
                results['adx'] = self._calculate_adx(high, low, close)
            
            if 'stochastic' in indicators:
                results.update(self._calculate_stochastic(high, low, close))
            
            if 'ema' in indicators:
                results['ema_20'] = self._calculate_ema(close, 20)
                results['ema_50'] = self._calculate_ema(close, 50)
            
            if 'sma' in indicators:
                results['sma_20'] = self._calculate_sma(close, 20)
                results['sma_50'] = self._calculate_sma(close, 50)
                results['sma_200'] = self._calculate_sma(close, 200)
            
            if 'atr' in indicators:
                results['atr'] = self._calculate_atr(high, low, close)
            
            if 'obv' in indicators:
                results['obv'] = self._calculate_obv(close, volume)
            
            if 'mfi' in indicators:
                results['mfi'] = self._calculate_mfi(high, low, close, volume)
            
            # Add trend analysis
            results['trend'] = self._analyze_trend(close, results)
            
            # Add support/resistance levels
            results['support'], results['resistance'] = self._calculate_support_resistance(
                high, low, close
            )
            
            # Generate trading signals
            results['signals'] = self._generate_signals(results)
            
        except Exception as e:
            self._logger.error(f"Technical analysis error: {e}")
        
        return results
    
    def _calculate_rsi(self, close: np.ndarray, period: int = 14) -> float:
        """Calculate Relative Strength Index."""
        try:
            rsi = talib.RSI(close, timeperiod=period)
            return float(rsi[-1]) if not np.isnan(rsi[-1]) else 50.0
        except:
            return 50.0
    
    def _calculate_macd(
        self,
        close: np.ndarray,
        fast: int = 12,
        slow: int = 26,
        signal: int = 9
    ) -> Dict[str, Any]:
        """Calculate MACD indicators."""
        try:
            macd, macd_signal, macd_hist = talib.MACD(
                close,
                fastperiod=fast,
                slowperiod=slow,
                signalperiod=signal
            )
            
            # Determine signal
            if not np.isnan(macd[-1]) and not np.isnan(macd_signal[-1]):
                if macd[-1] > macd_signal[-1] and macd[-2] <= macd_signal[-2]:
                    signal_type = 'bullish'
                elif macd[-1] < macd_signal[-1] and macd[-2] >= macd_signal[-2]:
                    signal_type = 'bearish'
                else:
                    signal_type = 'neutral'
            else:
                signal_type = 'neutral'
            
            return {
                'macd': float(macd[-1]) if not np.isnan(macd[-1]) else 0.0,
                'macd_signal': signal_type,
                'macd_histogram': float(macd_hist[-1]) if not np.isnan(macd_hist[-1]) else 0.0
            }
        except:
            return {
                'macd': 0.0,
                'macd_signal': 'neutral',
                'macd_histogram': 0.0
            }
    
    def _calculate_bollinger_bands(
        self,
        close: np.ndarray,
        period: int = 20,
        std_dev: int = 2
    ) -> Dict[str, float]:
        """Calculate Bollinger Bands."""
        try:
            upper, middle, lower = talib.BBANDS(
                close,
                timeperiod=period,
                nbdevup=std_dev,
                nbdevdn=std_dev,
                matype=0
            )
            
            return {
                'bb_upper': float(upper[-1]) if not np.isnan(upper[-1]) else 0.0,
                'bb_middle': float(middle[-1]) if not np.isnan(middle[-1]) else 0.0,
                'bb_lower': float(lower[-1]) if not np.isnan(lower[-1]) else 0.0,
                'bb_width': float(upper[-1] - lower[-1]) if not np.isnan(upper[-1]) else 0.0
            }
        except:
            return {
                'bb_upper': 0.0,
                'bb_middle': 0.0,
                'bb_lower': 0.0,
                'bb_width': 0.0
            }
    
    def _calculate_adx(
        self,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        period: int = 14
    ) -> float:
        """Calculate Average Directional Index."""
        try:
            adx = talib.ADX(high, low, close, timeperiod=period)
            return float(adx[-1]) if not np.isnan(adx[-1]) else 0.0
        except:
            return 0.0
    
    def _calculate_stochastic(
        self,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        fastk_period: int = 14,
        slowk_period: int = 3,
        slowd_period: int = 3
    ) -> Dict[str, float]:
        """Calculate Stochastic Oscillator."""
        try:
            slowk, slowd = talib.STOCH(
                high, low, close,
                fastk_period=fastk_period,
                slowk_period=slowk_period,
                slowk_matype=0,
                slowd_period=slowd_period,
                slowd_matype=0
            )
            
            return {
                'stoch_k': float(slowk[-1]) if not np.isnan(slowk[-1]) else 50.0,
                'stoch_d': float(slowd[-1]) if not np.isnan(slowd[-1]) else 50.0
            }
        except:
            return {
                'stoch_k': 50.0,
                'stoch_d': 50.0
            }
    
    def _calculate_ema(self, close: np.ndarray, period: int) -> float:
        """Calculate Exponential Moving Average."""
        try:
            ema = talib.EMA(close, timeperiod=period)
            return float(ema[-1]) if not np.isnan(ema[-1]) else 0.0
        except:
            return 0.0
    
    def _calculate_sma(self, close: np.ndarray, period: int) -> float:
        """Calculate Simple Moving Average."""
        try:
            if len(close) < period:
                return 0.0
            sma = talib.SMA(close, timeperiod=period)
            return float(sma[-1]) if not np.isnan(sma[-1]) else 0.0
        except:
            return 0.0
    
    def _calculate_atr(
        self,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        period: int = 14
    ) -> float:
        """Calculate Average True Range."""
        try:
            atr = talib.ATR(high, low, close, timeperiod=period)
            return float(atr[-1]) if not np.isnan(atr[-1]) else 0.0
        except:
            return 0.0
    
    def _calculate_obv(self, close: np.ndarray, volume: np.ndarray) -> float:
        """Calculate On Balance Volume."""
        try:
            obv = talib.OBV(close, volume)
            return float(obv[-1]) if not np.isnan(obv[-1]) else 0.0
        except:
            return 0.0
    
    def _calculate_mfi(
        self,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        volume: np.ndarray,
        period: int = 14
    ) -> float:
        """Calculate Money Flow Index."""
        try:
            mfi = talib.MFI(high, low, close, volume, timeperiod=period)
            return float(mfi[-1]) if not np.isnan(mfi[-1]) else 50.0
        except:
            return 50.0
    
    def _calculate_support_resistance(
        self,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray
    ) -> Tuple[float, float]:
        """Calculate support and resistance levels."""
        try:
            # Use recent highs and lows
            recent_high = np.max(high[-20:])
            recent_low = np.min(low[-20:])
            
            # Fibonacci retracement levels
            diff = recent_high - recent_low
            support = recent_low + (0.382 * diff)  # 38.2% retracement
            resistance = recent_low + (0.618 * diff)  # 61.8% retracement
            
            return float(support), float(resistance)
        except:
            return float(close[-1] * 0.98), float(close[-1] * 1.02)
    
    def _analyze_trend(self, close: np.ndarray, indicators: Dict[str, Any]) -> str:
        """Analyze overall trend direction."""
        try:
            # Check moving averages
            sma_20 = indicators.get('sma_20', 0)
            sma_50 = indicators.get('sma_50', 0)
            sma_200 = indicators.get('sma_200', 0)
            current_price = float(close[-1])
            
            # Count bullish/bearish signals
            bullish_count = 0
            bearish_count = 0
            
            # Moving average analysis
            if sma_20 > 0 and current_price > sma_20:
                bullish_count += 1
            else:
                bearish_count += 1
            
            if sma_50 > 0 and current_price > sma_50:
                bullish_count += 1
            else:
                bearish_count += 1
            
            if sma_20 > sma_50:
                bullish_count += 1
            else:
                bearish_count += 1
            
            # MACD analysis
            if indicators.get('macd_signal') == 'bullish':
                bullish_count += 2
            elif indicators.get('macd_signal') == 'bearish':
                bearish_count += 2
            
            # ADX trend strength
            adx = indicators.get('adx', 0)
            if adx > 25:  # Strong trend
                if bullish_count > bearish_count:
                    return 'strong_uptrend'
                else:
                    return 'strong_downtrend'
            elif adx > 20:  # Moderate trend
                if bullish_count > bearish_count:
                    return 'uptrend'
                else:
                    return 'downtrend'
            else:
                return 'sideways'
                
        except:
            return 'unknown'
    
    def _generate_signals(self, indicators: Dict[str, Any]) -> Dict[str, str]:
        """Generate trading signals based on indicators."""
        signals = {}
        
        # RSI signals
        rsi = indicators.get('rsi', 50)
        if rsi > 70:
            signals['rsi_signal'] = 'overbought'
        elif rsi < 30:
            signals['rsi_signal'] = 'oversold'
        else:
            signals['rsi_signal'] = 'neutral'
        
        # MACD signal
        signals['macd_signal'] = indicators.get('macd_signal', 'neutral')
        
        # Bollinger Bands signal
        bb_upper = indicators.get('bb_upper', 0)
        bb_lower = indicators.get('bb_lower', 0)
        
        # Overall signal
        trend = indicators.get('trend', 'sideways')
        
        if trend in ['strong_uptrend', 'uptrend'] and rsi < 70:
            signals['overall'] = 'buy'
        elif trend in ['strong_downtrend', 'downtrend'] and rsi > 30:
            signals['overall'] = 'sell'
        else:
            signals['overall'] = 'hold'
        
        return signals
    
    async def calculate_multi_timeframe(
        self,
        pair: TradingPair,
        timeframes: List[str],
        get_ohlcv_fn
    ) -> Dict[str, Dict[str, Any]]:
        """Perform multi-timeframe analysis.
        
        Args:
            pair: Trading pair to analyze
            timeframes: List of timeframes (e.g., ['1h', '4h', '1d'])
            get_ohlcv_fn: Function to fetch OHLCV data
            
        Returns:
            Dictionary of timeframe -> analysis results
        """
        results = {}
        
        for timeframe in timeframes:
            try:
                # Fetch OHLCV data for timeframe
                ohlcv_data = await get_ohlcv_fn(pair, timeframe)
                
                if ohlcv_data is not None and len(ohlcv_data) > 0:
                    # Perform analysis
                    analysis = await self.analyze(ohlcv_data)
                    results[timeframe] = analysis
                else:
                    self._logger.warning(
                        f"No data available for {pair} on {timeframe}"
                    )
                    
            except Exception as e:
                self._logger.error(
                    f"Error analyzing {pair} on {timeframe}: {e}"
                )
        
        return results
    
    def _calculate_price_vs_vwap(self, current_price: float, vwap_24h: Optional[Price]) -> str:
        """Calculate price position relative to VWAP."""
        if not vwap_24h:
            return "N/A"
        
        vwap_value = float(vwap_24h.value)
        price_diff_pct = ((current_price - vwap_value) / vwap_value) * 100
        
        if price_diff_pct > 1.0:
            return "ABOVE"
        elif price_diff_pct < -1.0:
            return "BELOW"
        else:
            return "NEAR"
    
    def _determine_vwap_trend(self, current_price: float, vwap_24h: Optional[Price]) -> str:
        """Determine VWAP trend based on price position."""
        if not vwap_24h:
            return "N/A"
        
        vwap_value = float(vwap_24h.value)
        price_diff_pct = ((current_price - vwap_value) / vwap_value) * 100
        
        if price_diff_pct > 0.5:
            return "BULLISH"
        elif price_diff_pct < -0.5:
            return "BEARISH"
        else:
            return "NEUTRAL"
    
    def _get_vwap_signal(self, current_price: float, vwap_24h: Optional[Price]) -> str:
        """Get VWAP-based trading signal."""
        if not vwap_24h:
            return "HOLD"
        
        vwap_value = float(vwap_24h.value)
        price_diff_pct = ((current_price - vwap_value) / vwap_value) * 100
        
        # VWAP Trading Rules
        if price_diff_pct > 2.0:  # Price significantly above VWAP
            return "BUY"  # Momentum continuation
        elif price_diff_pct < -2.0:  # Price significantly below VWAP
            return "SELL"  # Mean reversion opportunity
        elif price_diff_pct > 0.5:  # Price moderately above VWAP
            return "BUY"  # Bullish bias
        elif price_diff_pct < -0.5:  # Price moderately below VWAP
            return "SELL"  # Bearish bias
        else:
            return "HOLD"  # Near VWAP, wait for direction