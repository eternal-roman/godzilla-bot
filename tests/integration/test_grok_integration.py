"""Integration tests for Grok AI adapter."""

import pytest
import asyncio
import json
from unittest.mock import Mock, AsyncMock, patch
from datetime import datetime

from godzillabot.infrastructure.ai.grok_adapter import GrokAIAdapter
from godzillabot.application.use_cases.analyze_market import (
    MarketAnalysisResult,
    MarketCondition,
    TechnicalSignal
)
from godzillabot.core.value_objects import Price, Quantity, Money


class TestGrokAIAdapter:
    """Test Grok AI adapter."""
    
    @pytest.fixture
    def adapter(self):
        """Create adapter instance."""
        return GrokAIAdapter(
            api_key='test_api_key',
            model='grok-4-fast-reasoning',
            temperature=0.0,
            max_tokens=8192,
            timeout=30
        )
    
    @pytest.fixture
    def mock_market_analysis(self):
        """Create mock market analysis data."""
        return {
            'BTC/USD': MarketAnalysisResult(
                condition=MarketCondition.BULLISH,
                signal=TechnicalSignal.BUY,
                confidence=0.85,
                analysis="Strong uptrend with RSI at 65",
                technical_indicators={'rsi': 65, 'macd_signal': 'bullish'},
                suggested_entry=Price(50000),
                suggested_stop_loss=Price(48000),
                suggested_take_profit=Price(52000)
            ),
            'ETH/USD': MarketAnalysisResult(
                condition=MarketCondition.NEUTRAL,
                signal=TechnicalSignal.HOLD,
                confidence=0.45,
                analysis="Consolidating in range",
                technical_indicators={'rsi': 50, 'macd_signal': 'neutral'}
            )
        }
    
    @pytest.fixture
    def mock_portfolio_status(self):
        """Create real portfolio status object."""
        from godzillabot.application.queries.portfolio_status import PortfolioSummary, PositionInfo
        from godzillabot.core.value_objects import Percentage
        
        position_info = PositionInfo(
            asset='BTC',
            quantity=Quantity(0.5),
            entry_price=Price(45000),
            current_price=Price(50000),
            current_value=Money(25000, 'USD'),
            cost_basis=Money(22500, 'USD'),
            unrealized_pnl=Money(2500, 'USD'),
            unrealized_pnl_percentage=Percentage(11.1),
            is_profitable=True
        )
        
        return PortfolioSummary(
            total_value=Money(50000, 'USD'),
            cash_balance=Money(20000, 'USD'),
            invested_value=Money(30000, 'USD'),
            total_unrealized_pnl=Money(2500, 'USD'),
            total_unrealized_pnl_percentage=Percentage(8.3),
            positions=[position_info],
            holdings_breakdown={'BTC': 50.0, 'USD': 40.0}
        )
    
    def test_build_trading_prompt(self, adapter, mock_market_analysis, mock_portfolio_status):
        """Test prompt building."""
        prompt = adapter._build_trading_prompt(
            mock_market_analysis,
            mock_portfolio_status,
            None
        )
        
        # Check prompt contains required sections
        assert "MARKET ANALYSIS:" in prompt
        assert "BTC/USD:" in prompt
        assert "Market Condition: BULLISH" in prompt
        assert "Technical Signal: BUY" in prompt
        assert "Confidence: 85.0%" in prompt
        assert "RSI: 65" in prompt
        
        assert "PORTFOLIO STATUS:" in prompt
        assert "Total Value: $50,000.00" in prompt
        assert "Cash Available: $20,000.00" in prompt
        
        assert "Current Positions:" in prompt
        assert "BTC: 0.5 units" in prompt
        assert "P&L: +11.1%" in prompt
        
        assert "JSON format:" in prompt
    
    def test_parse_valid_decision(self, adapter):
        """Test parsing valid AI response."""
        response = '''
        Based on the analysis, here's my decision:
        {
            "action": "BUY",
            "pair": "BTC/USD",
            "confidence": 0.85,
            "quantity": 0.1,
            "reasoning": "Strong bullish signals with good momentum",
            "risk_assessment": "medium"
        }
        '''
        
        decision = adapter._parse_decision(response)
        
        assert decision['action'] == 'BUY'
        assert decision['pair'] == 'BTC/USD'
        assert decision['confidence'] == 0.85
        assert isinstance(decision['quantity'], Quantity)
        assert decision['quantity'].value == 0.1
        assert decision['risk_assessment'] == 'medium'
    
    def test_parse_decision_missing_fields(self, adapter):
        """Test parsing response with missing fields."""
        response = '''
        {
            "action": "SELL",
            "reasoning": "Bearish divergence"
        }
        '''
        
        decision = adapter._parse_decision(response)
        
        assert decision['action'] == 'SELL'
        assert decision['confidence'] == 0.0  # Default
        assert decision['reasoning'] == "Bearish divergence"
        assert 'quantity' not in decision
    
    def test_parse_decision_invalid_json(self, adapter):
        """Test parsing invalid JSON response."""
        response = "This is not JSON"
        
        decision = adapter._parse_decision(response)
        
        assert decision['action'] == 'HOLD'
        assert decision['confidence'] == 0.0
        assert 'Failed to parse' in decision['reasoning']
    
    def test_parse_decision_invalid_action(self, adapter):
        """Test parsing response with invalid action."""
        response = '''
        {
            "action": "INVALID",
            "confidence": 0.9,
            "reasoning": "Test"
        }
        '''
        
        decision = adapter._parse_decision(response)
        
        assert decision['action'] == 'HOLD'  # Corrected to valid action
        assert decision['confidence'] == 0.9
    
    def test_parse_decision_confidence_bounds(self, adapter):
        """Test confidence value bounds checking."""
        response = '''
        {
            "action": "BUY",
            "confidence": 1.5,
            "reasoning": "Test"
        }
        '''
        
        decision = adapter._parse_decision(response)
        
        assert decision['confidence'] == 1.0  # Clamped to max
        
        response = '''
        {
            "action": "SELL",
            "confidence": -0.5,
            "reasoning": "Test"
        }
        '''
        
        decision = adapter._parse_decision(response)
        
        assert decision['confidence'] == 0.0  # Clamped to min
    
    @pytest.mark.asyncio
    async def test_get_trading_decision_success(self, adapter, mock_market_analysis, mock_portfolio_status):
        """Test successful trading decision request."""
        mock_response = {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "action": "BUY",
                        "pair": "BTC/USD",
                        "confidence": 0.8,
                        "quantity": 0.05,
                        "reasoning": "Strong technical indicators",
                        "risk_assessment": "low"
                    })
                }
            }]
        }
        
        with patch('aiohttp.ClientSession') as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.json = AsyncMock(return_value=mock_response)
            
            mock_session.return_value.__aenter__.return_value.post.return_value.__aenter__.return_value = mock_resp
            
            decision = await adapter.get_trading_decision(
                mock_market_analysis,
                mock_portfolio_status
            )
            
            assert decision['action'] == 'BUY'
            assert decision['confidence'] == 0.8
            assert decision['pair'] == 'BTC/USD'
            assert isinstance(decision['quantity'], Quantity)
    
    @pytest.mark.asyncio
    async def test_get_trading_decision_api_error(self, adapter, mock_market_analysis, mock_portfolio_status):
        """Test handling API errors."""
        with patch('aiohttp.ClientSession') as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 500
            mock_resp.text = AsyncMock(return_value="Internal Server Error")
            
            mock_session.return_value.__aenter__.return_value.post.return_value.__aenter__.return_value = mock_resp
            
            decision = await adapter.get_trading_decision(
                mock_market_analysis,
                mock_portfolio_status
            )
            
            # Should return conservative decision on error
            assert decision['action'] == 'HOLD'
            assert decision['confidence'] == 0.0
            assert 'Error' in decision['reasoning']
    
    @pytest.mark.asyncio
    async def test_get_trading_decision_timeout(self, adapter, mock_market_analysis, mock_portfolio_status):
        """Test handling request timeout."""
        with patch('aiohttp.ClientSession') as mock_session:
            mock_session.return_value.__aenter__.return_value.post.side_effect = asyncio.TimeoutError()
            
            decision = await adapter.get_trading_decision(
                mock_market_analysis,
                mock_portfolio_status
            )
            
            assert decision['action'] == 'HOLD'
            assert decision['confidence'] == 0.0
            assert 'timeout' in decision['reasoning'].lower()
    
    def test_model_configuration(self, adapter):
        """Test model configuration."""
        assert adapter._model == 'grok-4-fast-reasoning'
        assert adapter._temperature == 0.0
        assert adapter._max_tokens == 8192
        assert adapter._timeout == 30
    
    def test_headers_configuration(self, adapter):
        """Test API headers configuration."""
        assert adapter._headers['Authorization'] == 'Bearer test_api_key'
        assert adapter._headers['Content-Type'] == 'application/json'