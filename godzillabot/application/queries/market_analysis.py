"""Market analysis query and handler."""

from dataclasses import dataclass
from typing import List, Dict, Any, Optional

from godzillabot.application.queries.base import Query, QueryHandler
from godzillabot.application.use_cases.analyze_market import (
    AnalyzeMarketUseCase,
    MarketAnalysisRequest,
    MarketAnalysisResult,
    MarketCondition,
    TechnicalSignal
)
from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass(kw_only=True)
class GetMarketAnalysisQuery(Query):
    """Query to get market analysis for trading pairs."""
    pairs: List[TradingPair]
    timeframes: List[str] = None
    
    def __post_init__(self):
        """Set default timeframes if not provided."""
        super().__post_init__()
        if self.timeframes is None:
            self.timeframes = ["1h", "4h", "1d"]


@dataclass
class MarketAnalysisSummary:
    """Summary of market analysis for multiple pairs."""
    analyses: Dict[str, MarketAnalysisResult]  # pair -> analysis
    recommendations: List[Dict[str, Any]]
    overall_market_sentiment: str
    
    def format_for_display(self) -> str:
        """Format market analysis for console display."""
        lines = []
        lines.append("MARKET ANALYSIS:")
        lines.append(f"Overall Sentiment: {self.overall_market_sentiment}")
        lines.append("")
        
        for pair_str, analysis in self.analyses.items():
            lines.append(f"═══ {pair_str} ═══")
            lines.append(f"Condition: {analysis.condition.value}")
            lines.append(f"Signal: {analysis.signal.value}")
            lines.append(f"Confidence: {analysis.confidence:.1%}")
            
            if analysis.suggested_entry:
                lines.append(f"Entry: ${analysis.suggested_entry.value:,.2f}")
                if analysis.suggested_stop_loss:
                    lines.append(f"Stop Loss: ${analysis.suggested_stop_loss.value:,.2f}")
                if analysis.suggested_take_profit:
                    lines.append(f"Take Profit: ${analysis.suggested_take_profit.value:,.2f}")
            
            lines.append(f"Analysis: {analysis.analysis}")
            lines.append("")
        
        if self.recommendations:
            lines.append("RECOMMENDATIONS:")
            for rec in self.recommendations:
                action = rec.get('action', 'HOLD')
                pair = rec.get('pair', 'Unknown')
                confidence = rec.get('confidence', 0)
                reason = rec.get('reason', '')
                
                symbol = "🟢" if action == "BUY" else "🔴" if action == "SELL" else "⚪"
                lines.append(f"{symbol} {action} {pair} (Confidence: {confidence:.1%})")
                if reason:
                    lines.append(f"   Reason: {reason}")
        
        return "\n".join(lines)


class GetMarketAnalysisQueryHandler(QueryHandler[GetMarketAnalysisQuery, MarketAnalysisSummary]):
    """Handler for market analysis query."""
    
    def __init__(
        self,
        analyze_market_use_case: AnalyzeMarketUseCase,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize handler."""
        self._analyze_market_use_case = analyze_market_use_case
        self._logger = logger or StructuredLogger(__name__)
    
    async def handle(self, query: GetMarketAnalysisQuery) -> MarketAnalysisSummary:
        """Handle market analysis query."""
        analyses = {}
        recommendations = []
        
        # Analyze each pair
        for pair in query.pairs:
            try:
                request = MarketAnalysisRequest(
                    pair=pair,
                    timeframes=query.timeframes
                )
                
                analysis = await self._analyze_market_use_case.execute(request)
                analyses[str(pair)] = analysis
                
                # Generate recommendation if signal is strong
                if analysis.confidence >= 0.7:
                    if analysis.signal == TechnicalSignal.BUY:
                        recommendations.append({
                            'action': 'BUY',
                            'pair': str(pair),
                            'confidence': analysis.confidence,
                            'reason': self._summarize_reason(analysis)
                        })
                    elif analysis.signal == TechnicalSignal.SELL:
                        recommendations.append({
                            'action': 'SELL',
                            'pair': str(pair),
                            'confidence': analysis.confidence,
                            'reason': self._summarize_reason(analysis)
                        })
                
            except Exception as e:
                self._logger.error(f"Failed to analyze {pair}: {e}")
        
        # Determine overall sentiment
        overall_sentiment = self._calculate_overall_sentiment(analyses)
        
        # Sort recommendations by confidence
        recommendations.sort(key=lambda x: x['confidence'], reverse=True)
        
        return MarketAnalysisSummary(
            analyses=analyses,
            recommendations=recommendations[:3],  # Top 3 recommendations
            overall_market_sentiment=overall_sentiment
        )
    
    def _summarize_reason(self, analysis: MarketAnalysisResult) -> str:
        """Generate a summary reason for the recommendation."""
        reasons = []
        
        if analysis.condition == MarketCondition.BULLISH:
            reasons.append("Bullish market conditions")
        elif analysis.condition == MarketCondition.BEARISH:
            reasons.append("Bearish market conditions")
        
        # Check technical indicators
        if analysis.technical_indicators:
            rsi = analysis.technical_indicators.get('rsi', 50)
            if rsi > 70:
                reasons.append("RSI overbought")
            elif rsi < 30:
                reasons.append("RSI oversold")
            
            macd = analysis.technical_indicators.get('macd_signal', '')
            if macd == 'bullish':
                reasons.append("MACD bullish crossover")
            elif macd == 'bearish':
                reasons.append("MACD bearish crossover")
        
        return ", ".join(reasons) if reasons else "Technical indicators aligned"
    
    def _calculate_overall_sentiment(self, analyses: Dict[str, MarketAnalysisResult]) -> str:
        """Calculate overall market sentiment from individual analyses."""
        if not analyses:
            return "NEUTRAL"
        
        bullish_count = sum(1 for a in analyses.values() if a.condition == MarketCondition.BULLISH)
        bearish_count = sum(1 for a in analyses.values() if a.condition == MarketCondition.BEARISH)
        total = len(analyses)
        
        bullish_ratio = bullish_count / total
        bearish_ratio = bearish_count / total
        
        if bullish_ratio > 0.6:
            return "BULLISH"
        elif bearish_ratio > 0.6:
            return "BEARISH"
        elif any(a.condition == MarketCondition.VOLATILE for a in analyses.values()):
            return "VOLATILE"
        else:
            return "MIXED"