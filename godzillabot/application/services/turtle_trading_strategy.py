"""Turtle Trading Strategy implementation using Donchian Channels."""

from dataclasses import dataclass
from typing import Dict, Any, Optional, List
from enum import Enum
from datetime import datetime

from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.infrastructure.analysis.donchian_service import DonchianChannelsService


class TurtleSignal(Enum):
    """Turtle Trading signal types."""
    BUY_LONG = "BUY_LONG"  # System 1 or System 2 long entry
    SELL_SHORT = "SELL_SHORT"  # System 1 or System 2 short entry
    EXIT_LONG = "EXIT_LONG"  # Exit long position
    EXIT_SHORT = "EXIT_SHORT"  # Exit short position
    HOLD = "HOLD"  # No signal


@dataclass
class TurtleTradingSignal:
    """Turtle Trading signal result."""
    signal: TurtleSignal
    system: str  # "System1" or "System2"
    entry_price: Optional[Price]
    stop_loss: Optional[Price]
    take_profit: Optional[Price]
    confidence: float
    reasoning: str
    donchian_data: Dict[str, Any]


class TurtleTradingStrategy:
    """Turtle Trading Strategy implementation.
    
    Based on the original Turtle Trading rules:
    
    System 1 (Short-term breakout):
    - Entry Long: Price breaks above 20-day high
    - Entry Short: Price breaks below 20-day low
    - Exit Long: Price breaks below 10-day low
    - Exit Short: Price breaks above 10-day high
    
    System 2 (Long-term breakout):
    - Entry Long: Price breaks above 55-day high
    - Entry Short: Price breaks below 55-day low
    - Exit Long: Price breaks below 20-day low
    - Exit Short: Price breaks above 20-day high
    
    Position Sizing:
    - Based on Donchian Channel width as volatility proxy
    - Risk 1-2% of portfolio per trade
    - Stop loss uses ATR (Average True Range) - 2×ATR distance from entry price
    - Exit signals use exit channel levels (10-day for System 1, 20-day for System 2)
    """
    
    # Pairs excluded from analysis (accumulation-only, not traded)
    EXCLUDED_PAIRS = {"BTC/USD"}
    
    def __init__(
        self,
        donchian_service: DonchianChannelsService,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize Turtle Trading Strategy.
        
        Args:
            donchian_service: Donchian Channels service
            logger: Optional logger
        """
        self._donchian_service = donchian_service
        self._logger = logger or StructuredLogger(__name__)
    
    async def analyze(
        self,
        pair: TradingPair,
        current_price: float,
        timeframes: List[str] = None
    ) -> TurtleTradingSignal:
        """Analyze trading pair using Turtle Trading rules.
        
        Args:
            pair: Trading pair to analyze
            current_price: Current market price
            timeframes: List of timeframes (default ['4h', '1d'])
            
        Returns:
            Turtle Trading signal with entry/exit rules
        """
        # Check if pair is excluded from analysis
        pair_symbol = f"{pair.base}/{pair.quote}"
        if pair_symbol in self.EXCLUDED_PAIRS:
            self._logger.debug(
                f"Skipping Turtle Trading analysis for {pair_symbol} "
                f"(excluded pair, accumulation-only)"
            )
            return TurtleTradingSignal(
                signal=TurtleSignal.HOLD,
                system="None",
                entry_price=None,
                stop_loss=None,
                take_profit=None,
                confidence=0.0,
                reasoning=f"{pair_symbol} is excluded from trading analysis (accumulation-only)",
                donchian_data={}
            )
        
        if timeframes is None:
            timeframes = ['4h', '1d']
        
        # Filter to only 4h and 1d
        timeframes = [tf for tf in timeframes if tf in ['4h', '1d']]
        
        if not timeframes:
            raise ValueError("Must provide at least one of: 4h, 1d")
        
        # Early validation: ensure current_price is valid before any calculations
        # This prevents unnecessary Donchian channel calculations for invalid prices
        if current_price <= 0:
            self._logger.warning(
                f"Invalid current_price for {pair}: {current_price}. Returning HOLD signal."
            )
            return TurtleTradingSignal(
                signal=TurtleSignal.HOLD,
                system="None",
                entry_price=None,
                stop_loss=None,
                take_profit=None,
                confidence=0.0,
                reasoning=f"Invalid price: {current_price} (must be > 0)",
                donchian_data={}
            )
        
        # Validate price is reasonable (not NaN or infinity)
        if not isinstance(current_price, (int, float)) or not (0 < current_price < 1e10):
            self._logger.warning(
                f"Unreasonable current_price for {pair}: {current_price}. Returning HOLD signal."
            )
            return TurtleTradingSignal(
                signal=TurtleSignal.HOLD,
                system="None",
                entry_price=None,
                stop_loss=None,
                take_profit=None,
                confidence=0.0,
                reasoning=f"Unreasonable price: {current_price}",
                donchian_data={}
            )
        
        try:
            # Calculate Donchian Channels for both systems
            # System 1: 20-day and 10-day channels
            # System 2: 55-day and 20-day channels
            
            # For hourly timeframe, convert periods:
            # 20 days = 20 * 24 = 480 hours
            # 55 days = 55 * 24 = 1320 hours
            # 10 days = 10 * 24 = 240 hours
            
            # For daily timeframe, use periods directly:
            # 20 days = 20 periods
            # 55 days = 55 periods
            # 10 days = 10 periods
            
            signals = []
            
            for timeframe in timeframes:
                # Calculate System 1 channels (20-day entry, 10-day exit)
                if timeframe == '4h':
                    entry_period = 120  # 20 days * 6 (4-hour candles per day)
                    exit_period = 60   # 10 days * 6
                else:  # 1d
                    entry_period = 20
                    exit_period = 10
                
                system1_signal = await self._check_system1(
                    pair, current_price, timeframe, entry_period, exit_period
                )
                if system1_signal:
                    signals.append(system1_signal)
                
                # Calculate System 2 channels (55-day entry, 20-day exit)
                if timeframe == '4h':
                    entry_period = 330  # 55 days * 6 (4-hour candles per day)
                    exit_period = 120   # 20 days * 6
                else:  # 1d
                    entry_period = 55
                    exit_period = 20
                
                system2_signal = await self._check_system2(
                    pair, current_price, timeframe, entry_period, exit_period
                )
                if system2_signal:
                    signals.append(system2_signal)
            
            # Return strongest signal (prioritize System 2 for longer-term trends)
            if signals:
                # Prioritize System 2 signals
                system2_signals = [s for s in signals if s.system == "System2"]
                if system2_signals:
                    return system2_signals[0]
                return signals[0]
            
            # No signal
            return TurtleTradingSignal(
                signal=TurtleSignal.HOLD,
                system="None",
                entry_price=None,
                stop_loss=None,
                take_profit=None,
                confidence=0.0,
                reasoning="No breakout detected on Donchian Channels",
                donchian_data={}
            )
            
        except Exception as e:
            self._logger.error(f"Turtle Trading analysis failed for {pair}: {e}")
            return TurtleTradingSignal(
                signal=TurtleSignal.HOLD,
                system="Error",
                entry_price=None,
                stop_loss=None,
                take_profit=None,
                confidence=0.0,
                reasoning=f"Analysis error: {e}",
                donchian_data={}
            )
    
    async def _check_system1(
        self,
        pair: TradingPair,
        current_price: float,
        timeframe: str,
        entry_period: int,
        exit_period: int
    ) -> Optional[TurtleTradingSignal]:
        """Check System 1 breakout signals (short-term).
        
        System 1 Rules:
        - Long Entry: Price > 20-day high
        - Short Entry: Price < 20-day low
        - Long Exit: Price < 10-day low
        - Short Exit: Price > 10-day high
        """
        try:
            # Get entry channels (20-day)
            entry_channels = await self._donchian_service.calculate_donchian_channels(
                pair, timeframe, entry_period
            )
            
            # Get exit channels (10-day)
            exit_channels = await self._donchian_service.calculate_donchian_channels(
                pair, timeframe, exit_period
            )
            
            upper_entry = entry_channels['upper_channel']
            lower_entry = entry_channels['lower_channel']
            upper_exit = exit_channels['upper_channel']
            lower_exit = exit_channels['lower_channel']
            
            # Validate channel relationships
            # Exit channels should be within entry channels (exit period < entry period)
            # For System 1: 10-day exit should be within 20-day entry range
            if lower_exit < lower_entry or upper_exit > upper_entry:
                self._logger.warning(
                    f"Invalid channel relationship for {pair} ({timeframe}): "
                    f"Exit channels (Lower=${lower_exit:.2f}, Upper=${upper_exit:.2f}) "
                    f"outside entry channels (Lower=${lower_entry:.2f}, Upper=${upper_entry:.2f})"
                )
            
            # IMPORTANT: For entry decisions, check entry signals first
            # Exit signals are handled separately by MonitorPositionsUseCase
            # Check for long entry (breakout above 20-day high)
            if current_price > upper_entry:
                # Validate data integrity: ensure current_price is valid and from real exchange
                if current_price <= 0:
                    self._logger.error(f"Invalid current_price for {pair}: {current_price}")
                    return None
                
                # Validate Donchian channels are from real data (not dummy/mock)
                if entry_channels.get('candles_analyzed', 0) < entry_period:
                    self._logger.error(
                        f"Insufficient candles for entry channels: "
                        f"need {entry_period}, got {entry_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                if exit_channels.get('candles_analyzed', 0) < exit_period:
                    self._logger.error(
                        f"Insufficient candles for exit channels: "
                        f"need {exit_period}, got {exit_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                # Calculate stop loss using ATR (Average True Range) - Turtle Trading rule
                # Original Turtle Trading uses 2×ATR for stop loss distance
                try:
                    atr_period = 20  # Standard ATR period for Turtle Trading
                    atr = await self._donchian_service.calculate_atr(
                        pair, timeframe, atr_period
                    )
                    
                    # Stop loss = Entry Price - (2 × ATR)
                    atr_multiplier = 2.0  # Standard Turtle Trading multiplier
                    stop_loss_distance = atr * atr_multiplier
                    stop_loss_price = current_price - stop_loss_distance
                    
                    # Ensure stop loss is positive and below entry
                    # Cap maximum loss at 10% (stop loss cannot be more than 10% below entry)
                    # For long positions: stop_loss should be >= entry * 0.90 (max 10% loss)
                    max_loss_price = current_price * 0.90  # 10% loss maximum
                    # Use max() to ensure stop_loss is at least max_loss_price (prevents >10% loss)
                    stop_loss_price = max(stop_loss_price, max_loss_price)
                    stop_loss_price = max(stop_loss_price, 0.0001)  # Ensure positive
                    
                except Exception as e:
                    self._logger.warning(
                        f"ATR calculation failed for {pair}, using exit channel fallback: {e}"
                    )
                    # Fallback: Use exit channel lower bound
                    stop_loss_price = max(lower_exit, current_price * 0.95, 0.0001)
                
                # Validate stop loss is below entry price (required for long positions)
                if stop_loss_price >= current_price:
                    self._logger.warning(
                        f"Invalid stop loss for {pair}: ${stop_loss_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.95 as fallback."
                    )
                    stop_loss_price = current_price * 0.95
                
                # Take profit: Use entry channel width as volatility proxy
                # Original Turtle Trading uses 2x ATR, but we use 2x entry channel width as approximation
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                take_profit_multiplier = 2.0  # Standard Turtle Trading multiplier
                take_profit_price = current_price + (channel_width * take_profit_multiplier)
                
                # Validate take profit is above entry price (required for long positions)
                if take_profit_price <= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.1 as fallback."
                    )
                    take_profit_price = current_price * 1.1
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.BUY_LONG,
                    system="System1",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=0.75,
                    reasoning=(
                        f"System 1 Long Entry: Price ${current_price:.2f} broke above "
                        f"{entry_period}-period high ${upper_entry:.2f} on {timeframe} | "
                        f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                        f"Take Profit: ${take_profit_price:.2f} | "
                        f"Donchian Channels (Entry): Upper=${upper_entry:.2f}, Lower=${lower_entry:.2f}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            # Check for short entry (breakdown below 20-day low)
            elif current_price < lower_entry:
                # Validate data integrity
                if current_price <= 0:
                    self._logger.error(f"Invalid current_price for {pair}: {current_price}")
                    return None
                
                # Validate Donchian channels are from real data
                if entry_channels.get('candles_analyzed', 0) < entry_period:
                    self._logger.error(
                        f"Insufficient candles for entry channels: "
                        f"need {entry_period}, got {entry_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                if exit_channels.get('candles_analyzed', 0) < exit_period:
                    self._logger.error(
                        f"Insufficient candles for exit channels: "
                        f"need {exit_period}, got {exit_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                # Calculate stop loss using ATR (Average True Range) - Turtle Trading rule
                # For short positions: Stop loss = Entry Price + (2 × ATR)
                try:
                    atr_period = 20  # Standard ATR period for Turtle Trading
                    atr = await self._donchian_service.calculate_atr(
                        pair, timeframe, atr_period
                    )
                    
                    # Stop loss = Entry Price + (2 × ATR)
                    atr_multiplier = 2.0  # Standard Turtle Trading multiplier
                    stop_loss_distance = atr * atr_multiplier
                    stop_loss_price = current_price + stop_loss_distance
                    
                    # Ensure stop loss is above entry
                    stop_loss_price = max(stop_loss_price, current_price * 1.10)  # Min 10% above
                    
                except Exception as e:
                    self._logger.warning(
                        f"ATR calculation failed for {pair}, using exit channel fallback: {e}"
                    )
                    # Fallback: Use exit channel upper bound
                    stop_loss_price = max(upper_exit, current_price * 1.1)
                
                # Validate stop loss is above entry price (required for short positions)
                if stop_loss_price <= current_price:
                    self._logger.warning(
                        f"Invalid stop loss for {pair}: ${stop_loss_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.05 as fallback."
                    )
                    stop_loss_price = current_price * 1.05
                
                # Take profit: Use entry channel width as volatility proxy
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                take_profit_multiplier = 2.0  # Standard Turtle Trading multiplier
                take_profit_price = max(current_price - (channel_width * take_profit_multiplier), 0.0001)  # Ensure positive
                
                # Validate take profit is below entry price (required for short positions)
                if take_profit_price >= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.9 as fallback."
                    )
                    take_profit_price = current_price * 0.9
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.SELL_SHORT,
                    system="System1",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=0.75,
                    reasoning=(
                        f"System 1 Short Entry: Price ${current_price:.2f} broke below "
                        f"{entry_period}-period low ${lower_entry:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            # Check for exit signals (for position monitoring)
            # These are checked after entry signals to allow entry opportunities
            elif current_price < lower_exit:
                return TurtleTradingSignal(
                    signal=TurtleSignal.EXIT_LONG,
                    system="System1",
                    entry_price=None,
                    stop_loss=None,
                    take_profit=None,
                    confidence=0.9,
                    reasoning=(
                        f"System 1 Long Exit: Price ${current_price:.2f} broke below "
                        f"{exit_period}-period low ${lower_exit:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            elif current_price > upper_exit:
                return TurtleTradingSignal(
                    signal=TurtleSignal.EXIT_SHORT,
                    system="System1",
                    entry_price=None,
                    stop_loss=None,
                    take_profit=None,
                    confidence=0.9,
                    reasoning=(
                        f"System 1 Short Exit: Price ${current_price:.2f} broke above "
                        f"{exit_period}-period high ${upper_exit:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            return None
            
        except Exception as e:
            self._logger.warning(f"System 1 check failed for {pair}: {e}")
            return None
    
    async def _check_system2(
        self,
        pair: TradingPair,
        current_price: float,
        timeframe: str,
        entry_period: int,
        exit_period: int
    ) -> Optional[TurtleTradingSignal]:
        """Check System 2 breakout signals (long-term).
        
        System 2 Rules:
        - Long Entry: Price > 55-day high
        - Short Entry: Price < 55-day low
        - Long Exit: Price < 20-day low
        - Short Exit: Price > 20-day high
        """
        try:
            # Get entry channels (55-day)
            entry_channels = await self._donchian_service.calculate_donchian_channels(
                pair, timeframe, entry_period
            )
            
            # Get exit channels (20-day)
            exit_channels = await self._donchian_service.calculate_donchian_channels(
                pair, timeframe, exit_period
            )
            
            upper_entry = entry_channels['upper_channel']
            lower_entry = entry_channels['lower_channel']
            upper_exit = exit_channels['upper_channel']
            lower_exit = exit_channels['lower_channel']
            
            # Validate channel relationships
            # Exit channels should be within entry channels (exit period < entry period)
            # For System 2: 20-day exit should be within 55-day entry range
            if lower_exit < lower_entry or upper_exit > upper_entry:
                self._logger.warning(
                    f"Invalid channel relationship for {pair} ({timeframe}): "
                    f"Exit channels (Lower=${lower_exit:.2f}, Upper=${upper_exit:.2f}) "
                    f"outside entry channels (Lower=${lower_entry:.2f}, Upper=${upper_entry:.2f})"
                )
            
            # IMPORTANT: For entry decisions, check entry signals first
            # Exit signals are handled separately by MonitorPositionsUseCase
            # Check for long entry (breakout above 55-day high)
            if current_price > upper_entry:
                # Validate data integrity: ensure current_price is valid and from real exchange
                if current_price <= 0:
                    self._logger.error(f"Invalid current_price for {pair}: {current_price}")
                    return None
                
                # Validate Donchian channels are from real data (not dummy/mock)
                if entry_channels.get('candles_analyzed', 0) < entry_period:
                    self._logger.error(
                        f"Insufficient candles for entry channels: "
                        f"need {entry_period}, got {entry_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                if exit_channels.get('candles_analyzed', 0) < exit_period:
                    self._logger.error(
                        f"Insufficient candles for exit channels: "
                        f"need {exit_period}, got {exit_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                # Calculate stop loss using ATR (Average True Range) - Turtle Trading rule
                # Original Turtle Trading uses 2×ATR for stop loss distance
                # This ensures stop loss is based on volatility, not absolute price levels
                try:
                    atr_period = 20  # Standard ATR period for Turtle Trading
                    atr = await self._donchian_service.calculate_atr(
                        pair, timeframe, atr_period
                    )
                    
                    # Stop loss = Entry Price - (2 × ATR)
                    # This places stop loss 2×ATR below entry, accounting for volatility
                    atr_multiplier = 2.0  # Standard Turtle Trading multiplier
                    stop_loss_distance = atr * atr_multiplier
                    stop_loss_price = current_price - stop_loss_distance
                    
                    # Ensure stop loss is positive and below entry
                    # Cap maximum loss at 10% (stop loss cannot be more than 10% below entry)
                    # For long positions: stop_loss should be >= entry * 0.90 (max 10% loss)
                    max_loss_price = current_price * 0.90  # 10% loss maximum
                    # Use max() to ensure stop_loss is at least max_loss_price (prevents >10% loss)
                    stop_loss_price = max(stop_loss_price, max_loss_price)
                    stop_loss_price = max(stop_loss_price, 0.0001)  # Ensure positive
                    
                    self._logger.debug(
                        f"[Turtle System2] ATR-based stop loss: ATR=${atr:.2f}, "
                        f"Distance=${stop_loss_distance:.2f}, StopLoss=${stop_loss_price:.2f}"
                    )
                    
                except Exception as e:
                    self._logger.warning(
                        f"ATR calculation failed for {pair}, using exit channel fallback: {e}"
                    )
                    # Fallback: Use exit channel lower bound (less ideal but better than nothing)
                    stop_loss_price = max(lower_exit, current_price * 0.95, 0.0001)
                
                # Validate stop loss is below entry price (required for long positions)
                if stop_loss_price >= current_price:
                    self._logger.warning(
                        f"Invalid stop loss for {pair}: ${stop_loss_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.95 as fallback."
                    )
                    stop_loss_price = current_price * 0.95
                
                # Take profit: Use entry channel width as volatility proxy
                # Original Turtle Trading uses 2x ATR, but we use 2x entry channel width as approximation
                # This is mathematically equivalent to: entry_price + 2 * (entry_high - entry_low)
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                take_profit_multiplier = 2.0  # Standard Turtle Trading multiplier
                take_profit_price = current_price + (channel_width * take_profit_multiplier)
                
                # Validate take profit is above entry price (required for long positions)
                if take_profit_price <= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.1 as fallback."
                    )
                    take_profit_price = current_price * 1.1
                
                # Log calculation details for verification
                self._logger.debug(
                    f"[Turtle System2] Long Entry Calculation for {pair} ({timeframe}): "
                    f"Entry=${current_price:.2f}, UpperEntry=${upper_entry:.2f}, LowerEntry=${lower_entry:.2f}, "
                    f"ChannelWidth=${channel_width:.2f}, StopLoss=${stop_loss_price:.2f}, "
                    f"TakeProfit=${take_profit_price:.2f}"
                )
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.BUY_LONG,
                    system="System2",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=0.85,  # Higher confidence for longer-term breakouts
                    reasoning=(
                        f"System 2 Long Entry: Price ${current_price:.2f} broke above "
                        f"{entry_period}-period high ${upper_entry:.2f} on {timeframe} | "
                        f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                        f"Take Profit: ${take_profit_price:.2f} | "
                        f"Donchian Channels (Entry): Upper=${upper_entry:.2f}, Lower=${lower_entry:.2f}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            # Check for short entry (breakdown below 55-day low)
            elif current_price < lower_entry:
                # Validate data integrity
                if current_price <= 0:
                    self._logger.error(f"Invalid current_price for {pair}: {current_price}")
                    return None
                
                # Validate Donchian channels are from real data
                if entry_channels.get('candles_analyzed', 0) < entry_period:
                    self._logger.error(
                        f"Insufficient candles for entry channels: "
                        f"need {entry_period}, got {entry_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                if exit_channels.get('candles_analyzed', 0) < exit_period:
                    self._logger.error(
                        f"Insufficient candles for exit channels: "
                        f"need {exit_period}, got {exit_channels.get('candles_analyzed', 0)}"
                    )
                    return None
                
                # Calculate stop loss using ATR (Average True Range) - Turtle Trading rule
                # For short positions: Stop loss = Entry Price + (2 × ATR)
                try:
                    atr_period = 20  # Standard ATR period for Turtle Trading
                    atr = await self._donchian_service.calculate_atr(
                        pair, timeframe, atr_period
                    )
                    
                    # Stop loss = Entry Price + (2 × ATR)
                    atr_multiplier = 2.0  # Standard Turtle Trading multiplier
                    stop_loss_distance = atr * atr_multiplier
                    stop_loss_price = current_price + stop_loss_distance
                    
                    # Ensure stop loss is above entry
                    stop_loss_price = max(stop_loss_price, current_price * 1.10)  # Min 10% above
                    
                except Exception as e:
                    self._logger.warning(
                        f"ATR calculation failed for {pair}, using exit channel fallback: {e}"
                    )
                    # Fallback: Use exit channel upper bound
                    stop_loss_price = max(upper_exit, current_price * 1.1)
                
                # Validate stop loss is above entry price (required for short positions)
                if stop_loss_price <= current_price:
                    self._logger.warning(
                        f"Invalid stop loss for {pair}: ${stop_loss_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.05 as fallback."
                    )
                    stop_loss_price = current_price * 1.05
                
                # Take profit: Use entry channel width as volatility proxy
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                take_profit_multiplier = 2.0  # Standard Turtle Trading multiplier
                take_profit_price = max(current_price - (channel_width * take_profit_multiplier), 0.0001)  # Ensure positive
                
                # Validate take profit is below entry price (required for short positions)
                if take_profit_price >= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.9 as fallback."
                    )
                    take_profit_price = current_price * 0.9
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.SELL_SHORT,
                    system="System2",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=0.85,
                    reasoning=(
                        f"System 2 Short Entry: Price ${current_price:.2f} broke below "
                        f"{entry_period}-period low ${lower_entry:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            # Check for exit signals (for position monitoring)
            # These are checked after entry signals to allow entry opportunities
            elif current_price < lower_exit:
                self._logger.info(
                    f"[Turtle System2] Long Exit Signal: Price ${current_price:.2f} < "
                    f"Exit Lower ${lower_exit:.2f} (120-period on {timeframe})"
                )
                return TurtleTradingSignal(
                    signal=TurtleSignal.EXIT_LONG,
                    system="System2",
                    entry_price=None,
                    stop_loss=None,
                    take_profit=None,
                    confidence=0.9,
                    reasoning=(
                        f"System 2 Long Exit: Price ${current_price:.2f} broke below "
                        f"{exit_period}-period low ${lower_exit:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            elif current_price > upper_exit:
                return TurtleTradingSignal(
                    signal=TurtleSignal.EXIT_SHORT,
                    system="System2",
                    entry_price=None,
                    stop_loss=None,
                    take_profit=None,
                    confidence=0.9,
                    reasoning=(
                        f"System 2 Short Exit: Price ${current_price:.2f} broke above "
                        f"{exit_period}-period high ${upper_exit:.2f} on {timeframe}"
                    ),
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    }
                )
            
            return None
            
        except Exception as e:
            self._logger.warning(f"System 2 check failed for {pair}: {e}")
            return None

