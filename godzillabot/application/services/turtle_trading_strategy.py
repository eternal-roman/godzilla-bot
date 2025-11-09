"""Turtle Trading Strategy implementation using Donchian Channels, RSI, and MACD."""

from dataclasses import dataclass
from typing import Dict, Any, Optional, List
from enum import Enum
from datetime import datetime

from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.infrastructure.analysis.donchian_service import DonchianChannelsService
from godzillabot.infrastructure.analysis.rsi_service import RSIService
from godzillabot.infrastructure.analysis.macd_service import MACDService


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
    rsi_data: Optional[Dict[str, Any]] = None
    macd_data: Optional[Dict[str, Any]] = None


class TurtleTradingStrategy:
    """Turtle Trading Strategy implementation with RSI and MACD confirmation.
    
    Based on the original Turtle Trading rules enhanced with RSI and MACD:
    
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
    
    Enhanced with RSI and MACD:
    - RSI confirms momentum (50-70 for bullish, 30-50 for bearish)
    - MACD confirms trend direction (bullish crossover for buy, bearish for sell)
    - Combined signals increase confidence and filter false breakouts
    
    Position Sizing:
    - Uses fixed percentage allocation (10% default) - NOT original Turtle Trading N-factor method
    - Original Turtle Trading uses: Unit = Account Risk / (N × Dollar per Point) where N = ATR
    - Risk 1-2% of portfolio per trade (aligned with Turtle Trading risk management)
    - Stop loss uses ATR (Average True Range) - 2×ATR distance from entry price (CORRECT)
    - Exit signals use exit channel levels (10-day for System 1, 20-day for System 2) (CORRECT)
    - NOTE: Original Turtle Trading does NOT use fixed take profit - exits use exit signals only
    """
    
    # Pairs excluded from analysis (accumulation-only, not traded)
    EXCLUDED_PAIRS = {"BTC/USD"}
    
    def __init__(
        self,
        donchian_service: DonchianChannelsService,
        rsi_service: Optional[RSIService] = None,
        macd_service: Optional[MACDService] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize Turtle Trading Strategy.
        
        Args:
            donchian_service: Donchian Channels service
            rsi_service: Optional RSI service for momentum confirmation
            macd_service: Optional MACD service for trend confirmation
            logger: Optional logger
        """
        self._donchian_service = donchian_service
        self._rsi_service = rsi_service
        self._macd_service = macd_service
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
            
            # Return strongest signal with conflict resolution
            if signals:
                # CRITICAL: Exit signals take priority over entry signals
                # If we have EXIT_LONG signals, prioritize them (for position management)
                exit_signals = [s for s in signals if s.signal == TurtleSignal.EXIT_LONG]
                if exit_signals:
                    # Among exit signals, prioritize System 2 (longer-term trend)
                    system2_exit = [s for s in exit_signals if s.system == "System2"]
                    if system2_exit:
                        return system2_exit[0]
                    return exit_signals[0]
                
                # For entry signals, prioritize System 2 for longer-term trends
                entry_signals = [s for s in signals if s.signal in [TurtleSignal.BUY_LONG, TurtleSignal.SELL_SHORT]]
                if entry_signals:
                    system2_entry = [s for s in entry_signals if s.system == "System2"]
                    if system2_entry:
                        return system2_entry[0]
                    return entry_signals[0]
                
                # Fallback: return first signal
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
                
                # Take profit: Optional target for display purposes only
                # NOTE: Original Turtle Trading does NOT use fixed take profit levels.
                # Exits are handled by exit signals (10-day low for System 1, 20-day low for System 2).
                # This take profit is informational only - actual exits use Donchian exit channels.
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                # Calculate optional take profit target (2x channel width as volatility proxy)
                # This is NOT part of original Turtle Trading but provided for reference
                take_profit_multiplier = 2.0
                take_profit_price = current_price + (channel_width * take_profit_multiplier)
                
                # Validate take profit is above entry price (required for long positions)
                if take_profit_price <= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.1 as fallback."
                    )
                    take_profit_price = current_price * 1.1
                
                # Validate with RSI and MACD
                base_reasoning = (
                    f"System 1 Long Entry: Price ${current_price:.2f} broke above "
                    f"{entry_period}-period high ${upper_entry:.2f} on {timeframe} | "
                    f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                    f"Take Profit: ${take_profit_price:.2f} | "
                    f"Donchian Channels (Entry): Upper=${upper_entry:.2f}, Lower=${lower_entry:.2f}"
                )
                
                adjusted_confidence, enhanced_reasoning, rsi_data, macd_data = await self._validate_with_rsi_macd(
                    pair, timeframe, TurtleSignal.BUY_LONG, 0.75, base_reasoning
                )
                
                # CRITICAL: Check for strong conflicts BEFORE creating signal
                # If BOTH RSI and MACD conflict, filter out the signal completely
                rsi_conflicts = False
                macd_conflicts = False
                rsi_value = None
                macd_signal_value = None
                
                if rsi_data and isinstance(rsi_data, dict):
                    rsi_value = rsi_data.get('rsi', 50.0)
                    # For BUY: RSI < 50 indicates weak/conflicting momentum
                    if rsi_value < 50:
                        rsi_conflicts = True
                        self._logger.debug(
                            f"[Conflict Check] {pair} System1 BUY: RSI conflict detected (RSI={rsi_value:.1f} < 50)"
                        )
                
                if macd_data and isinstance(macd_data, dict):
                    macd_signal_value = macd_data.get('signal', 'NEUTRAL')
                    # For BUY: BEARISH or BEARISH_CROSSOVER indicates conflict
                    if macd_signal_value in ['BEARISH_CROSSOVER', 'BEARISH']:
                        macd_conflicts = True
                        self._logger.debug(
                            f"[Conflict Check] {pair} System1 BUY: MACD conflict detected (MACD={macd_signal_value})"
                        )
                
                # If BOTH indicators conflict, filter out the signal (return None = no signal = HOLD)
                if rsi_conflicts and macd_conflicts:
                    self._logger.info(
                        f"[Turtle System1] 🚫 FILTERED BUY signal for {pair} - "
                        f"BOTH RSI ({rsi_value:.1f}) and MACD ({macd_signal_value}) conflict with buy signal. "
                        f"Confidence would be {adjusted_confidence:.2f}. Converting to HOLD."
                    )
                    return None  # Don't create signal at all - this prevents it from appearing in output
                
                # Filter out low-confidence signals (RSI/MACD conflicts)
                if adjusted_confidence < 0.5:
                    self._logger.info(
                        f"[Turtle System1] Filtered BUY signal for {pair} - "
                        f"confidence too low ({adjusted_confidence:.2f}) after RSI/MACD validation"
                    )
                    return None
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.BUY_LONG,
                    system="System1",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=adjusted_confidence,
                    reasoning=enhanced_reasoning,
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    },
                    rsi_data=rsi_data,
                    macd_data=macd_data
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
                
                # Take profit: Optional target for display purposes only
                # NOTE: Original Turtle Trading does NOT use fixed take profit levels.
                # Exits are handled by exit signals (10-day high for System 1, 20-day high for System 2).
                # This take profit is informational only - actual exits use Donchian exit channels.
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                # Calculate optional take profit target (2x channel width as volatility proxy)
                # This is NOT part of original Turtle Trading but provided for reference
                take_profit_multiplier = 2.0
                take_profit_price = max(current_price - (channel_width * take_profit_multiplier), 0.0001)  # Ensure positive
                
                # Validate take profit is below entry price (required for short positions)
                if take_profit_price >= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.9 as fallback."
                    )
                    take_profit_price = current_price * 0.9
                
                # Validate with RSI and MACD
                base_reasoning = (
                    f"System 1 Short Entry: Price ${current_price:.2f} broke below "
                    f"{entry_period}-period low ${lower_entry:.2f} on {timeframe} | "
                    f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                    f"Take Profit: ${take_profit_price:.2f}"
                )
                
                adjusted_confidence, enhanced_reasoning, rsi_data, macd_data = await self._validate_with_rsi_macd(
                    pair, timeframe, TurtleSignal.SELL_SHORT, 0.75, base_reasoning
                )
                
                # Filter out low-confidence signals (RSI/MACD conflicts)
                if adjusted_confidence < 0.5:
                    self._logger.info(
                        f"[Turtle System1] Filtered SELL signal for {pair} - "
                        f"confidence too low ({adjusted_confidence:.2f}) after RSI/MACD validation"
                    )
                    return None
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.SELL_SHORT,
                    system="System1",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=adjusted_confidence,
                    reasoning=enhanced_reasoning,
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    },
                    rsi_data=rsi_data,
                    macd_data=macd_data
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
    
    async def _validate_with_rsi_macd(
        self,
        pair: TradingPair,
        timeframe: str,
        signal_type: TurtleSignal,
        base_confidence: float,
        base_reasoning: str
    ) -> tuple:
        """Validate signal with RSI and MACD confirmation.
        
        Args:
            pair: Trading pair
            timeframe: Timeframe (4h or 1d)
            signal_type: BUY_LONG or SELL_SHORT
            base_confidence: Base confidence from Donchian breakout
            base_reasoning: Base reasoning string
            
        Returns:
            Tuple of (adjusted_confidence, enhanced_reasoning, rsi_data, macd_data)
        """
        rsi_data = None
        macd_data = None
        confidence_adjustment = 0.0
        rsi_reasoning = ""
        macd_reasoning = ""
        
        try:
            # Calculate RSI if service available
            if self._rsi_service:
                try:
                    rsi_data = await self._rsi_service.calculate_rsi(pair, timeframe, period=14)
                    rsi_value = rsi_data.get('rsi', 50.0)
                    rsi_signal = rsi_data.get('signal', 'NEUTRAL')
                    
                    if signal_type == TurtleSignal.BUY_LONG:
                        # For BUY: RSI should be 50-70 (bullish momentum, not overbought)
                        if 50 <= rsi_value <= 70:
                            confidence_adjustment += 0.10
                            rsi_reasoning = f"RSI={rsi_value:.1f} confirms bullish momentum"
                        elif rsi_value > 70:
                            confidence_adjustment -= 0.15
                            rsi_reasoning = f"RSI={rsi_value:.1f} overbought - potential false breakout"
                        elif rsi_value < 50:
                            confidence_adjustment -= 0.10
                            rsi_reasoning = f"RSI={rsi_value:.1f} weak momentum"
                    elif signal_type == TurtleSignal.SELL_SHORT:
                        # For SELL: RSI should be 30-50 (bearish momentum, not oversold)
                        if 30 <= rsi_value <= 50:
                            confidence_adjustment += 0.10
                            rsi_reasoning = f"RSI={rsi_value:.1f} confirms bearish momentum"
                        elif rsi_value < 30:
                            confidence_adjustment -= 0.15
                            rsi_reasoning = f"RSI={rsi_value:.1f} oversold - potential false breakdown"
                        elif rsi_value > 50:
                            confidence_adjustment -= 0.10
                            rsi_reasoning = f"RSI={rsi_value:.1f} weak bearish momentum"
                    
                except Exception as e:
                    self._logger.warning(f"RSI calculation failed for {pair}: {e}")
            
            # Calculate MACD if service available
            if self._macd_service:
                try:
                    macd_data = await self._macd_service.calculate_macd(
                        pair, timeframe, fast_period=12, slow_period=26, signal_period=9
                    )
                    macd_signal = macd_data.get('signal', 'NEUTRAL')
                    macd_crossover = macd_data.get('crossover', '')
                    
                    if signal_type == TurtleSignal.BUY_LONG:
                        # For BUY: MACD should be bullish
                        if macd_signal in ['BULLISH_CROSSOVER', 'BULLISH']:
                            confidence_adjustment += 0.10
                            macd_reasoning = f"MACD {macd_signal.lower()} confirms bullish trend"
                        elif macd_signal in ['BEARISH_CROSSOVER', 'BEARISH']:
                            confidence_adjustment -= 0.20
                            macd_reasoning = f"MACD {macd_signal.lower()} conflicts with buy signal"
                        else:
                            macd_reasoning = f"MACD {macd_signal.lower()} - neutral"
                    elif signal_type == TurtleSignal.SELL_SHORT:
                        # For SELL: MACD should be bearish
                        if macd_signal in ['BEARISH_CROSSOVER', 'BEARISH']:
                            confidence_adjustment += 0.10
                            macd_reasoning = f"MACD {macd_signal.lower()} confirms bearish trend"
                        elif macd_signal in ['BULLISH_CROSSOVER', 'BULLISH']:
                            confidence_adjustment -= 0.20
                            macd_reasoning = f"MACD {macd_signal.lower()} conflicts with sell signal"
                        else:
                            macd_reasoning = f"MACD {macd_signal.lower()} - neutral"
                    
                except Exception as e:
                    self._logger.warning(f"MACD calculation failed for {pair}: {e}")
            
            # Calculate adjusted confidence
            adjusted_confidence = max(0.0, min(1.0, base_confidence + confidence_adjustment))
            
            # Build enhanced reasoning
            enhanced_reasoning = base_reasoning
            if rsi_reasoning:
                enhanced_reasoning += f" | {rsi_reasoning}"
            if macd_reasoning:
                enhanced_reasoning += f" | {macd_reasoning}"
            
            return adjusted_confidence, enhanced_reasoning, rsi_data, macd_data
            
        except Exception as e:
            self._logger.warning(f"RSI/MACD validation failed for {pair}: {e}")
            return base_confidence, base_reasoning, None, None
    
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
                
                # Take profit: Optional target for display purposes only
                # NOTE: Original Turtle Trading does NOT use fixed take profit levels.
                # Exits are handled by exit signals (20-day low for System 2).
                # This take profit is informational only - actual exits use Donchian exit channels.
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                # Calculate optional take profit target (2x channel width as volatility proxy)
                # This is NOT part of original Turtle Trading but provided for reference
                take_profit_multiplier = 2.0
                take_profit_price = current_price + (channel_width * take_profit_multiplier)
                
                # Validate take profit is above entry price (required for long positions)
                if take_profit_price <= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} <= entry ${current_price:.2f}. "
                        f"Using entry * 1.1 as fallback."
                    )
                    take_profit_price = current_price * 1.1
                
                # Validate with RSI and MACD
                base_reasoning = (
                    f"System 2 Long Entry: Price ${current_price:.2f} broke above "
                    f"{entry_period}-period high ${upper_entry:.2f} on {timeframe} | "
                    f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                    f"Take Profit: ${take_profit_price:.2f} | "
                    f"Donchian Channels (Entry): Upper=${upper_entry:.2f}, Lower=${lower_entry:.2f}"
                )
                
                adjusted_confidence, enhanced_reasoning, rsi_data, macd_data = await self._validate_with_rsi_macd(
                    pair, timeframe, TurtleSignal.BUY_LONG, 0.85, base_reasoning
                )
                
                # CRITICAL: Check for strong conflicts BEFORE creating signal
                # If BOTH RSI and MACD conflict, filter out the signal completely
                rsi_conflicts = False
                macd_conflicts = False
                rsi_value = None
                macd_signal_value = None
                
                if rsi_data and isinstance(rsi_data, dict):
                    rsi_value = rsi_data.get('rsi', 50.0)
                    # For BUY: RSI < 50 indicates weak/conflicting momentum
                    if rsi_value < 50:
                        rsi_conflicts = True
                        self._logger.debug(
                            f"[Conflict Check] {pair} System2 BUY: RSI conflict detected (RSI={rsi_value:.1f} < 50)"
                        )
                
                if macd_data and isinstance(macd_data, dict):
                    macd_signal_value = macd_data.get('signal', 'NEUTRAL')
                    # For BUY: BEARISH or BEARISH_CROSSOVER indicates conflict
                    if macd_signal_value in ['BEARISH_CROSSOVER', 'BEARISH']:
                        macd_conflicts = True
                        self._logger.debug(
                            f"[Conflict Check] {pair} System2 BUY: MACD conflict detected (MACD={macd_signal_value})"
                        )
                
                # If BOTH indicators conflict, filter out the signal (return None = no signal = HOLD)
                if rsi_conflicts and macd_conflicts:
                    self._logger.info(
                        f"[Turtle System2] 🚫 FILTERED BUY signal for {pair} - "
                        f"BOTH RSI ({rsi_value:.1f}) and MACD ({macd_signal_value}) conflict with buy signal. "
                        f"Confidence would be {adjusted_confidence:.2f}. Converting to HOLD."
                    )
                    return None  # Don't create signal at all - this prevents it from appearing in output
                
                # Filter out low-confidence signals (RSI/MACD conflicts)
                if adjusted_confidence < 0.5:
                    self._logger.info(
                        f"[Turtle System2] Filtered BUY signal for {pair} - "
                        f"confidence too low ({adjusted_confidence:.2f}) after RSI/MACD validation"
                    )
                    return None
                
                # Log calculation details for verification
                self._logger.debug(
                    f"[Turtle System2] Long Entry Calculation for {pair} ({timeframe}): "
                    f"Entry=${current_price:.2f}, UpperEntry=${upper_entry:.2f}, LowerEntry=${lower_entry:.2f}, "
                    f"ChannelWidth=${channel_width:.2f}, StopLoss=${stop_loss_price:.2f}, "
                    f"TakeProfit=${take_profit_price:.2f}, Confidence={adjusted_confidence:.2f}"
                )
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.BUY_LONG,
                    system="System2",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=adjusted_confidence,
                    reasoning=enhanced_reasoning,
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    },
                    rsi_data=rsi_data,
                    macd_data=macd_data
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
                
                # Take profit: Optional target for display purposes only
                # NOTE: Original Turtle Trading does NOT use fixed take profit levels.
                # Exits are handled by exit signals (10-day high for System 1, 20-day high for System 2).
                # This take profit is informational only - actual exits use Donchian exit channels.
                channel_width = upper_entry - lower_entry
                if channel_width <= 0:
                    self._logger.error(f"Invalid channel width for {pair}: {channel_width}")
                    return None
                
                # Calculate optional take profit target (2x channel width as volatility proxy)
                # This is NOT part of original Turtle Trading but provided for reference
                take_profit_multiplier = 2.0
                take_profit_price = max(current_price - (channel_width * take_profit_multiplier), 0.0001)  # Ensure positive
                
                # Validate take profit is below entry price (required for short positions)
                if take_profit_price >= current_price:
                    self._logger.warning(
                        f"Invalid take profit for {pair}: ${take_profit_price:.2f} >= entry ${current_price:.2f}. "
                        f"Using entry * 0.9 as fallback."
                    )
                    take_profit_price = current_price * 0.9
                
                # Validate with RSI and MACD
                base_reasoning = (
                    f"System 2 Short Entry: Price ${current_price:.2f} broke below "
                    f"{entry_period}-period low ${lower_entry:.2f} on {timeframe} | "
                    f"Entry: ${current_price:.2f} | Stop Loss: ${stop_loss_price:.2f} (ATR-based) | "
                    f"Take Profit: ${take_profit_price:.2f}"
                )
                
                adjusted_confidence, enhanced_reasoning, rsi_data, macd_data = await self._validate_with_rsi_macd(
                    pair, timeframe, TurtleSignal.SELL_SHORT, 0.85, base_reasoning
                )
                
                # Filter out low-confidence signals (RSI/MACD conflicts)
                if adjusted_confidence < 0.5:
                    self._logger.info(
                        f"[Turtle System2] Filtered SELL signal for {pair} - "
                        f"confidence too low ({adjusted_confidence:.2f}) after RSI/MACD validation"
                    )
                    return None
                
                return TurtleTradingSignal(
                    signal=TurtleSignal.SELL_SHORT,
                    system="System2",
                    entry_price=Price(current_price),
                    stop_loss=Price(stop_loss_price),
                    take_profit=Price(take_profit_price),
                    confidence=adjusted_confidence,
                    reasoning=enhanced_reasoning,
                    donchian_data={
                        'entry_channels': entry_channels,
                        'exit_channels': exit_channels
                    },
                    rsi_data=rsi_data,
                    macd_data=macd_data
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
                self._logger.info(
                    f"[Turtle System2] Short Exit Signal: Price ${current_price:.2f} > "
                    f"Exit Upper ${upper_exit:.2f} ({exit_period}-period on {timeframe})"
                )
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

