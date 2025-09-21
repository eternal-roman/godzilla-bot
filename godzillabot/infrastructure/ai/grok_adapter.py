"""Grok AI adapter implementation."""

import json
import asyncio
from typing import Dict, Any, List, Optional
from datetime import datetime
from decimal import Decimal
import aiohttp

from godzillabot.core.value_objects import TradingPair, Quantity, Price
from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
from godzillabot.infrastructure.logging import StructuredLogger, LogContext
from godzillabot.shared.constants import Colors


class GrokAIAdapter:
    """Adapter for xAI Grok4 API."""
    
    DEFAULT_MODEL = "grok-4-0709"
    BASE_URL = "https://api.x.ai/v1"
    
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.0,
        max_tokens: int = 8192,
        timeout: int = 160
    ):
        """Initialize Grok AI adapter.
        
        Args:
            api_key: xAI API key
            model: Model to use (default: grok-4-0709)
            temperature: Temperature for responses (0 = deterministic)
            max_tokens: Maximum tokens in response
            timeout: Request timeout in seconds
        """
        self._api_key = api_key
        self._model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._logger = StructuredLogger(__name__)
        
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
    
    async def get_trading_decision(
        self,
        market_analysis: Dict[str, MarketAnalysisResult],
        portfolio_status: Any,
        trading_history: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Get trading decision from Grok AI.
        
        Args:
            market_analysis: Market analysis for each trading pair
            portfolio_status: Current portfolio status
            trading_history: Recent trading history
            
        Returns:
            Trading decision with action, confidence, and reasoning
        """
        with LogContext(model=self._model):
            try:
                # Build the prompt
                prompt = self._build_trading_prompt(
                    market_analysis,
                    portfolio_status,
                    trading_history
                )
                
                # Make API request
                decision = await self._make_request(prompt)
                
                # Parse and validate response
                parsed_decision = self._parse_decision(decision)
                
                # Enhanced logging if dual logger is available
                if hasattr(self, '_dual_logger') and self._dual_logger:
                    self._dual_logger.log_ai_decision(
                        action=parsed_decision.get('action', 'HOLD'),
                        confidence=parsed_decision.get('confidence', 0),
                        pair=parsed_decision.get('pair'),
                        reasoning=parsed_decision.get('reasoning')
                    )
                else:
                    # Fallback to standard logging
                    self._logger.info(
                        f"{Colors.SUCCESS}[AI Decision]{Colors.RESET} "
                        f"Action: {parsed_decision.get('action', 'HOLD')} | "
                        f"Confidence: {parsed_decision.get('confidence', 0):.1%}"
                    )
                
                return parsed_decision
                
            except Exception as e:
                self._logger.error(
                    f"{Colors.ERROR}[AI Error]{Colors.RESET} Failed to get decision: {e}"
                )
                # Return conservative decision on error
                return {
                    'action': 'HOLD',
                    'confidence': 0.0,
                    'reasoning': f'Error getting AI decision: {str(e)}'
                }
    
    def _build_trading_prompt(
        self,
        market_analysis: Dict[str, MarketAnalysisResult],
        portfolio_status: Any,
        trading_history: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        """Build the trading decision prompt.
        
        Args:
            market_analysis: Market analysis results
            portfolio_status: Portfolio information
            trading_history: Recent trades
            
        Returns:
            Formatted prompt for Grok
        """
        prompt_parts = [
            "You are an expert cryptocurrency trading bot. Analyze the following market data and portfolio information to make a trading decision.",
            "",
            "MARKET ANALYSIS:",
        ]
        
        # Add market analysis for each pair
        for pair_str, analysis in market_analysis.items():
            prompt_parts.extend([
                f"\n{pair_str}:",
                f"- Market Condition: {analysis.condition.value}",
                f"- Technical Signal: {analysis.signal.value}",
                f"- Confidence: {analysis.confidence:.1%}",
                f"- Analysis: {analysis.analysis}"
            ])
            
            if analysis.technical_indicators:
                indicators = analysis.technical_indicators
                prompt_parts.append(f"- RSI: {indicators.get('rsi', 'N/A')}")
                prompt_parts.append(f"- MACD Signal: {indicators.get('macd_signal', 'N/A')}")
        
        # Add portfolio information
        prompt_parts.extend([
            "",
            "PORTFOLIO STATUS:",
            f"- Total Value: ${portfolio_status.total_value.amount:,.2f}",
            f"- Cash Available: ${portfolio_status.cash_balance.amount:,.2f}",
            f"- Number of Positions: {len(portfolio_status.positions)}"
        ])
        
        # Add position details
        if portfolio_status.positions:
            prompt_parts.append("\nCurrent Positions:")
            for pos in portfolio_status.positions:
                pnl_sign = "+" if pos.unrealized_pnl.amount >= 0 else ""
                prompt_parts.append(
                    f"- {pos.asset}: {pos.quantity.value} units | "
                    f"Entry: ${pos.entry_price.value:,.2f} | "
                    f"Current: ${pos.current_price.value:,.2f} | "
                    f"P&L: {pnl_sign}{pos.unrealized_pnl_percentage.value:.1f}%"
                )
        
        # Add trading history if available
        if trading_history:
            prompt_parts.extend([
                "",
                "RECENT TRADING HISTORY:",
            ])
            for trade in trading_history[-5:]:  # Last 5 trades
                prompt_parts.append(
                    f"- {trade['timestamp']}: {trade['action']} {trade['pair']} | "
                    f"Result: {trade['result']}"
                )
        
        # Add decision request with reasoning requirements
        prompt_parts.extend([
            "",
            "Based on this analysis, provide a trading decision in the following JSON format:",
            "{",
            '  "action": "BUY" or "SELL" or "HOLD",',
            '  "pair": "BTC/USD" (if action is BUY/SELL)',
            '  "confidence": 0.0 to 1.0,',
            '  "quantity": amount to trade (if BUY/SELL),',
            '  "reasoning": "Professional multi-line explanation with specific analysis points",',
            '  "risk_assessment": "low", "medium", or "high"',
            "}",
            "",
            "REASONING REQUIREMENTS (Critical for Authenticity):",
            "- Start with primary market condition assessment",
            "- Reference specific technical indicators and their signals",
            "- Explain how current portfolio position influences the decision",
            "- Mention risk factors and mitigation strategies",
            "- Use professional trading terminology",
            "- Provide concrete data points that support the decision",
            "- Format as clear, structured analysis (use line breaks for readability)",
            "",
            "DECISION CRITERIA:",
            "- Risk management (don't over-allocate to single positions)",
            "- Market momentum and trend strength alignment",
            "- Current portfolio composition and diversification",
            "- Technical indicators convergence/divergence",
            "- Only suggest trades with high confidence (>0.7)",
            "",
            "Respond only with the JSON object, no additional text."
        ])
        
        return "\n".join(prompt_parts)
    
    async def _make_request(self, prompt: str) -> str:
        """Make API request to Grok.
        
        Args:
            prompt: The prompt to send
            
        Returns:
            Response text from Grok
        """
        payload = {
            "model": self._model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional cryptocurrency trading assistant. Provide trading decisions based on technical analysis and risk management principles."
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
                    timeout=aiohttp.ClientTimeout(total=self._timeout)
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        raise Exception(f"API error {response.status}: {error_text}")
                    
                    data = await response.json()
                    return data['choices'][0]['message']['content']
                    
            except asyncio.TimeoutError:
                raise Exception(f"Request timeout after {self._timeout} seconds")
            except Exception as e:
                raise Exception(f"API request failed: {str(e)}")
    
    def _parse_decision(self, response: str) -> Dict[str, Any]:
        """Parse and validate AI decision response.
        
        Args:
            response: Raw response from Grok
            
        Returns:
            Parsed decision dictionary
        """
        try:
            # Extract JSON from response
            # Handle cases where Grok includes extra text
            json_start = response.find('{')
            json_end = response.rfind('}') + 1
            
            if json_start == -1 or json_end == 0:
                raise ValueError("No JSON found in response")
            
            json_str = response[json_start:json_end]
            decision = json.loads(json_str)
            
            # Validate required fields
            required_fields = ['action', 'confidence', 'reasoning']
            for field in required_fields:
                if field not in decision:
                    raise ValueError(f"Missing required field: {field}")
            
            # Validate action
            valid_actions = ['BUY', 'SELL', 'HOLD']
            if decision['action'] not in valid_actions:
                decision['action'] = 'HOLD'
            
            # Validate confidence
            try:
                confidence = float(decision['confidence'])
                decision['confidence'] = max(0.0, min(1.0, confidence))
            except (ValueError, TypeError):
                decision['confidence'] = 0.0
            
            # Parse quantity if present
            if 'quantity' in decision:
                try:
                    decision['quantity'] = Quantity(float(decision['quantity']))
                except:
                    decision['quantity'] = None
            
            # Ensure risk assessment
            if 'risk_assessment' not in decision:
                decision['risk_assessment'] = 'medium'
            
            return decision
            
        except json.JSONDecodeError as e:
            self._logger.warning(f"Failed to parse JSON response: {e}")
            return {
                'action': 'HOLD',
                'confidence': 0.0,
                'reasoning': 'Failed to parse AI response'
            }
        except Exception as e:
            self._logger.error(f"Error parsing decision: {e}")
            return {
                'action': 'HOLD',
                'confidence': 0.0,
                'reasoning': f'Error: {str(e)}'
            }
    
    async def analyze_market_sentiment(
        self,
        news_data: Optional[List[Dict[str, Any]]] = None,
        social_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Analyze market sentiment from news and social data.
        
        Args:
            news_data: Recent news articles
            social_data: Social media sentiment data
            
        Returns:
            Sentiment analysis results
        """
        # This could be expanded to analyze news and social media
        # For now, return a placeholder
        return {
            'overall_sentiment': 'neutral',
            'sentiment_score': 0.5,
            'key_factors': []
        }