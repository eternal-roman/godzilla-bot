"""Unit tests for analyze market use case."""

import pytest
from datetime import datetime
from unittest.mock import Mock, AsyncMock
from godzillabot.application.use_cases.analyze_market import (
    AnalyzeMarketUseCase,
    MarketAnalysisRequest,
    MarketAnalysisResult,
    TechnicalSignal,
    MarketCondition,
)
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Percentage
from godzillabot.core.entities import MarketData


class TestAnalyzeMarketUseCase:
    """Test analyze market use case."""
    
    @pytest.fixture
    def market_data_repo(self):
        """Create mock market data repository."""
        return Mock()
    
    @pytest.fixture
    def ta_service(self):
        """Create mock technical analysis service."""
        return Mock()
    
    @pytest.fixture
    def use_case(self, market_data_repo, ta_service):
        """Create analyze market use case."""
        return AnalyzeMarketUseCase(market_data_repo, ta_service)
    
    @pytest.fixture
    def sample_market_data(self):
        """Create sample market data."""
        return MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49900),
            ask=Price(50100),
            last=Price(50000),
            volume=Quantity(1000),
            timestamp=datetime.now(),
            high_24h=Price(52000),
            low_24h=Price(48000)
        )
    
    async def test_analyze_bullish_market(self, use_case, market_data_repo, ta_service, sample_market_data):
        """Test analyzing a bullish market."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h", "4h", "1d"]
        )
        
        # Mock repository to return market data
        market_data_repo.get_latest = AsyncMock(return_value=sample_market_data)
        
        # Mock TA service to return bullish indicators
        ta_service.analyze = AsyncMock(return_value={
            "rsi": 65.0,
            "macd_signal": "bullish",
            "trend": "uptrend",
            "support": 48500.0,
            "resistance": 52000.0,
            "volume_trend": "increasing"
        })
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert isinstance(result, MarketAnalysisResult)
        assert result.pair == request.pair
        assert result.condition == MarketCondition.BULLISH
        assert result.signal == TechnicalSignal.BUY
        assert result.confidence > 0.7  # High confidence for bullish conditions
        assert "RSI showing strength" in result.analysis
        assert "MACD bullish" in result.analysis
        assert result.suggested_entry == Price(50100)  # Current ask
        assert result.suggested_stop_loss < result.suggested_entry
        assert result.suggested_take_profit > result.suggested_entry
    
    async def test_analyze_bearish_market(self, use_case, market_data_repo, ta_service, sample_market_data):
        """Test analyzing a bearish market."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h", "4h", "1d"]
        )
        
        # Mock repository
        market_data_repo.get_latest = AsyncMock(return_value=sample_market_data)
        
        # Mock TA service to return bearish indicators
        ta_service.analyze = AsyncMock(return_value={
            "rsi": 25.0,
            "macd_signal": "bearish",
            "trend": "downtrend",
            "support": 48000.0,
            "resistance": 51000.0,
            "volume_trend": "decreasing"
        })
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.condition == MarketCondition.BEARISH
        assert result.signal == TechnicalSignal.SELL
        assert result.confidence > 0.7
        assert "oversold" in result.analysis.lower()
        assert "MACD bearish" in result.analysis
    
    async def test_analyze_neutral_market(self, use_case, market_data_repo, ta_service, sample_market_data):
        """Test analyzing a neutral/sideways market."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h", "4h", "1d"]
        )
        
        # Mock repository
        market_data_repo.get_latest = AsyncMock(return_value=sample_market_data)
        
        # Mock TA service to return neutral indicators
        ta_service.analyze = AsyncMock(return_value={
            "rsi": 50.0,
            "macd_signal": "neutral",
            "trend": "sideways",
            "support": 49000.0,
            "resistance": 51000.0,
            "volume_trend": "stable"
        })
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.condition == MarketCondition.NEUTRAL
        assert result.signal == TechnicalSignal.HOLD
        assert result.confidence < 0.7  # Lower confidence in sideways markets
        assert "Market is ranging" in result.analysis
    
    async def test_analyze_with_high_volatility(self, use_case, market_data_repo, ta_service):
        """Test analyzing a highly volatile market."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h"]
        )
        
        # Create volatile market data
        volatile_data = MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49000),
            ask=Price(51000),  # Wide spread
            last=Price(50000),
            volume=Quantity(5000),  # High volume
            timestamp=datetime.now(),
            high_24h=Price(55000),  # Large range
            low_24h=Price(45000)
        )
        
        market_data_repo.get_latest = AsyncMock(return_value=volatile_data)
        
        # Mock TA service
        ta_service.analyze = AsyncMock(return_value={
            "rsi": 70.0,
            "macd_signal": "bullish",
            "trend": "volatile",
            "support": 45000.0,
            "resistance": 55000.0,
            "volume_trend": "spiking",
            "volatility": 0.15  # 15% volatility
        })
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert
        assert result.condition == MarketCondition.VOLATILE
        assert result.risk_level == "high"
        assert "High volatility detected" in result.analysis
        assert result.suggested_position_size < 1.0  # Reduced position size
    
    async def test_analyze_with_no_market_data(self, use_case, market_data_repo, ta_service):
        """Test handling when no market data is available."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h"]
        )
        
        # Mock repository to return None
        market_data_repo.get_latest = AsyncMock(return_value=None)
        
        # Execute and expect error
        with pytest.raises(ValueError, match="No market data available"):
            await use_case.execute(request)
    
    async def test_spread_analysis(self, use_case, market_data_repo, ta_service, sample_market_data):
        """Test bid-ask spread analysis."""
        # Setup
        request = MarketAnalysisRequest(
            pair=TradingPair("BTC", "USD"),
            timeframes=["1h"]
        )
        
        market_data_repo.get_latest = AsyncMock(return_value=sample_market_data)
        ta_service.analyze = AsyncMock(return_value={
            "rsi": 55.0,
            "macd_signal": "neutral",
            "trend": "sideways",
            "support": 49000.0,
            "resistance": 51000.0,
            "volume_trend": "stable"
        })
        
        # Execute
        result = await use_case.execute(request)
        
        # Assert spread analysis
        assert result.spread == Percentage(0.4)  # (50100 - 49900) / 50000 * 100
        assert result.liquidity_assessment == "good"  # 0.4% spread is reasonable