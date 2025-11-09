"""RSI (Relative Strength Index) technical analysis service using TA-Lib."""

import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from datetime import datetime

import talib

from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class RSIService:
    """Service for calculating RSI (Relative Strength Index) using TA-Lib.
    
    RSI measures the speed and magnitude of price changes to identify
    overbought (>70) and oversold (<30) conditions.
    
    Cryptocurrency-specific thresholds:
    - Overbought: RSI > 70 (can stay overbought longer in crypto)
    - Oversold: RSI < 30 (can stay oversold longer in crypto)
    - Strong overbought: RSI > 80
    - Strong oversold: RSI < 20
    """
    
    # Pairs excluded from analysis (accumulation-only, not traded)
    EXCLUDED_PAIRS = {"BTC/USD"}
    
    def __init__(self, market_data_repo=None, exchange_service=None, logger: Optional[StructuredLogger] = None):
        """Initialize RSI service.
        
        Args:
            market_data_repo: Market data repository for accessing recent data
            exchange_service: Exchange service for fetching live data
            logger: Optional logger
        """
        self._market_data_repo = market_data_repo
        self._exchange_service = exchange_service
        self._logger = logger or StructuredLogger(__name__)
    
    async def calculate_rsi(
        self,
        pair: TradingPair,
        timeframe: str,
        period: int = 14
    ) -> Dict[str, Any]:
        """Calculate RSI for a trading pair.
        
        Args:
            pair: Trading pair to analyze
            timeframe: Timeframe (4h or 1d)
            period: RSI period (default 14, standard for crypto)
            
        Returns:
            Dictionary with RSI value, signal, and interpretation
            
        Raises:
            ValueError: If pair is excluded from analysis or insufficient data
        """
        # Check if pair is excluded from analysis
        pair_symbol = f"{pair.base}/{pair.quote}"
        if pair_symbol in self.EXCLUDED_PAIRS:
            raise ValueError(
                f"{pair_symbol} is excluded from RSI analysis "
                f"(accumulation-only pair, not traded)"
            )
        
        try:
            # Fetch historical OHLCV data
            # Need at least period+1 candles for RSI calculation
            ohlcv_data = None
            if self._market_data_repo:
                try:
                    ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                        pair,
                        timeframe=timeframe,
                        limit=max(period + 20, 100)  # Fetch extra for safety
                    )
                    
                    # If insufficient data, fetch from exchange
                    if not ohlcv_data or len(ohlcv_data) < period + 1:
                        if self._exchange_service:
                            self._logger.info(
                                f"[RSI] Fetching {timeframe} data for {pair} "
                                f"(need {period + 1}+, have {len(ohlcv_data) if ohlcv_data else 0})..."
                            )
                            
                            symbol = f"{pair.base}/{pair.quote}"
                            
                            if hasattr(self._exchange_service, 'fetch_ohlcv'):
                                raw_ohlcv = await self._exchange_service.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(period + 20, 100)
                                )
                            elif hasattr(self._exchange_service, '_exchange'):
                                ccxt_exchange = self._exchange_service._exchange
                                if ccxt_exchange is None:
                                    raise ValueError(f"CCXT exchange not available for {pair}")
                                raw_ohlcv = await ccxt_exchange.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(period + 20, 100)
                                )
                            else:
                                raise ValueError(f"Cannot fetch OHLCV data for {pair}")
                            
                            if raw_ohlcv:
                                ohlcv_data = []
                                for candle in raw_ohlcv:
                                    ohlcv_data.append({
                                        'timestamp': datetime.fromtimestamp(candle[0] / 1000),
                                        'open': float(candle[1]),
                                        'high': float(candle[2]),
                                        'low': float(candle[3]),
                                        'close': float(candle[4]),
                                        'volume': float(candle[5])
                                    })
                                
                                # Save to database
                                await self._market_data_repo.save_ohlcv(pair, timeframe, ohlcv_data)
                                self._logger.info(
                                    f"[RSI] Saved {len(ohlcv_data)} candles to database for {pair}"
                                )
                                
                except Exception as e:
                    self._logger.warning(f"Could not fetch OHLCV data for {pair}: {e}")
            
            if not ohlcv_data or len(ohlcv_data) < period + 1:
                error_msg = (
                    f"Insufficient data for RSI: "
                    f"need {period + 1}+ candles, got {len(ohlcv_data) if ohlcv_data else 0}"
                )
                self._logger.error(f"[RSI] {error_msg}")
                raise ValueError(error_msg)
            
            # Convert to DataFrame
            df = self._convert_to_dataframe(ohlcv_data)
            
            # Extract close prices for TA-Lib
            close = df['close'].values.astype(float)
            
            # Calculate RSI using TA-Lib
            rsi = talib.RSI(close, timeperiod=period)
            rsi_value = float(rsi[-1]) if not np.isnan(rsi[-1]) else 50.0
            
            # Determine signal and interpretation
            signal, interpretation = self._interpret_rsi(rsi_value)
            
            # Calculate RSI trend (increasing/decreasing)
            rsi_trend = self._calculate_rsi_trend(rsi)
            
            result = {
                'rsi': rsi_value,
                'signal': signal,
                'interpretation': interpretation,
                'trend': rsi_trend,
                'period': period,
                'timeframe': timeframe,
                'candles_analyzed': len(df),
                'overbought_threshold': 70.0,
                'oversold_threshold': 30.0,
                'strong_overbought_threshold': 80.0,
                'strong_oversold_threshold': 20.0
            }
            
            self._logger.info(
                f"[RSI] Calculated {period}-period RSI for {pair} ({timeframe}): "
                f"RSI={rsi_value:.2f} ({signal})"
            )
            
            return result
            
        except Exception as e:
            self._logger.error(f"RSI calculation failed for {pair}: {e}")
            raise ValueError(f"Cannot calculate RSI for {pair}: {e}")
    
    def _interpret_rsi(self, rsi_value: float) -> tuple:
        """Interpret RSI value and generate signal.
        
        Cryptocurrency-optimized thresholds:
        - Strong overbought: RSI > 80 (potential sell)
        - Overbought: RSI > 70 (caution, potential sell)
        - Neutral/Bullish: RSI 50-70 (healthy uptrend)
        - Neutral/Bearish: RSI 30-50 (healthy downtrend)
        - Oversold: RSI < 30 (potential buy)
        - Strong oversold: RSI < 20 (strong buy signal)
        
        Args:
            rsi_value: RSI value (0-100)
            
        Returns:
            Tuple of (signal, interpretation)
        """
        if rsi_value >= 80:
            return ('STRONG_OVERBOUGHT', 'Strong overbought condition - potential sell signal')
        elif rsi_value >= 70:
            return ('OVERBOUGHT', 'Overbought condition - caution, potential sell')
        elif rsi_value >= 50:
            return ('BULLISH', 'Bullish momentum - healthy uptrend')
        elif rsi_value >= 30:
            return ('BEARISH', 'Bearish momentum - healthy downtrend')
        elif rsi_value >= 20:
            return ('OVERSOLD', 'Oversold condition - potential buy signal')
        else:
            return ('STRONG_OVERSOLD', 'Strong oversold condition - strong buy signal')
    
    def _calculate_rsi_trend(self, rsi_array: np.ndarray) -> str:
        """Calculate RSI trend direction.
        
        Args:
            rsi_array: Array of RSI values
            
        Returns:
            Trend: 'increasing', 'decreasing', or 'neutral'
        """
        try:
            if len(rsi_array) < 5:
                return 'neutral'
            
            # Compare last 5 values with previous 5 values
            recent = rsi_array[-5:]
            previous = rsi_array[-10:-5] if len(rsi_array) >= 10 else rsi_array[:5]
            
            recent_avg = np.nanmean(recent)
            previous_avg = np.nanmean(previous)
            
            if recent_avg > previous_avg + 2:
                return 'increasing'
            elif recent_avg < previous_avg - 2:
                return 'decreasing'
            else:
                return 'neutral'
        except Exception as e:
            self._logger.warning(f"RSI trend calculation error: {e}")
            return 'neutral'
    
    def _convert_to_dataframe(self, ohlcv_data: List[Dict]) -> pd.DataFrame:
        """Convert OHLCV data to pandas DataFrame.
        
        Args:
            ohlcv_data: List of OHLCV dictionaries
            
        Returns:
            DataFrame with proper columns
        """
        df = pd.DataFrame(ohlcv_data)
        
        # Ensure numeric types
        for col in ['open', 'high', 'low', 'close', 'volume']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Sort by timestamp
        if 'timestamp' in df.columns:
            df = df.sort_values('timestamp').reset_index(drop=True)
        
        return df
    
    async def calculate_multi_timeframe_rsi(
        self,
        pair: TradingPair,
        timeframes: List[str],
        period: int = 14
    ) -> Dict[str, Dict[str, Any]]:
        """Calculate RSI for multiple timeframes.
        
        Args:
            pair: Trading pair to analyze
            timeframes: List of timeframes (should be ['4h', '1d'])
            period: RSI period (default 14)
            
        Returns:
            Dictionary: timeframe -> RSI data
        """
        results = {}
        
        for timeframe in timeframes:
            if timeframe not in ['4h', '1d']:
                self._logger.warning(
                    f"Skipping timeframe {timeframe} - only 4h and 1d supported"
                )
                continue
            
            try:
                rsi_data = await self.calculate_rsi(pair, timeframe, period)
                results[timeframe] = rsi_data
            except Exception as e:
                self._logger.error(
                    f"Error calculating RSI for {pair} on {timeframe}: {e}"
                )
        
        return results

