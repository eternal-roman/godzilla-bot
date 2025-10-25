"""Multi-stage AI orchestrator for sophisticated market analysis."""

import asyncio
import json
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
from enum import Enum

from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.analysis.enhanced_market_data_service import (
    EnhancedMarketDataService, ComprehensiveMarketData
)
from godzillabot.infrastructure.logging import StructuredLogger, DualLoggingAdapter
from godzillabot.shared.constants import Colors


class AnalysisStage(Enum):
    """AI analysis stages."""
    QUICK_ASSESSMENT = "quick_assessment"
    DEEP_ANALYSIS = "deep_analysis"
    VALIDATION = "validation"


class QuickDecision(Enum):
    """Quick assessment decision types."""
    HOLD = "HOLD"
    QUICK_TRADE = "QUICK_TRADE"
    DEEP_ANALYSIS = "DEEP_ANALYSIS"


@dataclass
class QuickAssessmentResult:
    """Result of quick AI assessment."""
    decision: QuickDecision
    confidence: float
    reasoning: str
    estimated_deep_analysis_time: Optional[int] = None  # seconds
    immediate_action: Optional[Dict[str, Any]] = None


@dataclass
class DeepAnalysisResult:
    """Result of deep AI analysis."""
    action: str  # BUY, SELL, HOLD
    confidence: float
    reasoning: str
    strategy: Dict[str, Any]
    risk_assessment: str
    position_sizing: Dict[str, Any]
    entry_exit_levels: Dict[str, Any]
    time_horizon: str


@dataclass
class AIAnalysisResult:
    """Complete AI analysis result."""
    pair: TradingPair
    timestamp: datetime
    stage_completed: AnalysisStage
    quick_assessment: Optional[QuickAssessmentResult] = None
    deep_analysis: Optional[DeepAnalysisResult] = None
    total_analysis_time: float = 0.0
    data_quality_score: float = 1.0


