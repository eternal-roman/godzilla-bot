"""Donchian Channels technical analysis service using TA-Lib."""

import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

import talib

from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class DonchianChannelsService:
    """Service for calculating Donchian Channels using TA-Lib.
    
    Donchian Channels are calculated as:
    - Upper Channel: Highest High over N periods
    - Lower Channel: Lowest Low over N periods
    - Middle Channel: (Upper + Lower) / 2
    """
    
    # Pairs excluded from analysis (accumulation-only, not traded)
    EXCLUDED_PAIRS = {"BTC/USD"}
    
    def __init__(self, market_data_repo=None, exchange_service=None, logger: Optional[StructuredLogger] = None):
        """Initialize Donchian Channels service.
        
        Args:
            market_data_repo: Market data repository for accessing recent data
            exchange_service: Exchange service for fetching live data
            logger: Optional logger
        """
        self._market_data_repo = market_data_repo
        self._exchange_service = exchange_service
        self._logger = logger or StructuredLogger(__name__)
    
    async def calculate_donchian_channels(
        self,
        pair: TradingPair,
        timeframe: str,
        period: int = 20
    ) -> Dict[str, Any]:
        """Calculate Donchian Channels for a trading pair.
        
        Args:
            pair: Trading pair to analyze
            timeframe: Timeframe (4h or 1d)
            period: Number of periods for Donchian calculation (default 20)
            
        Returns:
            Dictionary with upper, lower, middle channels and current price position
            
        Raises:
            ValueError: If pair is excluded from analysis
        """
        # Check if pair is excluded from analysis
        pair_symbol = f"{pair.base}/{pair.quote}"
        if pair_symbol in self.EXCLUDED_PAIRS:
            raise ValueError(
                f"{pair_symbol} is excluded from Donchian Channel analysis "
                f"(accumulation-only pair, not traded)"
            )
        
        try:
            # Fetch historical OHLCV data
            ohlcv_data = None
            if self._market_data_repo:
                try:
                    # Need at least 'period' candles, fetch more for safety
                    ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                        pair,
                        timeframe=timeframe,
                        limit=max(period + 10, 100)  # Fetch extra for safety
                    )
                    
                    # If insufficient data, fetch from exchange
                    if not ohlcv_data or len(ohlcv_data) < period:
                        if self._exchange_service:
                            self._logger.info(
                                f"[Donchian] Fetching {timeframe} data for {pair} "
                                f"(need {period}+, have {len(ohlcv_data) if ohlcv_data else 0})..."
                            )
                            
                            symbol = f"{pair.base}/{pair.quote}"
                            
                            # Use exchange service's fetch_ohlcv method if available
                            if hasattr(self._exchange_service, 'fetch_ohlcv'):
                                raw_ohlcv = await self._exchange_service.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(period + 10, 100)
                                )
                            elif hasattr(self._exchange_service, '_exchange'):
                                # Fallback to CCXT exchange directly
                                ccxt_exchange = self._exchange_service._exchange
                                if ccxt_exchange is None:
                                    raise ValueError(f"CCXT exchange not available for {pair}")
                                raw_ohlcv = await ccxt_exchange.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=max(period + 10, 100)
                                )
                            else:
                                raise ValueError(f"Cannot fetch OHLCV data for {pair} - exchange service not configured")
                            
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
                                    f"[Donchian] Saved {len(ohlcv_data)} candles to database for {pair}"
                                )
                                
                except Exception as e:
                    self._logger.warning(f"Could not fetch OHLCV data for {pair}: {e}")
            
            if not ohlcv_data or len(ohlcv_data) < period:
                error_msg = (
                    f"Insufficient data for Donchian Channels: "
                    f"need {period}+ candles, got {len(ohlcv_data) if ohlcv_data else 0}"
                )
                self._logger.error(f"[Donchian] {error_msg}")
                raise ValueError(error_msg)
            
            # Validate data integrity: ensure we have real OHLCV data from exchange
            # Check that prices are realistic (not dummy/test data)
            sample_candle = ohlcv_data[-1] if ohlcv_data else None
            if sample_candle:
                high_val = sample_candle.get('high')
                low_val = sample_candle.get('low')
                close_val = sample_candle.get('close')
                
                # Validate prices are positive and realistic
                if high_val is None or low_val is None or close_val is None:
                    error_msg = f"Invalid OHLCV data structure for {pair}: missing price fields"
                    self._logger.error(f"[Donchian] {error_msg}")
                    raise ValueError(error_msg)
                
                if float(high_val) <= 0 or float(low_val) <= 0 or float(close_val) <= 0:
                    error_msg = f"Invalid price values in OHLCV data for {pair}: prices must be positive"
                    self._logger.error(f"[Donchian] {error_msg}")
                    raise ValueError(error_msg)
                
                # Validate high >= low and high >= close >= low (basic price relationship checks)
                if float(high_val) < float(low_val):
                    error_msg = f"Invalid OHLCV data for {pair}: high ({high_val}) < low ({low_val})"
                    self._logger.error(f"[Donchian] {error_msg}")
                    raise ValueError(error_msg)
                
                if not (float(low_val) <= float(close_val) <= float(high_val)):
                    self._logger.warning(
                        f"[Donchian] Unusual price relationship for {pair}: "
                        f"close ({close_val}) outside high ({high_val}) - low ({low_val}) range"
                    )
            
            # Convert to DataFrame
            df = self._convert_to_dataframe(ohlcv_data)
            
            # Extract price arrays for TA-Lib
            high = df['high'].values.astype(float)
            low = df['low'].values.astype(float)
            close = df['close'].values.astype(float)
            
            # Calculate Donchian Channels
            # Upper Channel = Highest High over N periods
            upper_channel = self._calculate_upper_channel(high, period)
            
            # Lower Channel = Lowest Low over N periods
            lower_channel = self._calculate_lower_channel(low, period)
            
            # Middle Channel = (Upper + Lower) / 2
            middle_channel = (upper_channel + lower_channel) / 2
            
            # Current price
            current_price = float(close[-1])
            
            # Calculate position relative to channels
            channel_width = upper_channel - lower_channel
            price_position_pct = ((current_price - lower_channel) / channel_width * 100) if channel_width > 0 else 50.0
            
            result = {
                'upper_channel': float(upper_channel),
                'lower_channel': float(lower_channel),
                'middle_channel': float(middle_channel),
                'current_price': current_price,
                'channel_width': float(channel_width),
                'price_position_pct': float(price_position_pct),
                'period': period,
                'timeframe': timeframe,
                'candles_analyzed': len(df)
            }
            
            self._logger.info(
                f"[Donchian] Calculated {period}-period channels for {pair} ({timeframe}): "
                f"Upper=${upper_channel:.2f}, Lower=${lower_channel:.2f}, "
                f"Current=${current_price:.2f}"
            )
            
            return result
            
        except Exception as e:
            self._logger.error(f"Donchian Channels calculation failed for {pair}: {e}")
            raise ValueError(f"Cannot calculate Donchian Channels for {pair}: {e}")
    
    def _calculate_upper_channel(self, high: np.ndarray, period: int) -> float:
        """Calculate upper Donchian Channel (highest high over N periods).
        
        Args:
            high: Array of high prices
            period: Number of periods
            
        Returns:
            Upper channel value
        """
        try:
            # Use rolling max to find highest high over period
            # TA-Lib doesn't have a direct Donchian function, so we calculate manually
            if len(high) < period:
                return float(high[-1])
            
            # Get the highest high over the last 'period' candles
            upper = np.max(high[-period:])
            return float(upper)
        except Exception as e:
            self._logger.warning(f"Upper channel calculation error: {e}")
            return float(high[-1])
    
    def _calculate_lower_channel(self, low: np.ndarray, period: int) -> float:
        """Calculate lower Donchian Channel (lowest low over N periods).
        
        Args:
            low: Array of low prices
            period: Number of periods
            
        Returns:
            Lower channel value
        """
        try:
            # Use rolling min to find lowest low over period
            if len(low) < period:
                return float(low[-1])
            
            # Get the lowest low over the last 'period' candles
            lower = np.min(low[-period:])
            return float(lower)
        except Exception as e:
            self._logger.warning(f"Lower channel calculation error: {e}")
            return float(low[-1])
    
    async def calculate_atr(
        self,
        pair: TradingPair,
        timeframe: str,
        period: int = 20
    ) -> float:
        """Calculate Average True Range (ATR) for Turtle Trading stop loss.
        
        ATR measures market volatility and is used for stop loss placement.
        Turtle Trading uses 2×ATR for stop loss distance.
        
        Args:
            pair: Trading pair to analyze
            timeframe: Timeframe (4h or 1d)
            period: ATR period (default 20 for Turtle Trading)
            
        Returns:
            ATR value
        """
        try:
            # Fetch historical OHLCV data (need period+ candles for ATR)
            ohlcv_data = None
            if self._market_data_repo:
                try:
                    ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                        pair,
                        timeframe=timeframe,
                        limit=max(period + 10, 100)
                    )
                except Exception as e:
                    self._logger.warning(f"Could not fetch OHLCV data for ATR: {e}")
            
            if not ohlcv_data or len(ohlcv_data) < period + 1:
                # Need at least period+1 candles for ATR
                error_msg = (
                    f"Insufficient data for ATR: need {period + 1}+ candles, "
                    f"got {len(ohlcv_data) if ohlcv_data else 0}"
                )
                self._logger.error(f"[ATR] {error_msg}")
                raise ValueError(error_msg)
            
            # Convert to DataFrame
            df = self._convert_to_dataframe(ohlcv_data)
            
            # Extract price arrays for TA-Lib
            high = df['high'].values.astype(float)
            low = df['low'].values.astype(float)
            close = df['close'].values.astype(float)
            
            # Calculate ATR using TA-Lib
            atr = talib.ATR(high, low, close, timeperiod=period)
            atr_value = float(atr[-1]) if not np.isnan(atr[-1]) else 0.0
            
            # Validate ATR value is reasonable
            # ATR should be positive and not exceed 50% of current price (extreme volatility)
            current_price = float(close[-1])
            max_reasonable_atr = current_price * 0.50  # 50% of price is extreme
            
            if atr_value <= 0:
                self._logger.warning(
                    f"[ATR] Invalid ATR value for {pair}: {atr_value}. "
                    f"Using fallback: 2% of current price."
                )
                # Fallback: use 2% of current price as ATR approximation
                atr_value = current_price * 0.02
            elif atr_value > max_reasonable_atr:
                self._logger.warning(
                    f"[ATR] ATR value ({atr_value:.2f}) exceeds 50% of price ({current_price:.2f}) "
                    f"for {pair}. Capping at 50%."
                )
                # Cap ATR at 50% of price to prevent extreme stop losses
                atr_value = max_reasonable_atr
            
            self._logger.debug(
                f"[ATR] Calculated {period}-period ATR for {pair} ({timeframe}): ${atr_value:.2f} "
                f"({(atr_value / current_price) * 100:.2f}% of price)"
            )
            
            return atr_value
            
        except Exception as e:
            self._logger.error(f"ATR calculation failed for {pair}: {e}")
            raise ValueError(f"Cannot calculate ATR for {pair}: {e}")
    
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
    
    async def calculate_multi_timeframe_donchian(
        self,
        pair: TradingPair,
        timeframes: List[str],
        periods: List[int] = [20, 55]
    ) -> Dict[str, Dict[str, Any]]:
        """Calculate Donchian Channels for multiple timeframes and periods.
        
        Args:
            pair: Trading pair to analyze
            timeframes: List of timeframes (should be ['4h', '1d'])
            periods: List of periods to calculate (default [20, 55] for Turtle Trading)
            
        Returns:
            Dictionary: timeframe -> period -> Donchian Channels data
        """
        results = {}
        
        for timeframe in timeframes:
            if timeframe not in ['4h', '1d']:
                self._logger.warning(
                    f"Skipping timeframe {timeframe} - only 4h and 1d supported"
                )
                continue
            
            results[timeframe] = {}
            
            for period in periods:
                try:
                    channels = await self.calculate_donchian_channels(
                        pair, timeframe, period
                    )
                    results[timeframe][f'{period}day'] = channels
                except Exception as e:
                    self._logger.error(
                        f"Error calculating {period}-period Donchian for {pair} "
                        f"on {timeframe}: {e}"
                    )
        
        return results

