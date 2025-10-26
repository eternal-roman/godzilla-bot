"""Grok AI service with advanced learning capabilities and decision correlation."""

import json
import asyncio
from typing import Dict, Any, List, Optional
from datetime import datetime
from decimal import Decimal
import aiohttp

from godzillabot.core.value_objects import TradingPair, Quantity, Price
from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
from godzillabot.infrastructure.logging import StructuredLogger, LogContext, DualLoggingAdapter
from godzillabot.shared.constants import Colors
from godzillabot.shared.trading_constants import TradingConstants
from .decision_tracker import AIDecisionTracker
from ..grok_adapter import GrokClient


class GrokAIService(GrokClient):
    """Advanced AI service with learning capabilities, adaptive analysis, and decision tracking."""
    
    def __init__(
        self,
        api_key: str,
        trading_constants: TradingConstants,
        decision_tracker: AIDecisionTracker,
        model: str = "grok-4-fast-reasoning",
        temperature: float = 0.0,
        max_tokens: int = 8192,
        base_timeout: int = 160,
        dual_logger: Optional[DualLoggingAdapter] = None
    ):
        """Initialize Grok AI service with learning capabilities.
        
        Args:
            api_key: xAI API key
            trading_constants: Trading constants for configuration access
            decision_tracker: Decision tracker for learning
            model: Model to use (default: grok-4-fast-reasoning)
            temperature: Temperature for responses (0 = deterministic)
            max_tokens: Maximum tokens in response
            base_timeout: Base request timeout in seconds
            dual_logger: Optional dual logging adapter
        """
        # Initialize parent GrokClient
        super().__init__(api_key, model, temperature, max_tokens, base_timeout)
        
        # Add adaptive-specific attributes
        self._base_timeout = base_timeout
        self._constants = trading_constants
        self._decision_tracker = decision_tracker
        self._dual_logger = dual_logger
        
        # Timeout system for query complexity
        self._adaptive_timeout_enabled = True
        self._complexity_factors = {
            "portfolio_analysis": 1.3,
            "multi_timeframe": 1.2,
            "large_dataset": 1.15,
            "live_mode": 1.25,
            "high_volatility": 1.1,
            "multiple_positions": 1.1
        }
        
        self._logger.info(
            f"Adaptive Grok AI initialized: Model {model}, "
            f"Learning {'enabled' if decision_tracker else 'disabled'}, "
            f"Adaptive timeout {'enabled' if self._adaptive_timeout_enabled else 'disabled'}"
        )
    
    async def get_trading_decision(
        self,
        market_analysis: Dict[str, MarketAnalysisResult],
        portfolio_status: Any,
        trading_history: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Get adaptive trading decision with learning integration.
        
        Args:
            market_analysis: Market analysis for each trading pair
            portfolio_status: Current portfolio status
            trading_history: Recent trading history
            
        Returns:
            Trading decision with action, confidence, and reasoning
        """
        with LogContext(model=self._model):
            try:
                # Build context for learning
                market_context = self._extract_market_context(market_analysis)
                portfolio_context = self._extract_portfolio_context(portfolio_status)
                
                # Build the prompt with adaptive improvements
                prompt = self._build_adaptive_trading_prompt(
                    market_analysis,
                    portfolio_status,
                    trading_history,
                    market_context,
                    portfolio_context
                )
                
                # Calculate adaptive timeout
                timeout = self._calculate_adaptive_timeout(
                    market_context, portfolio_context, len(market_analysis)
                )
                
                # Log decision request with timeout info
                if self._dual_logger:
                    self._dual_logger.log_ai_decision(
                        "REQUESTING", 0.0, reasoning=f"Analyzing market conditions with adaptive AI (timeout: {timeout}s)"
                    )
                else:
                    self._logger.info(f"AI decision timeout: {timeout} seconds")
                
                # Make API request with retry logic
                decision = await self._make_request_with_retry(prompt, timeout)
                
                # Parse and validate response
                parsed_decision = self._parse_decision(decision)
                
                # Apply adaptive confidence adjustment
                adjusted_decision = self._apply_adaptive_adjustments(
                    parsed_decision, market_context, portfolio_context
                )
                
                # Log decision to tracker for learning
                decision_id = None
                if self._decision_tracker:
                    decision_id = self._decision_tracker.log_decision(
                        query=prompt,
                        decision=adjusted_decision,
                        market_context=market_context,
                        portfolio_context=portfolio_context,
                        model_used=self._model
                    )
                    adjusted_decision['decision_id'] = decision_id
                
                # Log result
                if self._dual_logger:
                    self._dual_logger.log_ai_decision(
                        adjusted_decision.get('action', 'HOLD'),
                        adjusted_decision.get('confidence', 0.0),
                        adjusted_decision.get('pair'),
                        adjusted_decision.get('reasoning')
                    )
                else:
                    self._logger.info(
                        f"{Colors.SUCCESS}[AI Decision]{Colors.RESET} "
                        f"Action: {adjusted_decision.get('action', 'HOLD')} | "
                        f"Confidence: {adjusted_decision.get('confidence', 0):.1%}"
                    )
                
                return adjusted_decision
                
            except Exception as e:
                error_msg = f"Failed to get AI decision: {e}"
                self._logger.error(f"{Colors.ERROR}[AI Error]{Colors.RESET} {error_msg}")
                
                # Return conservative decision on error
                return {
                    'action': 'HOLD',
                    'confidence': 0.0,
                    'reasoning': error_msg,
                    'error': True
                }
    
    def _build_adaptive_trading_prompt(
        self,
        market_analysis: Dict[str, MarketAnalysisResult],
        portfolio_status: Any,
        trading_history: Optional[List[Dict[str, Any]]],
        market_context: Dict[str, Any],
        portfolio_context: Dict[str, Any]
    ) -> str:
        """Build adaptive trading prompt with learning insights."""
        prompt_parts = [
            "You are an expert cryptocurrency trading bot with adaptive learning capabilities.",
            "Analyze the following comprehensive market data and portfolio information to make an optimal trading decision.",
            ""
        ]
        
        # Add learning insights if available
        if self._decision_tracker:
            learning_insights = self._get_learning_insights()
            if learning_insights:
                prompt_parts.extend([
                    "LEARNING INSIGHTS FROM RECENT PERFORMANCE:",
                    learning_insights,
                    ""
                ])
        
        # Market analysis section (detailed)
        prompt_parts.append("COMPREHENSIVE MARKET ANALYSIS:")
        
        for pair_str, analysis in market_analysis.items():
            prompt_parts.extend([
                f"\n{pair_str} - Detailed Analysis:",
                f"└─ Market Condition: {analysis.condition.value}",
                f"└─ Technical Signal: {analysis.signal.value}",
                f"└─ Confidence Level: {analysis.confidence:.1%}",
                f"└─ Analysis Summary: {analysis.analysis}"
            ])
            
            # Add only essential technical indicators (VWAP is priority)
            if analysis.technical_indicators:
                indicators = analysis.technical_indicators
                prompt_parts.extend([
                    f"└─ Technical Indicators:",
                    f"    └─ VWAP (24h): ${indicators.get('vwap_24h', 'N/A')} - PRIORITY INDICATOR",
                    f"    └─ Current Price vs VWAP: {indicators.get('price_vs_vwap', 'N/A')}",
                    f"    └─ VWAP Trend: {indicators.get('vwap_trend', 'N/A')}",
                    f"    └─ RSI: {indicators.get('rsi', 'N/A')}",
                    f"    └─ MACD Signal: {indicators.get('macd_signal', 'N/A')}",
                    f"    └─ Trend: {indicators.get('trend', 'N/A')}",
                    f"    └─ Support: ${indicators.get('support', 'N/A')}",
                    f"    └─ Resistance: ${indicators.get('resistance', 'N/A')}",
                    f"    └─ Volatility: {indicators.get('volatility', 'N/A'):.3f}"
                ])
        
        # Portfolio status section with accurate cost basis
        prompt_parts.extend([
            "",
            "CURRENT PORTFOLIO STATUS:",
            f"└─ Total Portfolio Value: ${portfolio_status.total_value.amount:,.2f}",
            f"└─ Available Cash: ${portfolio_status.cash_balance.amount:,.2f}",
            f"└─ Invested Amount: ${getattr(portfolio_status, 'invested_value', portfolio_status.cash_balance).amount:,.2f}",
            f"└─ Current P&L: ${portfolio_status.total_unrealized_pnl.amount:+,.2f} ({portfolio_status.total_unrealized_pnl_percentage.value:+.1f}%)",
            f"└─ Active Positions: {len(portfolio_status.positions)}"
        ])
        
        # Detailed position information
        if hasattr(portfolio_status, 'positions') and portfolio_status.positions:
            prompt_parts.append("\nDETAILED POSITION BREAKDOWN:")
            for pos in portfolio_status.positions:
                pnl_status = "PROFITABLE" if pos.is_profitable else "AT LOSS"
                prompt_parts.append(
                    f"└─ {pos.asset}: {pos.quantity.value:.6f} units | "
                    f"Entry: ${pos.entry_price.value:,.4f} | Current: ${pos.current_price.value:,.4f} | "
                    f"P&L: {pos.unrealized_pnl_percentage.value:+.1f}% (${pos.unrealized_pnl.amount:+,.2f}) - {pnl_status}"
                )
        
        # Add trading history context
        if trading_history:
            prompt_parts.extend([
                "",
                "RECENT TRADING HISTORY (Last 5 trades):"
            ])
            for trade in trading_history[-5:]:
                prompt_parts.append(
                    f"└─ {trade.get('timestamp', 'Unknown')}: {trade.get('action', 'N/A')} "
                    f"{trade.get('pair', 'N/A')} | Result: {trade.get('result', 'N/A')}"
                )
        
        # Add market condition summary
        prompt_parts.extend([
            "",
            "MARKET CONDITION SUMMARY:",
            f"└─ Overall Market Volatility: {market_context.get('avg_volatility', 0.0):.3f}",
            f"└─ Dominant Trend: {market_context.get('overall_trend', 'UNKNOWN')}",
            f"└─ Market Sentiment: {market_context.get('sentiment', 'NEUTRAL')}",
            f"└─ Risk Assessment: {market_context.get('risk_level', 'MEDIUM')}"
        ])
        
        # Trading constraints and rules
        prompt_parts.extend([
            "",
            "TRADING CONSTRAINTS & RULES:",
            f"└─ Minimum Confidence Required: {self._constants.min_confidence:.1%}",
            f"└─ Maximum Position Size: {self._constants.max_position_size:.1%} of portfolio",
            f"└─ Maximum Cash Deployment: {self._constants.max_total_allocation:.1%}",
            f"└─ Must Maintain Cash Reserve: {self._constants.min_cash_reserve:.1%}",
        ])
        
        # Asset-specific caps
        prompt_parts.append("└─ Asset-Specific Portfolio Caps:")
        for pair_str in market_analysis.keys():
            base_asset = pair_str.split('/')[0]
            cap = self._constants.get_portfolio_cap(base_asset)
            prompt_parts.append(f"    └─ {base_asset}: {cap:.1%} maximum allocation")
        
        # Decision request with specific format
        prompt_parts.extend([
            "",
            "REQUIRED DECISION FORMAT:",
            "Provide your trading decision in the following JSON format:",
            "{",
            '  "action": "BUY" or "SELL" or "HOLD",',
            '  "pair": "specific pair symbol (if action is BUY/SELL)",',
            '  "confidence": confidence level from 0.0 to 1.0,',
            '  "quantity": recommended quantity (if BUY/SELL),',
            '  "reasoning": "detailed explanation of decision logic",',
            '  "risk_assessment": "low", "medium", or "high",',
            '  "expected_profit_pct": estimated profit percentage,',
            '  "time_horizon": "short", "medium", or "long",',
            '  "stop_loss": recommended stop loss price (if applicable),',
            '  "take_profit": recommended take profit price (if applicable)',
            "}",
            "",
            "DECISION CRITERIA:",
            "└─ PRIORITY: Always analyze VWAP (Volume Weighted Average Price) as primary indicator",
            "└─ VWAP Analysis Rules:",
            "    └─ Price ABOVE VWAP = Bullish bias, consider BUY opportunities",
            "    └─ Price BELOW VWAP = Bearish bias, consider SELL opportunities", 
            "    └─ Price NEAR VWAP = Neutral, wait for clear direction",
            "    └─ VWAP acts as dynamic support/resistance level",
            "└─ Only recommend trades with high confidence (>{:.1%})".format(self._constants.min_confidence),
            "└─ Consider risk management with every recommendation",
            "└─ Factor in current portfolio allocation and diversification",
            "└─ Account for market volatility and trend strength",
            "└─ Ensure recommendations respect position size limits",
            "└─ Prioritize capital preservation over aggressive growth",
            "└─ Consider fee impact on profitability",
            "",
            "RESPONSE: Provide ONLY the JSON object, no additional text."
        ])
        
        return "\n".join(prompt_parts)
    
    def _calculate_adaptive_timeout(
        self,
        market_context: Dict[str, Any],
        portfolio_context: Dict[str, Any],
        pair_count: int
    ) -> int:
        """Calculate adaptive timeout based on query complexity."""
        if not self._adaptive_timeout_enabled:
            return self._base_timeout
        
        # Start with base timeout
        timeout = self._base_timeout
        
        # Apply complexity factors
        complexity_score = 1.0
        
        # Portfolio complexity
        position_count = portfolio_context.get('position_count', 0)
        if position_count > 3:
            complexity_score *= self._complexity_factors["multiple_positions"]
        
        # Market analysis complexity  
        if pair_count > 2:
            complexity_score *= self._complexity_factors["multi_timeframe"]
        
        # Market volatility
        avg_volatility = market_context.get('avg_volatility', 0.0)
        if avg_volatility > 0.05:
            complexity_score *= self._complexity_factors["high_volatility"]
        
        # Trading mode
        if self._constants.is_live_trading():
            complexity_score *= self._complexity_factors["live_mode"]
        
        # Portfolio size (larger portfolios need more analysis)
        portfolio_value = portfolio_context.get('total_value', 0)
        if portfolio_value > 50000:
            complexity_score *= self._complexity_factors["large_dataset"]
        
        # Apply complexity adjustment
        adaptive_timeout = int(timeout * complexity_score)
        
        # Ensure reasonable bounds (increased for enhanced prompts)
        return max(60, min(300, adaptive_timeout))  # 1 minute to 5 minutes
    
    async def _make_request_with_retry(
        self,
        prompt: str,
        timeout: int,
        max_retries: int = 3
    ) -> str:
        """Make API request with exponential backoff retry."""
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    # Exponential backoff
                    delay = 2 ** attempt
                    self._logger.info(f"Retrying AI request in {delay} seconds (attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(delay)
                
                # Make the request
                response = await self._make_request(prompt, timeout)
                
                # Log successful retry if needed
                if attempt > 0:
                    self._logger.info(f"AI request succeeded on attempt {attempt + 1}")
                
                return response
                
            except Exception as e:
                last_exception = e
                self._logger.warning(f"AI request attempt {attempt + 1} failed: {e}")
                
                # Don't retry on certain errors
                if "authentication" in str(e).lower() or "api_key" in str(e).lower():
                    break
        
        # All retries failed
        raise last_exception or Exception("All AI request retries failed")
    
    async def _make_request(self, prompt: str, timeout: int) -> str:
        """Make API request to Grok with adaptive timeout."""
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "system",
                    "content": self._get_adaptive_system_prompt()
                },
                {
                    "role": "user", 
                    "content": prompt
                }
            ],
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": False
        }
        
        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(
                    f"{self.BASE_URL}/chat/completions",
                    headers=self._headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=timeout)
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        raise Exception(f"API error {response.status}: {error_text}")
                    
                    data = await response.json()
                    return data['choices'][0]['message']['content']
                    
            except asyncio.TimeoutError:
                raise Exception(f"Request timeout after {timeout} seconds")
            except Exception as e:
                raise Exception(f"API request failed: {str(e)}")
    
    def _get_adaptive_system_prompt(self) -> str:
        """Get adaptive system prompt with learning context."""
        base_prompt = (
            "You are a professional cryptocurrency trading assistant with adaptive learning capabilities. "
            "You analyze market conditions, technical indicators, and portfolio status to make optimal trading decisions."
        )
        
        # Add learning context if available
        if self._decision_tracker:
            recent_performance = self._decision_tracker.get_recent_performance_summary(days=7)
            
            if not recent_performance.get('no_recent_decisions', False):
                success_rate = recent_performance.get('success_rate', 0.0)
                
                if success_rate > 0.8:
                    learning_context = " Your recent decisions have been highly successful - maintain current analytical approach."
                elif success_rate > 0.6:
                    learning_context = " Your recent decisions have been moderately successful - continue with balanced analysis."
                elif success_rate < 0.4:
                    learning_context = " Recent decisions have been challenging - prioritize risk management and conservative analysis."
                else:
                    learning_context = " Maintain analytical rigor and focus on high-confidence opportunities."
                
                base_prompt += learning_context
        
        return base_prompt
    
    def _apply_adaptive_adjustments(
        self,
        decision: Dict[str, Any],
        market_context: Dict[str, Any],
        portfolio_context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Apply adaptive adjustments based on learning."""
        adjusted_decision = decision.copy()
        
        # Get adaptive confidence threshold
        if self._decision_tracker:
            adaptive_threshold = self._decision_tracker.get_adaptive_confidence_threshold(
                base_threshold=self._constants.min_confidence
            )
            
            original_confidence = decision.get('confidence', 0.0)
            
            # Adjust confidence based on recent performance
            if original_confidence > 0:
                recent_performance = self._decision_tracker.get_recent_performance_summary(days=7)
                if not recent_performance.get('no_recent_decisions', False):
                    success_rate = recent_performance.get('success_rate', 0.5)
                    
                    # Confidence adjustment factor based on recent success
                    if success_rate > 0.8:
                        confidence_factor = 1.05  # Slight boost for good performance
                    elif success_rate < 0.4:
                        confidence_factor = 0.85  # Penalty for poor performance
                    else:
                        confidence_factor = 1.0
                    
                    adjusted_confidence = min(1.0, original_confidence * confidence_factor)
                    adjusted_decision['confidence'] = adjusted_confidence
                    adjusted_decision['adaptive_threshold'] = adaptive_threshold
                    adjusted_decision['confidence_adjustment'] = confidence_factor
        
        # Market volatility adjustment
        avg_volatility = market_context.get('avg_volatility', 0.0)
        if avg_volatility > 0.05:  # High volatility
            # Reduce position size recommendation by 20% in high volatility
            if 'quantity' in adjusted_decision and adjusted_decision['quantity']:
                adjusted_decision['quantity'] = float(adjusted_decision['quantity']) * 0.8
                adjusted_decision['volatility_adjustment'] = -0.2
        
        return adjusted_decision
    
    def _extract_market_context(self, market_analysis: Dict[str, MarketAnalysisResult]) -> Dict[str, Any]:
        """Extract market context for learning and adaptation."""
        if not market_analysis:
            return {}
        
        # Calculate overall market metrics
        confidences = [analysis.confidence for analysis in market_analysis.values()]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
        
        # Extract volatility from technical indicators
        volatilities = []
        trends = []
        
        for analysis in market_analysis.values():
            if analysis.technical_indicators:
                vol = analysis.technical_indicators.get('volatility', 0.0)
                if vol > 0:
                    volatilities.append(vol)
                
                trend = analysis.technical_indicators.get('trend', 'unknown')
                trends.append(trend)
        
        avg_volatility = sum(volatilities) / len(volatilities) if volatilities else 0.03
        
        # Determine overall trend
        if trends:
            trend_counts = {}
            for trend in trends:
                trend_counts[trend] = trend_counts.get(trend, 0) + 1
            overall_trend = max(trend_counts, key=trend_counts.get)
        else:
            overall_trend = 'unknown'
        
        # Determine risk level
        risk_level = 'medium'
        if avg_volatility > 0.06:
            risk_level = 'high'
        elif avg_volatility < 0.02:
            risk_level = 'low'
        
        return {
            'avg_confidence': avg_confidence,
            'avg_volatility': avg_volatility,
            'overall_trend': overall_trend,
            'risk_level': risk_level,
            'pair_count': len(market_analysis),
            'sentiment': 'bullish' if avg_confidence > 0.6 else 'bearish' if avg_confidence < 0.4 else 'neutral'
        }
    
    def _extract_portfolio_context(self, portfolio_status: Any) -> Dict[str, Any]:
        """Extract portfolio context for learning."""
        return {
            'total_value': float(portfolio_status.total_value.amount),
            'cash_balance': float(portfolio_status.cash_balance.amount),
            'unrealized_pnl': float(portfolio_status.total_unrealized_pnl.amount),
            'pnl_percentage': float(portfolio_status.total_unrealized_pnl_percentage.value),
            'position_count': len(getattr(portfolio_status, 'positions', [])),
            'cash_percentage': float(portfolio_status.cash_balance.amount) / float(portfolio_status.total_value.amount) * 100 if portfolio_status.total_value.amount > 0 else 100
        }
    
    def _get_learning_insights(self) -> str:
        """Get learning insights from recent performance."""
        if not self._decision_tracker:
            return ""
        
        # Get recent analysis
        pattern_analysis = self._decision_tracker.analyze_decision_patterns(
            lookback_days=14, min_decisions=5
        )
        
        if pattern_analysis.get('insufficient_data'):
            return "Learning system needs more decision data for pattern analysis."
        
        insights = []
        
        # Confidence insights
        confidence_cal = pattern_analysis.get('confidence_calibration', {})
        high_conf = confidence_cal.get('high', {})
        if high_conf.get('count', 0) > 0:
            success_rate = high_conf.get('success_rate', 0.0)
            insights.append(f"High confidence decisions: {success_rate:.1%} success rate")
        
        # Action insights
        action_rates = pattern_analysis.get('action_success_rates', {})
        for action, stats in action_rates.items():
            if stats.get('total', 0) >= 3:
                insights.append(f"{action} decisions: {stats.get('success_rate', 0):.1%} success rate")
        
        # Recommendations
        recommendations = pattern_analysis.get('recommendations', [])
        if recommendations:
            insights.extend(recommendations[:2])  # Top 2 recommendations
        
        return " | ".join(insights) if insights else ""
    
    def correlate_decision_with_trade(
        self,
        decision_id: str,
        trade_result: Dict[str, Any],
        profit_loss: Optional[Decimal] = None
    ) -> None:
        """Correlate a decision with its trade outcome."""
        if self._decision_tracker and decision_id:
            try:
                self._decision_tracker.correlate_trade(
                    decision_id=decision_id,
                    trade_result=trade_result,
                    profit_loss=profit_loss
                )
            except Exception as e:
                self._logger.error(f"Failed to correlate decision {decision_id}: {e}")
    
    def get_learning_summary(self) -> Dict[str, Any]:
        """Get comprehensive learning system summary."""
        if not self._decision_tracker:
            return {'learning_disabled': True}
        
        # Recent performance
        recent_perf = self._decision_tracker.get_recent_performance_summary(days=7)
        
        # Pattern analysis
        patterns = self._decision_tracker.analyze_decision_patterns(
            lookback_days=30, min_decisions=5
        )
        
        return {
            'learning_enabled': True,
            'recent_performance': recent_perf,
            'pattern_analysis': patterns,
            'adaptive_features': {
                'timeout_calculation': self._adaptive_timeout_enabled,
                'confidence_adjustment': True,
                'prompt_enhancement': True
            }
        }