class MultiStageAIOrchestrator:
    """Orchestrates sophisticated multi-stage AI analysis."""
    
    def __init__(
        self,
        ai_service,
        enhanced_data_service: EnhancedMarketDataService,
        dual_logger: Optional[DualLoggingAdapter] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize multi-stage AI orchestrator.
        
        Args:
            ai_service: AI service (Grok)
            enhanced_data_service: Enhanced market data service
            dual_logger: Optional dual logging adapter
            logger: Optional logger
        """
        self._ai_service = ai_service
        self._enhanced_data_service = enhanced_data_service
        self._dual_logger = dual_logger
        self._logger = logger or StructuredLogger(__name__)
        
        # Performance tracking
        self._analysis_history: Dict[str, AIAnalysisResult] = {}
        self._performance_metrics = {
            'quick_assessments': 0,
            'deep_analyses': 0,
            'avg_quick_time': 0.0,
            'avg_deep_time': 0.0,
            'accuracy_score': 0.0
        }
    
    async def get_intelligent_trading_decision(
        self,
        pair: TradingPair,
        portfolio_status: Any,
        force_deep_analysis: bool = False
    ) -> AIAnalysisResult:
        """Get intelligent trading decision through multi-stage analysis.
        
        Args:
            pair: Trading pair to analyze
            portfolio_status: Current portfolio status
            force_deep_analysis: Force deep analysis regardless of quick assessment
            
        Returns:
            Complete AI analysis result
        """
        start_time = datetime.now()
        
        try:
            self._logger.info(f"Starting intelligent analysis for {pair}")
            if self._dual_logger:
                self._dual_logger.console.info(f"[AI Analysis] Starting intelligent analysis for {pair}")
            
            # Stage 1: Collect comprehensive market data
            self._log_stage("Collecting comprehensive market data")
            market_data = await self._enhanced_data_service.get_comprehensive_market_data(pair)
            data_quality_score = self._assess_data_quality(market_data)
            
            # Stage 2: Quick assessment
            self._log_stage("Performing quick AI assessment")
            quick_result = await self._perform_quick_assessment(market_data, portfolio_status)
            
            analysis_result = AIAnalysisResult(
                pair=pair,
                timestamp=start_time,
                stage_completed=AnalysisStage.QUICK_ASSESSMENT,
                quick_assessment=quick_result,
                data_quality_score=data_quality_score
            )
            
            # Stage 3: Conditional deep analysis
            if (quick_result.decision == QuickDecision.DEEP_ANALYSIS or force_deep_analysis):
                estimated_time = quick_result.estimated_deep_analysis_time or 60
                self._log_stage(f"Performing deep AI analysis (estimated: {estimated_time}s)")
                
                deep_result = await self._perform_deep_analysis(
                    market_data, portfolio_status, quick_result, estimated_time
                )
                
                analysis_result.deep_analysis = deep_result
                analysis_result.stage_completed = AnalysisStage.DEEP_ANALYSIS
            
            # Calculate total analysis time
            total_time = (datetime.now() - start_time).total_seconds()
            analysis_result.total_analysis_time = total_time
            
            # Store for performance tracking
            self._analysis_history[f"{pair}_{start_time.isoformat()}"] = analysis_result
            self._update_performance_metrics(analysis_result)
            
            # Log final result
            self._log_final_result(analysis_result)
            
            return analysis_result
            
        except Exception as e:
            self._logger.error(f"Multi-stage AI analysis failed for {pair}: {e}")
            if self._dual_logger:
                self._dual_logger.console.error(f"[AI Error] Analysis failed: {e}")
            raise
    
    async def _perform_quick_assessment(
        self,
        market_data: ComprehensiveMarketData,
        portfolio_status: Any
    ) -> QuickAssessmentResult:
        """Perform quick AI assessment of market conditions."""
        try:
            # Format data for quick assessment
            quick_prompt = self._build_quick_assessment_prompt(market_data, portfolio_status)
            
            # Set quick timeout (15-30 seconds)
            quick_timeout = 30
            
            # Make quick AI request
            start_time = datetime.now()
            decision_raw = await self._ai_service._make_request(quick_prompt, quick_timeout)
            assessment_time = (datetime.now() - start_time).total_seconds()
            
            # Parse quick assessment result
            quick_result = self._parse_quick_assessment(decision_raw)
            
            # Update performance metrics
            self._performance_metrics['quick_assessments'] += 1
            self._performance_metrics['avg_quick_time'] = (
                (self._performance_metrics['avg_quick_time'] * (self._performance_metrics['quick_assessments'] - 1) + assessment_time) 
                / self._performance_metrics['quick_assessments']
            )
            
            return quick_result
            
        except Exception as e:
            self._logger.error(f"Quick assessment failed: {e}")
            # Return conservative default
            return QuickAssessmentResult(
                decision=QuickDecision.HOLD,
                confidence=0.1,
                reasoning=f"Quick assessment failed: {str(e)}. Conservative HOLD recommended.",
                estimated_deep_analysis_time=60
            )
    
    async def _perform_deep_analysis(
        self,
        market_data: ComprehensiveMarketData,
        portfolio_status: Any,
        quick_result: QuickAssessmentResult,
        estimated_time: int
    ) -> DeepAnalysisResult:
        """Perform deep AI analysis with comprehensive strategy."""
        try:
            # Build comprehensive prompt
            deep_prompt = self._build_deep_analysis_prompt(market_data, portfolio_status, quick_result)
            
            # Use estimated time with buffer (+20%)
            deep_timeout = int(estimated_time * 1.2)
            
            # Make deep AI request
            start_time = datetime.now()
            
            if hasattr(self._ai_service, 'get_trading_decision'):
                # Use enhanced AI service
                decision_raw = await self._ai_service.get_trading_decision(
                    market_analysis={str(market_data.pair): None},  # Placeholder
                    portfolio_status=portfolio_status,
                    trading_history=[]
                )
                deep_result = self._convert_to_deep_analysis(decision_raw)
            else:
                # Use raw AI service
                decision_raw = await self._ai_service._make_request(deep_prompt, deep_timeout)
                deep_result = self._parse_deep_analysis(decision_raw)
            
            analysis_time = (datetime.now() - start_time).total_seconds()
            
            # Update performance metrics
            self._performance_metrics['deep_analyses'] += 1
            self._performance_metrics['avg_deep_time'] = (
                (self._performance_metrics['avg_deep_time'] * (self._performance_metrics['deep_analyses'] - 1) + analysis_time) 
                / self._performance_metrics['deep_analyses']
            )
            
            return deep_result
            
        except Exception as e:
            self._logger.error(f"Deep analysis failed: {e}")
            # Return conservative default
            return DeepAnalysisResult(
                action="HOLD",
                confidence=0.1,
                reasoning=f"Deep analysis failed: {str(e)}. Conservative HOLD recommended.",
                strategy={"type": "conservative"},
                risk_assessment="high",
                position_sizing={"recommended_size": 0.01},
                entry_exit_levels={},
                time_horizon="short"
            )
    
    def _build_quick_assessment_prompt(
        self,
        market_data: ComprehensiveMarketData,
        portfolio_status: Any
    ) -> str:
        """Build prompt for quick AI assessment."""
        formatted_data = self._enhanced_data_service.format_for_ai_analysis(market_data)
        
        prompt = f"""
QUICK MARKET ASSESSMENT - {market_data.pair}

You are a professional crypto trading AI performing a QUICK assessment. Analyze the market data and determine the appropriate next step.

MARKET DATA:
{json.dumps(formatted_data, indent=2)}

PORTFOLIO STATUS:
- Total Value: ${portfolio_status.total_value.amount:,.2f}
- Cash Available: ${portfolio_status.cash_balance.amount:,.2f}
- Positions: {len(portfolio_status.positions)}

TASK: Perform a QUICK assessment (15-30 seconds) focusing on VWAP analysis and decide:

VWAP ANALYSIS PRIORITY:
- Check current price vs VWAP (24h) position
- Price ABOVE VWAP = Bullish bias, consider BUY opportunities
- Price BELOW VWAP = Bearish bias, consider SELL opportunities  
- Price NEAR VWAP = Neutral, wait for clear direction
- VWAP acts as dynamic support/resistance level

RESPONSE FORMAT (JSON only):
{{
  "decision": "HOLD" | "QUICK_TRADE" | "DEEP_ANALYSIS",
  "confidence": 0.0-1.0,
  "reasoning": "Brief explanation of assessment",
  "estimated_deep_analysis_time": 30-120,
  "immediate_action": {{
    "action": "BUY" | "SELL" | "HOLD",
    "urgency": "low" | "medium" | "high",
    "quick_confidence": 0.0-1.0
  }}
}}

DECISION LOGIC:
- HOLD: Market is stable, no immediate opportunities, no deep analysis needed
- QUICK_TRADE: Clear immediate opportunity with high confidence (>0.8)
- DEEP_ANALYSIS: Complex market conditions requiring detailed analysis

Respond with JSON only.
"""
        return prompt
    
    def _build_deep_analysis_prompt(
        self,
        market_data: ComprehensiveMarketData,
        portfolio_status: Any,
        quick_result: QuickAssessmentResult
    ) -> str:
        """Build prompt for deep AI analysis."""
        formatted_data = self._enhanced_data_service.format_for_ai_analysis(market_data)
        
        prompt = f"""
DEEP MARKET ANALYSIS - {market_data.pair}

You are a professional crypto trading AI performing COMPREHENSIVE analysis. Based on the quick assessment, perform detailed technical and strategic analysis.

QUICK ASSESSMENT RESULT:
Decision: {quick_result.decision.value}
Confidence: {quick_result.confidence:.2f}
Reasoning: {quick_result.reasoning}

COMPREHENSIVE MARKET DATA:
{json.dumps(formatted_data, indent=2)}

PORTFOLIO STATUS:
- Total Value: ${portfolio_status.total_value.amount:,.2f}
- Cash Available: ${portfolio_status.cash_balance.amount:,.2f}
- Positions: {len(portfolio_status.positions)}

TASK: Perform DEEP analysis considering VWAP as PRIMARY indicator:
1. VWAP Analysis (PRIORITY): Comprehensive price vs VWAP analysis
2. Multi-timeframe technical analysis
3. Market structure and momentum
4. Risk/reward assessment
5. Position sizing optimization
6. Entry/exit strategy
7. Market context and correlations

VWAP TRADING RULES:
- Price significantly ABOVE VWAP (>2%) = Strong BUY signal
- Price moderately ABOVE VWAP (0.5-2%) = BUY bias
- Price NEAR VWAP (±0.5%) = HOLD, wait for direction
- Price moderately BELOW VWAP (-0.5% to -2%) = SELL bias  
- Price significantly BELOW VWAP (<-2%) = Strong SELL signal

RESPONSE FORMAT (JSON only):
{{
  "action": "BUY" | "SELL" | "HOLD",
  "confidence": 0.0-1.0,
  "reasoning": "Detailed multi-paragraph analysis with specific technical reasoning",
  "strategy": {{
    "type": "momentum" | "reversal" | "range" | "breakout",
    "timeframe": "scalp" | "intraday" | "swing" | "position",
    "technical_basis": "specific indicators and levels"
  }},
  "risk_assessment": "low" | "medium" | "high",
  "position_sizing": {{
    "recommended_size": 0.01-0.10,
    "max_risk_per_trade": 0.01-0.05,
    "portfolio_allocation": 0.05-0.25
  }},
  "entry_exit_levels": {{
    "entry_price": price_level,
    "stop_loss": price_level,
    "take_profit_1": price_level,
    "take_profit_2": price_level
  }},
  "time_horizon": "minutes" | "hours" | "days" | "weeks"
}}

Provide detailed, professional analysis with specific price levels and technical reasoning.
Respond with JSON only.
"""
        return prompt
    
    def _parse_quick_assessment(self, response: str) -> QuickAssessmentResult:
        """Parse quick assessment response."""
        try:
            data = json.loads(response.strip())
            
            return QuickAssessmentResult(
                decision=QuickDecision(data['decision']),
                confidence=float(data['confidence']),
                reasoning=data['reasoning'],
                estimated_deep_analysis_time=data.get('estimated_deep_analysis_time', 60),
                immediate_action=data.get('immediate_action')
            )
        except Exception as e:
            self._logger.error(f"Failed to parse quick assessment: {e}")
            return QuickAssessmentResult(
                decision=QuickDecision.HOLD,
                confidence=0.1,
                reasoning="Failed to parse AI response",
                estimated_deep_analysis_time=60
            )
    
    def _parse_deep_analysis(self, response: str) -> DeepAnalysisResult:
        """Parse deep analysis response."""
        try:
            data = json.loads(response.strip())
            
            return DeepAnalysisResult(
                action=data['action'],
                confidence=float(data['confidence']),
                reasoning=data['reasoning'],
                strategy=data.get('strategy', {}),
                risk_assessment=data.get('risk_assessment', 'medium'),
                position_sizing=data.get('position_sizing', {}),
                entry_exit_levels=data.get('entry_exit_levels', {}),
                time_horizon=data.get('time_horizon', 'hours')
            )
        except Exception as e:
            self._logger.error(f"Failed to parse deep analysis: {e}")
            return DeepAnalysisResult(
                action="HOLD",
                confidence=0.1,
                reasoning="Failed to parse AI response",
                strategy={},
                risk_assessment="high",
                position_sizing={},
                entry_exit_levels={},
                time_horizon="hours"
            )
    
    def _convert_to_deep_analysis(self, decision: Dict[str, Any]) -> DeepAnalysisResult:
        """Convert standard AI decision to deep analysis format."""
        # Handle case where decision could be None
        if decision is None:
            decision = {
                'action': 'HOLD',
                'confidence': 0.1,
                'reasoning': 'AI decision was None, returning conservative default',
                'risk_assessment': 'high'
            }
        
        return DeepAnalysisResult(
            action=decision.get('action', 'HOLD'),
            confidence=decision.get('confidence', 0.5),
            reasoning=decision.get('reasoning', 'AI analysis completed'),
            strategy={"type": "adaptive"},
            risk_assessment=decision.get('risk_assessment', 'medium'),
            position_sizing={
                "recommended_size": decision.get('quantity', 0.05),
                "max_risk_per_trade": 0.02
            },
            entry_exit_levels={},
            time_horizon="hours"
        )
    
    def _assess_data_quality(self, market_data: ComprehensiveMarketData) -> float:
        """Assess quality of market data."""
        score = 1.0
        
        # Check ticker data quality
        if not market_data.current_ticker:
            score -= 0.3
        
        # Check OHLCV data availability
        if not market_data.ohlcv_1h:
            score -= 0.2
        if not market_data.ohlcv_4h:
            score -= 0.1
        if not market_data.ohlcv_1d:
            score -= 0.1
        
        # Check order book data
        if not market_data.order_book_bids or not market_data.order_book_asks:
            score -= 0.2
        
        # Check recent trades
        if not market_data.recent_trades:
            score -= 0.1
        
        return max(0.0, score)
    
    def _log_stage(self, message: str) -> None:
        """Log analysis stage."""
        self._logger.info(message)
        if self._dual_logger:
            self._dual_logger.console.info(f"[AI Stage] {message}")
    
    def _log_final_result(self, result: AIAnalysisResult) -> None:
        """Log final analysis result."""
        if result.deep_analysis and hasattr(result.deep_analysis, 'confidence'):
            action = result.deep_analysis.action
            confidence = result.deep_analysis.confidence
            reasoning = result.deep_analysis.reasoning
        elif result.quick_assessment and result.quick_assessment.immediate_action and hasattr(result.quick_assessment, 'confidence'):
            action = result.quick_assessment.immediate_action['action']
            confidence = result.quick_assessment.immediate_action.get('quick_confidence', result.quick_assessment.confidence)
            reasoning = result.quick_assessment.reasoning
        else:
            action = "HOLD"
            confidence = result.quick_assessment.confidence if (result.quick_assessment and hasattr(result.quick_assessment, 'confidence')) else 0.5
            reasoning = result.quick_assessment.reasoning if (result.quick_assessment and hasattr(result.quick_assessment, 'reasoning')) else "Analysis completed"
        
        if self._dual_logger:
            self._dual_logger.log_ai_decision(
                action=action,
                confidence=confidence,
                pair=str(result.pair),
                reasoning=reasoning
            )
        
        self._logger.info(
            f"AI analysis complete for {result.pair}: {action} (confidence: {confidence:.1%}) "
            f"in {result.total_analysis_time:.1f}s"
        )
    
    def _update_performance_metrics(self, result: AIAnalysisResult) -> None:
        """Update performance tracking metrics."""
        # This would be expanded with actual performance tracking
        pass
    
    def get_performance_summary(self) -> Dict[str, Any]:
        """Get performance summary of AI analysis."""
        return {
            'total_analyses': len(self._analysis_history),
            'performance_metrics': self._performance_metrics.copy(),
            'recent_analysis_times': [
                result.total_analysis_time 
                for result in list(self._analysis_history.values())[-10:]
            ]
        }
