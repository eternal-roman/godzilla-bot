"""Simplified market analysis using Donchian Channels and Turtle Trading Strategy."""

from dataclasses import dataclass
from datetime import datetime
from typing import List, Dict, Any, Optional
from enum import Enum

from godzillabot.core.value_objects import TradingPair, Price, Percentage
from godzillabot.core.repositories import MarketDataRepository
from godzillabot.application.services.turtle_trading_strategy import (
    TurtleTradingStrategy,
    TurtleSignal,
    TurtleTradingSignal
)


class TechnicalSignal(Enum):
    """Technical analysis signal."""
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class MarketCondition(Enum):
    """Market condition assessment."""
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"


@dataclass
class MarketAnalysisRequest:
    """Request for market analysis."""
    pair: TradingPair
    timeframes: List[str]


@dataclass
class MarketAnalysisResult:
    """Result of market analysis."""
    pair: TradingPair
    timestamp: datetime
    condition: MarketCondition
    signal: TechnicalSignal
    confidence: float
    analysis: str
    risk_level: str
    spread: Percentage
    liquidity_assessment: str
    suggested_entry: Optional[Price] = None
    suggested_stop_loss: Optional[Price] = None
    suggested_take_profit: Optional[Price] = None
    suggested_position_size: float = 1.0
    technical_indicators: Dict[str, Any] = None


