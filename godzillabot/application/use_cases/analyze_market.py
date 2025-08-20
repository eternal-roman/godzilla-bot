"""Analyze market use case."""

from dataclasses import dataclass
from datetime import datetime
from typing import List, Dict, Any, Optional
from enum import Enum

from godzillabot.core.value_objects import TradingPair, Price, Percentage
from godzillabot.core.repositories import MarketDataRepository
import godzillabot.core.entities_ext  # Import extensions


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
    VOLATILE = "VOLATILE"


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


class TechnicalAnalysisService:
    """Interface for technical analysis service."""
    
    async def analyze_pair(self, pair: TradingPair, timeframes: List[str]) -> Dict[str, Any]:
        """Analyze market pair with technical indicators for multiple timeframes."""
        raise NotImplementedError


class AnalyzeMarketUseCase:
    """Use case for analyzing market conditions."""
    
    def __init__(
        self,
        market_data_repo: MarketDataRepository,
        ta_service: TechnicalAnalysisService
    ):
        """Initialize use case.
        
        Args:
            market_data_repo: Market data repository
            ta_service: Technical analysis service
        """
        self._market_data_repo = market_data_repo
        self._ta_service = ta_service
    
    async def execute(self, request: MarketAnalysisRequest) -> MarketAnalysisResult:
        """Execute market analysis.
        
        Args:
            request: Market analysis request
            
        Returns:
            Market analysis result
            
        Raises:
            ValueError: If no market data is available
        """
        # Get latest market data
        market_data = await self._market_data_repo.get_latest(request.pair)
        if not market_data:
            raise ValueError(f"No market data available for {request.pair}")
        
        # Perform technical analysis
        ta_result = await self._ta_service.analyze_pair(request.pair, request.timeframes)
        
        # Analyze market condition
        condition = self._determine_condition(ta_result, market_data)
        
        # Generate trading signal
        signal = self._generate_signal(condition, ta_result)
        
        # Calculate confidence
        confidence = self._calculate_confidence(ta_result, condition)
        
        # Generate analysis text
        analysis = self._generate_analysis(ta_result, condition, market_data)
        
        # Assess risk level
        risk_level = self._assess_risk(ta_result, market_data)
        
        # Calculate spread
        spread_value = market_data.calculate_spread_percentage()
        
        # Assess liquidity
        liquidity = self._assess_liquidity(spread_value, ta_result.get("volume_trend"))
        
        # Generate trade suggestions
        entry, stop_loss, take_profit = self._generate_trade_suggestions(
            market_data, ta_result, condition, signal
        )
        
        # Calculate position size based on volatility
        position_size = self._calculate_position_size(ta_result, risk_level)
        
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
            technical_indicators=ta_result
        )
    
    def _determine_condition(self, ta_result: Dict[str, Any], market_data) -> MarketCondition:
        """Determine market condition based on technical analysis."""
        trend = ta_result.get("trend", "unknown")
        volatility = ta_result.get("volatility", 0)
        
        # Check for high volatility first
        if volatility > 0.1 or trend == "volatile":  # 10% volatility threshold
            return MarketCondition.VOLATILE
        
        # Check trend
        if trend == "uptrend":
            return MarketCondition.BULLISH
        elif trend == "downtrend":
            return MarketCondition.BEARISH
        else:
            return MarketCondition.NEUTRAL
    
    def _generate_signal(self, condition: MarketCondition, ta_result: Dict[str, Any]) -> TechnicalSignal:
        """Generate trading signal based on condition and indicators."""
        rsi = ta_result.get("rsi", 50)
        macd_signal = ta_result.get("macd_signal", "neutral")
        
        if condition == MarketCondition.BULLISH:
            # Additional confirmation from indicators
            if rsi < 70 and macd_signal == "bullish":
                return TechnicalSignal.BUY
            elif rsi > 70:
                return TechnicalSignal.HOLD  # Overbought
            else:
                return TechnicalSignal.BUY
        
        elif condition == MarketCondition.BEARISH:
            if rsi > 30 and macd_signal == "bearish":
                return TechnicalSignal.SELL
            elif rsi < 30 and macd_signal == "bearish":
                return TechnicalSignal.SELL  # Oversold but trend confirms
            elif rsi < 30:
                return TechnicalSignal.HOLD  # Oversold without confirmation
            else:
                return TechnicalSignal.SELL
        
        else:  # NEUTRAL or VOLATILE
            return TechnicalSignal.HOLD
    
    def _calculate_confidence(self, ta_result: Dict[str, Any], condition: MarketCondition) -> float:
        """Calculate confidence level for the analysis."""
        base_confidence = 0.5
        
        # Trend alignment
        trend = ta_result.get("trend", "unknown")
        if (condition == MarketCondition.BULLISH and trend == "uptrend") or \
           (condition == MarketCondition.BEARISH and trend == "downtrend"):
            base_confidence += 0.2
        
        # Indicator alignment
        rsi = ta_result.get("rsi", 50)
        macd_signal = ta_result.get("macd_signal", "neutral")
        
        if condition == MarketCondition.BULLISH:
            if 40 < rsi < 70:
                base_confidence += 0.1
            if macd_signal == "bullish":
                base_confidence += 0.15
        elif condition == MarketCondition.BEARISH:
            if 30 < rsi < 60:
                base_confidence += 0.1
            if macd_signal == "bearish":
                base_confidence += 0.15
        
        # Volume confirmation
        volume_trend = ta_result.get("volume_trend", "stable")
        if volume_trend == "increasing":
            base_confidence += 0.1
        
        # Cap confidence for volatile markets
        if condition == MarketCondition.VOLATILE:
            base_confidence = min(base_confidence, 0.6)
        
        return min(base_confidence, 0.95)  # Cap at 95%
    
    def _generate_analysis(self, ta_result: Dict[str, Any], condition: MarketCondition, market_data) -> str:
        """Generate human-readable analysis."""
        analysis_parts = []
        
        # Market condition
        analysis_parts.append(f"Market is in a {condition.value.lower()} state.")
        
        # RSI analysis
        rsi = ta_result.get("rsi", 50)
        if rsi > 70:
            analysis_parts.append("RSI indicates overbought conditions.")
        elif rsi < 30:
            analysis_parts.append("RSI indicates oversold conditions.")
        elif rsi > 60:
            analysis_parts.append("RSI showing strength.")
        elif rsi < 40:
            analysis_parts.append("RSI showing weakness.")
        else:
            analysis_parts.append("RSI in neutral territory.")
        
        # MACD analysis
        macd_signal = ta_result.get("macd_signal", "neutral")
        if macd_signal == "bullish":
            analysis_parts.append("MACD bullish crossover detected.")
        elif macd_signal == "bearish":
            analysis_parts.append("MACD bearish crossover detected.")
        
        # Trend analysis
        trend = ta_result.get("trend", "unknown")
        if trend == "uptrend":
            analysis_parts.append("Price is in an established uptrend.")
        elif trend == "downtrend":
            analysis_parts.append("Price is in an established downtrend.")
        elif trend == "sideways":
            analysis_parts.append("Market is ranging between support and resistance.")
        elif trend == "volatile":
            analysis_parts.append("High volatility detected - caution advised.")
        
        # Volume analysis
        volume_trend = ta_result.get("volume_trend", "stable")
        if volume_trend == "increasing":
            analysis_parts.append("Volume is increasing, confirming the move.")
        elif volume_trend == "decreasing":
            analysis_parts.append("Volume is decreasing, suggesting weakening momentum.")
        elif volume_trend == "spiking":
            analysis_parts.append("Volume spike detected - significant activity.")
        
        # Support/Resistance
        support = ta_result.get("support")
        resistance = ta_result.get("resistance")
        if support and resistance:
            analysis_parts.append(
                f"Key levels: Support at ${support:,.2f}, Resistance at ${resistance:,.2f}."
            )
        
        return " ".join(analysis_parts)
    
    def _assess_risk(self, ta_result: Dict[str, Any], market_data) -> str:
        """Assess risk level."""
        volatility = ta_result.get("volatility", 0)
        spread_pct = market_data.calculate_spread_percentage().value
        
        risk_score = 0
        
        # Volatility risk
        if volatility > 0.15:  # 15%
            risk_score += 3
        elif volatility > 0.1:  # 10%
            risk_score += 2
        elif volatility > 0.05:  # 5%
            risk_score += 1
        
        # Spread risk
        if spread_pct > 1.0:  # 1%
            risk_score += 2
        elif spread_pct > 0.5:  # 0.5%
            risk_score += 1
        
        # Trend risk
        trend = ta_result.get("trend", "unknown")
        if trend == "volatile":
            risk_score += 2
        
        # Determine risk level
        if risk_score >= 5:
            return "high"
        elif risk_score >= 3:
            return "medium"
        else:
            return "low"
    
    def _assess_liquidity(self, spread: Percentage, volume_trend: str) -> str:
        """Assess market liquidity."""
        spread_value = spread.value
        
        if spread_value < 0.1:  # 0.1%
            base_liquidity = "excellent"
        elif spread_value < 0.5:  # 0.5%
            base_liquidity = "good"
        elif spread_value < 1.0:  # 1%
            base_liquidity = "fair"
        else:
            base_liquidity = "poor"
        
        # Adjust for volume
        if volume_trend == "increasing" and base_liquidity in ["good", "fair"]:
            return "good"
        elif volume_trend == "decreasing" and base_liquidity in ["good", "fair"]:
            return "fair"
        
        return base_liquidity
    
    def _generate_trade_suggestions(
        self,
        market_data,
        ta_result: Dict[str, Any],
        condition: MarketCondition,
        signal: TechnicalSignal
    ) -> tuple[Optional[Price], Optional[Price], Optional[Price]]:
        """Generate trade entry, stop loss, and take profit suggestions."""
        if signal == TechnicalSignal.HOLD:
            return None, None, None
        
        # Entry price
        if signal == TechnicalSignal.BUY:
            entry = market_data.ask  # Buy at ask
        else:  # SELL
            entry = market_data.bid  # Sell at bid
        
        # Use support/resistance for stop loss and take profit
        support = Price(ta_result.get("support", float(market_data.low_24h.value) if market_data.low_24h else float(market_data.last.value) * 0.98))
        resistance = Price(ta_result.get("resistance", float(market_data.high_24h.value) if market_data.high_24h else float(market_data.last.value) * 1.02))
        
        if signal == TechnicalSignal.BUY:
            # Stop loss below support
            stop_loss = Price(float(support.value) * 0.99)
            # Take profit at resistance
            take_profit = resistance
        else:  # SELL
            # Stop loss above resistance
            stop_loss = Price(float(resistance.value) * 1.01)
            # Take profit at support
            take_profit = support
        
        return entry, stop_loss, take_profit
    
    def _calculate_position_size(self, ta_result: Dict[str, Any], risk_level: str) -> float:
        """Calculate suggested position size based on risk."""
        base_size = 1.0
        
        # Reduce size for high risk
        if risk_level == "high":
            base_size *= 0.5
        elif risk_level == "medium":
            base_size *= 0.75
        
        # Reduce size for high volatility
        volatility = ta_result.get("volatility", 0)
        if volatility > 0.15:  # 15%
            base_size *= 0.5
        elif volatility > 0.1:  # 10%
            base_size *= 0.75
        
        return max(base_size, 0.1)  # Minimum 10% position