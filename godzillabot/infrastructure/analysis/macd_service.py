"""MACD (Moving Average Convergence Divergence) technical analysis service using TA-Lib."""

import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from datetime import datetime

import talib

from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class MACDService:
    """Service for calculating MACD using TA-Lib.
    
    MACD (Moving Average Convergence Divergence) shows the relationship
    between two moving averages of a security's price.
    
    Standard configuration for cryptocurrency:
    - Fast EMA: 12 periods
    - Slow EMA: 26 periods
    - Signal line: 9 periods
    
    Signals:
    - Bullish crossover: MACD line crosses above signal line
    - Bearish crossover: MACD line crosses below signal line
    - Histogram: MACD - Signal (positive = bullish, negative = bearish)
    """
    
    # Pairs excluded from analysis (accumulation-only, not traded)
    EXCLUDED_PAIRS = {"BTC/USD"}
    
    def __init__(self, market_data_repo=None, exchange_service=None, logger: Optional[StructuredLogger] = None):
        """Initialize MACD service.
        
        Args:
            market_data_repo: Market data repository for accessing recent data
            exchange_service: Exchange service for fetching live data
            logger: Optional logger
        """
        self._market_data_repo = market_data_repo
        self._exchange_service = exchange_service
        self._logger = logger or StructuredLogger(__name__)
    
    async def calculate_macd(
        self,
        pair: TradingPair,
        timeframe: str,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9
    ) -> Dict[str, Any]:
        """Calculate MACD for a trading pair.
        
        Args:
            pair: Trading pair to analyze
            timeframe: Timeframe (4h or 1d)
            fast_period: Fast EMA period (default 12)
            slow_period: Slow EMA period (default 26)
            signal_period: Signal line period (default 9)
            
        Returns:
            Dictionary with MACD line, signal line, histogram, and signals
            
        Raises:
            ValueError: If pair is excluded from analysis or insufficient data
        """
        # Check if pair is excluded from analysis
        pair_symbol = f"{pair.base}/{pair.quote}"
        if pair_symbol in self.EXCLUDED_PAIRS:
            raise ValueError(
                f"{pair_symbol} is excluded from MACD analysis "
                f"(accumulation-only pair, not traded)"
            )
        
        try:
            # Fetch historical OHLCV data
            # Need at least slow_period+signal_period candles for MACD
            min_candles = slow_period + signal_period + 10
            ohlcv_data = None
            if self._market_data_repo:
                try:
                    ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                        pair,
                        timeframe=timeframe,
                        limit=max(min_candles, 100)  # Fetch extra for safety
                    )
                    
                    # If insufficient data, fetch from exchange
                    if not ohlcv_data or len(ohlcv_data) < min_candles:
                        if self._exchange_service:
                            self._logger.info(
                                f"[MACD] Fetching {timeframe} data for {pair} "
                                f"(need {min_candles}+, have {len(ohlcv_data) if ohlcv_data else 0})..."
                            )
                            
                            symbol = f"{pair.base}/{pair.quote}"
                            
                            if hasattr(self._exchange_service, 'fetch_ohlcv'):
                                raw_ohlcv = await self._exchange_service.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(min_candles, 100)
                                )
                            elif hasattr(self._exchange_service, '_exchange'):
                                ccxt_exchange = self._exchange_service._exchange
                                if ccxt_exchange is None:
                                    raise ValueError(f"CCXT exchange not available for {pair}")
                                raw_ohlcv = await ccxt_exchange.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(min_candles, 100)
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
                                    f"[MACD] Saved {len(ohlcv_data)} candles to database for {pair}"
                                )
                                
                except Exception as e:
                    self._logger.warning(f"Could not fetch OHLCV data for {pair}: {e}")
            
            if not ohlcv_data or len(ohlcv_data) < min_candles:
                error_msg = (
                    f"Insufficient data for MACD: "
                    f"need {min_candles}+ candles, got {len(ohlcv_data) if ohlcv_data else 0}"
                )
                self._logger.error(f"[MACD] {error_msg}")
                raise ValueError(error_msg)
            
            # Convert to DataFrame
            df = self._convert_to_dataframe(ohlcv_data)
            
            # Extract close prices for TA-Lib
            close = df['close'].values.astype(float)
            
            # Calculate MACD using TA-Lib
            macd_line, signal_line, histogram = talib.MACD(
                close,
                fastperiod=fast_period,
                slowperiod=slow_period,
                signalperiod=signal_period
            )
            
            # Get current values (last non-NaN values)
            macd_value = float(macd_line[-1]) if not np.isnan(macd_line[-1]) else 0.0
            signal_value = float(signal_line[-1]) if not np.isnan(signal_line[-1]) else 0.0
            hist_value = float(histogram[-1]) if not np.isnan(histogram[-1]) else 0.0
            
            # Determine signal and crossover
            signal, crossover = self._interpret_macd(macd_line, signal_line, histogram)
            
            # Calculate MACD trend
            macd_trend = self._calculate_macd_trend(macd_line, signal_line)
            
            result = {
                'macd_line': macd_value,
                'signal_line': signal_value,
                'histogram': hist_value,
                'signal': signal,
                'crossover': crossover,
                'trend': macd_trend,
                'fast_period': fast_period,
                'slow_period': slow_period,
                'signal_period': signal_period,
                'timeframe': timeframe,
                'candles_analyzed': len(df)
            }
            
            self._logger.info(
                f"[MACD] Calculated MACD for {pair} ({timeframe}): "
                f"MACD={macd_value:.4f}, Signal={signal_value:.4f}, "
                f"Histogram={hist_value:.4f} ({signal})"
            )
            
            return result
            
        except Exception as e:
            self._logger.error(f"MACD calculation failed for {pair}: {e}")
            raise ValueError(f"Cannot calculate MACD for {pair}: {e}")
    
    def _interpret_macd(
        self,
        macd_line: np.ndarray,
        signal_line: np.ndarray,
        histogram: np.ndarray
    ) -> tuple:
        """Interpret MACD values and detect crossovers.
        
        Args:
            macd_line: MACD line array
            signal_line: Signal line array
            histogram: Histogram array (MACD - Signal)
            
        Returns:
            Tuple of (signal, crossover_description)
        """
        try:
            # Get last few values for crossover detection
            if len(macd_line) < 2 or len(signal_line) < 2:
                return ('NEUTRAL', 'Insufficient data for crossover detection')
            
            # Current values
            macd_current = macd_line[-1]
            signal_current = signal_line[-1]
            hist_current = histogram[-1]
            
            # Previous values
            macd_prev = macd_line[-2]
            signal_prev = signal_line[-2]
            
            # Check for NaN values
            if np.isnan(macd_current) or np.isnan(signal_current):
                return ('NEUTRAL', 'Invalid MACD values')
            
            # Detect crossovers
            # Bullish crossover: MACD crosses above signal
            if macd_current > signal_current and macd_prev <= signal_prev:
                return ('BULLISH_CROSSOVER', 'MACD crossed above signal line - bullish signal')
            
            # Bearish crossover: MACD crosses below signal
            elif macd_current < signal_current and macd_prev >= signal_prev:
                return ('BEARISH_CROSSOVER', 'MACD crossed below signal line - bearish signal')
            
            # Current position analysis
            elif macd_current > signal_current:
                if hist_current > 0:
                    return ('BULLISH', 'MACD above signal, histogram positive - bullish momentum')
                else:
                    return ('BULLISH_WEAK', 'MACD above signal but histogram weakening')
            
            elif macd_current < signal_current:
                if hist_current < 0:
                    return ('BEARISH', 'MACD below signal, histogram negative - bearish momentum')
                else:
                    return ('BEARISH_WEAK', 'MACD below signal but histogram strengthening')
            
            else:
                return ('NEUTRAL', 'MACD and signal lines aligned - neutral')
                
        except Exception as e:
            self._logger.warning(f"MACD interpretation error: {e}")
            return ('NEUTRAL', f'Interpretation error: {e}')
    
    def _calculate_macd_trend(
        self,
        macd_line: np.ndarray,
        signal_line: np.ndarray
    ) -> str:
        """Calculate MACD trend direction.
        
        Args:
            macd_line: MACD line array
            signal_line: Signal line array
            
        Returns:
            Trend: 'bullish', 'bearish', or 'neutral'
        """
        try:
            if len(macd_line) < 5:
                return 'neutral'
            
            # Compare last 5 values
            recent_macd = macd_line[-5:]
            recent_signal = signal_line[-5:]
            
            # Remove NaN values
            recent_macd = recent_macd[~np.isnan(recent_macd)]
            recent_signal = recent_signal[~np.isnan(recent_signal)]
            
            if len(recent_macd) == 0 or len(recent_signal) == 0:
                return 'neutral'
            
            # Check if MACD is consistently above signal (bullish)
            if np.all(recent_macd > recent_signal):
                return 'bullish'
            # Check if MACD is consistently below signal (bearish)
            elif np.all(recent_macd < recent_signal):
                return 'bearish'
            else:
                return 'neutral'
                
        except Exception as e:
            self._logger.warning(f"MACD trend calculation error: {e}")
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
    
    async def calculate_multi_timeframe_macd(
        self,
        pair: TradingPair,
        timeframes: List[str],
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9
    ) -> Dict[str, Dict[str, Any]]:
        """Calculate MACD for multiple timeframes.
        
        Args:
            pair: Trading pair to analyze
            timeframes: List of timeframes (should be ['4h', '1d'])
            fast_period: Fast EMA period (default 12)
            slow_period: Slow EMA period (default 26)
            signal_period: Signal line period (default 9)
            
        Returns:
            Dictionary: timeframe -> MACD data
        """
        results = {}
        
        for timeframe in timeframes:
            if timeframe not in ['4h', '1d']:
                self._logger.warning(
                    f"Skipping timeframe {timeframe} - only 4h and 1d supported"
                )
                continue
            
            try:
                macd_data = await self.calculate_macd(
                    pair, timeframe, fast_period, slow_period, signal_period
                )
                results[timeframe] = macd_data
            except Exception as e:
                self._logger.error(
                    f"Error calculating MACD for {pair} on {timeframe}: {e}"
                )
        
        return results