class AnalyzeMarketUseCase:
    """Simplified use case for analyzing market conditions using Turtle Trading Strategy."""
    
    def __init__(
        self,
        market_data_repo: MarketDataRepository,
        turtle_strategy: TurtleTradingStrategy
    ):
        """Initialize use case.
        
        Args:
            market_data_repo: Market data repository
            turtle_strategy: Turtle Trading Strategy service
        """
        self._market_data_repo = market_data_repo
        self._turtle_strategy = turtle_strategy
    
    async def execute(self, request: MarketAnalysisRequest) -> MarketAnalysisResult:
        """Execute market analysis using Turtle Trading rules.
        
        Args:
            request: Market analysis request
            
        Returns:
            Market analysis result
            
        Raises:
            ValueError: If no market data is available
        """
        # Filter timeframes to only 4h and 1d
        valid_timeframes = [tf for tf in request.timeframes if tf in ['4h', '1d']]
        if not valid_timeframes:
            valid_timeframes = ['4h', '1d']  # Default to both
        
        # Get latest market data
        market_data = await self._market_data_repo.get_latest(request.pair)
        if not market_data:
            raise ValueError(f"No market data available for {request.pair}")
        
        current_price = float(market_data.last.value)
        
        # Get Turtle Trading signal
        turtle_signal = await self._turtle_strategy.analyze(
            request.pair,
            current_price,
            valid_timeframes
        )
        
        # Convert Turtle signal to TechnicalSignal
        signal = self._convert_turtle_signal(turtle_signal.signal)
        
        # Determine market condition
        condition = self._determine_condition(turtle_signal)
        
        # Calculate confidence from Turtle signal
        confidence = turtle_signal.confidence
        
        # Generate analysis text
        analysis = self._generate_analysis(turtle_signal, market_data)
        
        # Assess risk level (simplified)
        risk_level = self._assess_risk(market_data, turtle_signal)
        
        # Calculate spread
        spread_value = market_data.calculate_spread_percentage()
        
        # Assess liquidity
        liquidity = self._assess_liquidity(spread_value)
        
        # Extract entry/exit prices from Turtle signal
        entry = turtle_signal.entry_price
        stop_loss = turtle_signal.stop_loss
        take_profit = turtle_signal.take_profit
        
        # Calculate position size (simplified - use fixed percentage)
        position_size = 0.1  # 10% of portfolio
        
        # Build technical indicators dict
        technical_indicators = {
            'turtle_system': turtle_signal.system,
            'turtle_signal': turtle_signal.signal.value,
            'donchian_data': turtle_signal.donchian_data,
            'rsi_data': turtle_signal.rsi_data,
            'macd_data': turtle_signal.macd_data,
            'reasoning': turtle_signal.reasoning
        }
        
        return MarketAnalysisResult(
            pair=request.pair,
            timestamp=datetime.now(),
            condition=condition,
            signal=signal,
            confidence=confidence,
            analysis=analysis,
            risk_level=risk_level,
            spread=spread_value,
            liquidity_assessment=liquidity,
            suggested_entry=entry,
            suggested_stop_loss=stop_loss,
            suggested_take_profit=take_profit,
            suggested_position_size=position_size,
            technical_indicators=technical_indicators
        )
    
    def _convert_turtle_signal(self, turtle_signal: TurtleSignal) -> TechnicalSignal:
        """Convert Turtle Trading signal to TechnicalSignal.
        
        For entry decisions, only BUY_LONG and SELL_SHORT are actionable.
        EXIT_LONG and EXIT_SHORT are handled separately by MonitorPositionsUseCase.
        """
        if turtle_signal in [TurtleSignal.BUY_LONG]:
            return TechnicalSignal.BUY
        elif turtle_signal in [TurtleSignal.SELL_SHORT]:
            return TechnicalSignal.SELL
        elif turtle_signal in [TurtleSignal.EXIT_LONG, TurtleSignal.EXIT_SHORT]:
            # Exit signals should not trigger new trades - they're for closing positions
            # Return HOLD so trading cycle doesn't act on exit signals
            return TechnicalSignal.HOLD
        else:
            return TechnicalSignal.HOLD
    
    def _determine_condition(self, turtle_signal: TurtleTradingSignal) -> MarketCondition:
        """Determine market condition from Turtle signal."""
        if turtle_signal.signal == TurtleSignal.BUY_LONG:
            return MarketCondition.BULLISH
        elif turtle_signal.signal == TurtleSignal.SELL_SHORT:
            return MarketCondition.BEARISH
        else:
            return MarketCondition.NEUTRAL
    
    def _generate_analysis(
        self,
        turtle_signal: TurtleTradingSignal,
        market_data
    ) -> str:
        """Generate human-readable analysis."""
        parts = []
        
        parts.append(f"Turtle Trading Analysis ({turtle_signal.system}):")
        parts.append(turtle_signal.reasoning)
        
        if turtle_signal.entry_price:
            parts.append(f"Entry: ${turtle_signal.entry_price.value:.2f}")
        if turtle_signal.stop_loss:
            parts.append(f"Stop Loss: ${turtle_signal.stop_loss.value:.2f}")
        if turtle_signal.take_profit:
            parts.append(f"Take Profit: ${turtle_signal.take_profit.value:.2f}")
        
        # Add RSI info if available
        if turtle_signal.rsi_data:
            rsi_value = turtle_signal.rsi_data.get('rsi', 0)
            rsi_signal = turtle_signal.rsi_data.get('signal', 'NEUTRAL')
            parts.append(f"RSI: {rsi_value:.1f} ({rsi_signal})")
        
        # Add MACD info if available
        if turtle_signal.macd_data:
            macd_signal = turtle_signal.macd_data.get('signal', 'NEUTRAL')
            macd_line = turtle_signal.macd_data.get('macd_line', 0)
            parts.append(f"MACD: {macd_signal} (Line: {macd_line:.4f})")
        
        # Add Donchian channel info if available
        if turtle_signal.donchian_data:
            # For exit signals, show exit channels; for entry signals, show entry channels
            if turtle_signal.signal in [TurtleSignal.EXIT_LONG, TurtleSignal.EXIT_SHORT]:
                exit_data = turtle_signal.donchian_data.get('exit_channels', {})
                if exit_data:
                    parts.append(
                        f"Donchian Channels (Exit): Upper=${exit_data.get('upper_channel', 0):.2f}, "
                        f"Lower=${exit_data.get('lower_channel', 0):.2f}"
                    )
            else:
                entry_data = turtle_signal.donchian_data.get('entry_channels', {})
                if entry_data:
                    parts.append(
                        f"Donchian Channels: Upper=${entry_data.get('upper_channel', 0):.2f}, "
                        f"Lower=${entry_data.get('lower_channel', 0):.2f}"
                    )
        
        return " | ".join(parts)
    
    def _assess_risk(self, market_data, turtle_signal: TurtleTradingSignal) -> str:
        """Assess risk level."""
        spread_pct = market_data.calculate_spread_percentage().value
        
        # Higher confidence = lower risk
        if turtle_signal.confidence >= 0.8:
            base_risk = "low"
        elif turtle_signal.confidence >= 0.6:
            base_risk = "medium"
        else:
            base_risk = "high"
        
        # Adjust for spread
        if spread_pct > 1.0:
            return "high"
        elif spread_pct > 0.5:
            if base_risk == "low":
                return "medium"
            return base_risk
        
        return base_risk
    
    def _assess_liquidity(self, spread: Percentage) -> str:
        """Assess market liquidity based on spread."""
        spread_value = spread.value
        
        if spread_value < 0.1:  # 0.1%
            return "excellent"
        elif spread_value < 0.5:  # 0.5%
            return "good"
        elif spread_value < 1.0:  # 1%
            return "fair"
        else:
            return "poor"
