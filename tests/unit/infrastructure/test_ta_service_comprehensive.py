"""Comprehensive tests for Technical Analysis Service with research-based thresholds."""

import pytest
import numpy as np
import pandas as pd
from unittest.mock import Mock, AsyncMock
from decimal import Decimal

from godzillabot.infrastructure.analysis.ta_service import TechnicalAnalysisService
from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.application.use_cases.analyze_market import AnalyzeMarketUseCase


class TestTechnicalAnalysisServiceComprehensive:
    """Comprehensive tests for TA service with research-based thresholds."""

    @pytest.fixture
    def ta_service(self):
        """Create TA service instance."""
        return TechnicalAnalysisService()

    @pytest.fixture
    def mock_market_data(self):
        """Create mock market data for testing."""
        mock_data = Mock()
        mock_data.last = Price(Decimal("50000.00"))
        mock_data.bid = Price(Decimal("49995.00"))
        mock_data.ask = Price(Decimal("50005.00"))
        mock_data.vwap_24h = Price(Decimal("50100.00"))
        mock_data.high_24h = Price(Decimal("51000.00"))
        mock_data.low_24h = Price(Decimal("49000.00"))
        return mock_data

    @pytest.fixture
    def mock_market_data_repo(self):
        """Create mock market data repository."""
        repo = AsyncMock()
        return repo

    @pytest.fixture
    def btc_pair(self):
        """Create BTC/USD trading pair."""
        return TradingPair("BTC", "USD")

    def test_adaptive_thresholds_bitcoin_low_volatility(self, ta_service):
        """Test adaptive thresholds for Bitcoin-like low volatility."""
        volatility = 0.01  # 1% volatility (Bitcoin-like)
        thresholds = ta_service._calculate_adaptive_thresholds(volatility)
        
        # Research-based expectations for < 1.5% volatility
        assert thresholds['moderate_bullish'] == 0.8
        assert thresholds['moderate_bearish'] == -0.8
        assert thresholds['strong_bullish'] == 1.5
        assert thresholds['strong_bearish'] == -1.5
        assert thresholds['trend_threshold'] == 1.0
        assert thresholds['atr_multiplier'] == 1.0

    def test_adaptive_thresholds_ethereum_medium_volatility(self, ta_service):
        """Test adaptive thresholds for Ethereum-like medium volatility."""
        volatility = 0.025  # 2.5% volatility (Ethereum-like)
        thresholds = ta_service._calculate_adaptive_thresholds(volatility)
        
        # Research-based expectations for 1.5-3% volatility
        assert thresholds['moderate_bullish'] == 1.2
        assert thresholds['moderate_bearish'] == -1.2
        assert thresholds['strong_bullish'] == 2.0
        assert thresholds['strong_bearish'] == -2.0
        assert thresholds['trend_threshold'] == 1.5
        assert thresholds['atr_multiplier'] == 1.2

    def test_adaptive_thresholds_altcoin_high_volatility(self, ta_service):
        """Test adaptive thresholds for altcoin high volatility."""
        volatility = 0.045  # 4.5% volatility (Altcoin-like)
        thresholds = ta_service._calculate_adaptive_thresholds(volatility)
        
        # Research-based expectations for 3-6% volatility
        assert thresholds['moderate_bullish'] == 1.8
        assert thresholds['moderate_bearish'] == -1.8
        assert thresholds['strong_bullish'] == 3.0
        assert thresholds['strong_bearish'] == -3.0
        assert thresholds['trend_threshold'] == 2.2
        assert thresholds['atr_multiplier'] == 1.5

    def test_adaptive_thresholds_meme_coin_extreme_volatility(self, ta_service):
        """Test adaptive thresholds for meme coin extreme volatility."""
        volatility = 0.08  # 8% volatility (Meme coin-like)
        thresholds = ta_service._calculate_adaptive_thresholds(volatility)
        
        # Research-based expectations for > 6% volatility
        assert thresholds['moderate_bullish'] == 2.5
        assert thresholds['moderate_bearish'] == -2.5
        assert thresholds['strong_bullish'] == 4.5
        assert thresholds['strong_bearish'] == -4.5
        assert thresholds['trend_threshold'] == 3.0
        assert thresholds['atr_multiplier'] == 2.0

    @pytest.mark.asyncio
    async def test_analyze_current_market_bitcoin_scenario(self, ta_service, mock_market_data, btc_pair):
        """Test market analysis for Bitcoin scenario with research-based calculations."""
        # Mock market data: Price below VWAP (bearish scenario)
        mock_market_data.last = Price(Decimal("49500.00"))  # Below VWAP
        mock_market_data.vwap_24h = Price(Decimal("50000.00"))
        mock_market_data.high_24h = Price(Decimal("51000.00"))
        mock_market_data.low_24h = Price(Decimal("49000.00"))
        
        result = await ta_service._analyze_current_market(mock_market_data, btc_pair, ["1h"])
        
        # Verify VWAP analysis
        price_vs_vwap_pct = result['price_vs_vwap_pct']
        expected_pct = ((49500 - 50000) / 50000) * 100  # -1.0%
        assert abs(price_vs_vwap_pct - expected_pct) < 0.01
        
        # Verify derived RSI (should be bearish)
        assert result['rsi'] < 50  # Bearish RSI
        # MACD signal depends on volatility thresholds - check if bearish or neutral
        assert result['macd_signal'] in ['bearish', 'neutral']
        assert result['trend'] in ['downtrend', 'sideways', 'consolidation']
        
        # Verify volatility calculation
        expected_volatility = (51000 - 49000) / 49500  # ~4.04%
        assert abs(result['volatility'] - expected_volatility) < 0.001
        
        # Verify support/resistance levels
        assert result['support'] < result['resistance']
        assert result['support'] > 0
        assert result['resistance'] > 0

    @pytest.mark.asyncio
    async def test_analyze_current_market_ethereum_bullish_scenario(self, ta_service, mock_market_data, btc_pair):
        """Test market analysis for Ethereum bullish scenario."""
        # Mock market data: Price above VWAP (bullish scenario)
        mock_market_data.last = Price(Decimal("50500.00"))  # Above VWAP
        mock_market_data.vwap_24h = Price(Decimal("50000.00"))
        mock_market_data.high_24h = Price(Decimal("51000.00"))
        mock_market_data.low_24h = Price(Decimal("49000.00"))
        
        result = await ta_service._analyze_current_market(mock_market_data, btc_pair, ["1h"])
        
        # Verify VWAP analysis
        price_vs_vwap_pct = result['price_vs_vwap_pct']
        expected_pct = ((50500 - 50000) / 50000) * 100  # +1.0%
        assert abs(price_vs_vwap_pct - expected_pct) < 0.01
        
        # Verify derived RSI (should be bullish)
        assert result['rsi'] > 50  # Bullish RSI
        # MACD signal depends on volatility thresholds - check if bullish or neutral
        assert result['macd_signal'] in ['bullish', 'neutral']
        assert result['trend'] in ['uptrend', 'sideways', 'consolidation']

    @pytest.mark.asyncio
    async def test_analyze_current_market_missing_vwap_fails(self, ta_service, mock_market_data, btc_pair):
        """Test that missing VWAP data causes failure (fail-fast approach)."""
        mock_market_data.vwap_24h = None
        
        with pytest.raises(ValueError, match="VWAP data missing"):
            await ta_service._analyze_current_market(mock_market_data, btc_pair, ["1h"])

    @pytest.mark.asyncio
    async def test_analyze_pair_no_market_data_fails(self, ta_service, mock_market_data_repo, btc_pair):
        """Test that missing market data causes failure."""
        ta_service._market_data_repo = mock_market_data_repo
        mock_market_data_repo.get_latest.return_value = None
        
        with pytest.raises(ValueError, match="No market data available"):
            await ta_service.analyze_pair(btc_pair, ["1h"])

    def test_validate_analysis_results_valid_data(self, ta_service):
        """Test validation of valid analysis results."""
        valid_results = {
            'rsi': 65.0,  # Not default 50
            'macd_signal': 'bullish',  # Not default neutral
            'trend': 'uptrend',  # Not default sideways
            'support': 100.0,
            'resistance': 110.0,
            'volatility': 0.03,  # Not default 0.05
            'vwap_24h': 105.0,
            'price_vs_vwap': 'ABOVE'
        }
        
        assert ta_service._validate_analysis_results(valid_results) is True

    def test_validate_analysis_results_default_values_fail(self, ta_service):
        """Test that default values fail validation."""
        default_results = {
            'rsi': 50.0,  # Default neutral value
            'macd_signal': 'neutral',  # Default neutral signal
            'trend': 'sideways',  # Default neutral trend
            'support': 100.0,
            'resistance': 110.0,
            'volatility': 0.05,  # Default volatility
            'vwap_24h': 105.0,
            'price_vs_vwap': 'ABOVE'
        }
        
        assert ta_service._validate_analysis_results(default_results) is False

    def test_validate_analysis_results_missing_fields_fail(self, ta_service):
        """Test that missing required fields fail validation."""
        incomplete_results = {
            'rsi': 65.0,
            'macd_signal': 'bullish',
            # Missing trend, support, resistance, volatility, vwap fields
        }
        
        assert ta_service._validate_analysis_results(incomplete_results) is False

    def test_calculate_price_vs_vwap_above(self, ta_service):
        """Test price vs VWAP calculation - price above VWAP."""
        current_price = 105.0
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._calculate_price_vs_vwap(current_price, vwap_24h)
        assert result == "ABOVE"

    def test_calculate_price_vs_vwap_below(self, ta_service):
        """Test price vs VWAP calculation - price below VWAP."""
        current_price = 95.0
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._calculate_price_vs_vwap(current_price, vwap_24h)
        assert result == "BELOW"

    def test_calculate_price_vs_vwap_near(self, ta_service):
        """Test price vs VWAP calculation - price near VWAP."""
        current_price = 100.5  # 0.5% above VWAP
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._calculate_price_vs_vwap(current_price, vwap_24h)
        assert result == "NEAR"

    def test_determine_vwap_trend_bullish(self, ta_service):
        """Test VWAP trend determination - bullish."""
        current_price = 101.0  # 1% above VWAP
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._determine_vwap_trend(current_price, vwap_24h)
        assert result == "BULLISH"

    def test_determine_vwap_trend_bearish(self, ta_service):
        """Test VWAP trend determination - bearish."""
        current_price = 99.0  # 1% below VWAP
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._determine_vwap_trend(current_price, vwap_24h)
        assert result == "BEARISH"

    def test_get_vwap_signal_buy(self, ta_service):
        """Test VWAP signal generation - BUY signal."""
        current_price = 102.0  # 2% above VWAP
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._get_vwap_signal(current_price, vwap_24h)
        assert result == "BUY"

    def test_get_vwap_signal_sell(self, ta_service):
        """Test VWAP signal generation - SELL signal."""
        current_price = 98.0  # 2% below VWAP
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._get_vwap_signal(current_price, vwap_24h)
        assert result == "SELL"

    def test_get_vwap_signal_hold(self, ta_service):
        """Test VWAP signal generation - HOLD signal."""
        current_price = 100.2  # 0.2% above VWAP (near)
        vwap_24h = Price(Decimal("100.0"))
        
        result = ta_service._get_vwap_signal(current_price, vwap_24h)
        assert result == "HOLD"

    def test_rsi_calculation_with_ohlcv_data(self, ta_service):
        """Test RSI calculation with OHLCV data."""
        # Create sample OHLCV data
        dates = pd.date_range('2024-01-01', periods=50, freq='1h')
        prices = np.random.randn(50).cumsum() + 100  # Random walk starting at 100
        
        ohlcv_data = pd.DataFrame({
            'timestamp': dates,
            'open': prices,
            'high': prices + np.random.rand(50) * 2,
            'low': prices - np.random.rand(50) * 2,
            'close': prices,
            'volume': np.random.rand(50) * 1000
        })
        
        result = ta_service._calculate_rsi(ohlcv_data['close'].values)
        
        # RSI should be between 0 and 100
        assert 0 <= result <= 100
        # Should not be NaN
        assert not np.isnan(result)

    def test_macd_calculation_with_ohlcv_data(self, ta_service):
        """Test MACD calculation with OHLCV data."""
        # Create sample OHLCV data
        dates = pd.date_range('2024-01-01', periods=50, freq='1h')
        prices = np.random.randn(50).cumsum() + 100
        
        ohlcv_data = pd.DataFrame({
            'timestamp': dates,
            'open': prices,
            'high': prices + np.random.rand(50) * 2,
            'low': prices - np.random.rand(50) * 2,
            'close': prices,
            'volume': np.random.rand(50) * 1000
        })
        
        result = ta_service._calculate_macd(ohlcv_data['close'].values)
        
        # Should have required fields
        assert 'macd' in result
        assert 'macd_signal' in result
        assert 'macd_histogram' in result
        
        # Signal should be valid
        assert result['macd_signal'] in ['bullish', 'bearish', 'neutral']
        
        # Values should not be NaN
        assert not np.isnan(result['macd'])
        assert not np.isnan(result['macd_histogram'])

    def test_bollinger_bands_calculation(self, ta_service):
        """Test Bollinger Bands calculation."""
        # Create sample price data
        prices = np.random.randn(50).cumsum() + 100
        
        result = ta_service._calculate_bollinger_bands(prices)
        
        # Should have required fields
        assert 'bb_upper' in result
        assert 'bb_middle' in result
        assert 'bb_lower' in result
        assert 'bb_width' in result
        
        # Upper should be higher than middle, middle higher than lower
        assert result['bb_upper'] > result['bb_middle']
        assert result['bb_middle'] > result['bb_lower']
        
        # Width should be positive
        assert result['bb_width'] > 0

    def test_adx_calculation(self, ta_service):
        """Test ADX calculation."""
        # Create sample OHLC data
        high = np.random.rand(50) * 10 + 100
        low = np.random.rand(50) * 10 + 90
        close = np.random.rand(50) * 10 + 95
        
        result = ta_service._calculate_adx(high, low, close)
        
        # ADX should be between 0 and 100
        assert 0 <= result <= 100
        assert not np.isnan(result)

    def test_stochastic_calculation(self, ta_service):
        """Test Stochastic Oscillator calculation."""
        # Create sample OHLC data
        high = np.random.rand(50) * 10 + 100
        low = np.random.rand(50) * 10 + 90
        close = np.random.rand(50) * 10 + 95
        
        result = ta_service._calculate_stochastic(high, low, close)
        
        # Should have required fields
        assert 'stoch_k' in result
        assert 'stoch_d' in result
        
        # Values should be between 0 and 100
        assert 0 <= result['stoch_k'] <= 100
        assert 0 <= result['stoch_d'] <= 100

    def test_ema_calculation(self, ta_service):
        """Test EMA calculation."""
        # Create sample price data
        prices = np.random.randn(50).cumsum() + 100
        
        result = ta_service._calculate_ema(prices, 20)
        
        # EMA should be a valid number
        assert not np.isnan(result)
        assert result > 0

    def test_sma_calculation(self, ta_service):
        """Test SMA calculation."""
        # Create sample price data
        prices = np.random.randn(50).cumsum() + 100
        
        result = ta_service._calculate_sma(prices, 20)
        
        # SMA should be a valid number
        assert not np.isnan(result)
        assert result > 0

    def test_atr_calculation(self, ta_service):
        """Test ATR calculation."""
        # Create sample OHLC data
        high = np.random.rand(50) * 10 + 100
        low = np.random.rand(50) * 10 + 90
        close = np.random.rand(50) * 10 + 95
        
        result = ta_service._calculate_atr(high, low, close)
        
        # ATR should be positive
        assert result > 0
        assert not np.isnan(result)

    def test_obv_calculation(self, ta_service):
        """Test OBV calculation."""
        # Create sample price and volume data
        prices = np.random.randn(50).cumsum() + 100
        volume = np.random.rand(50) * 1000
        
        result = ta_service._calculate_obv(prices, volume)
        
        # OBV should be a valid number
        assert not np.isnan(result)

    def test_mfi_calculation(self, ta_service):
        """Test MFI calculation."""
        # Create sample OHLCV data
        high = np.random.rand(50) * 10 + 100
        low = np.random.rand(50) * 10 + 90
        close = np.random.rand(50) * 10 + 95
        volume = np.random.rand(50) * 1000
        
        result = ta_service._calculate_mfi(high, low, close, volume)
        
        # MFI should be between 0 and 100
        assert 0 <= result <= 100
        assert not np.isnan(result)

    def test_support_resistance_calculation(self, ta_service):
        """Test support and resistance calculation."""
        # Create sample OHLC data
        high = np.random.rand(50) * 10 + 100
        low = np.random.rand(50) * 10 + 90
        close = np.random.rand(50) * 10 + 95
        
        support, resistance = ta_service._calculate_support_resistance(high, low, close)
        
        # Support should be lower than resistance
        assert support < resistance
        assert support > 0
        assert resistance > 0

    def test_trend_analysis(self, ta_service):
        """Test trend analysis."""
        # Create sample price data
        prices = np.random.randn(50).cumsum() + 100
        
        # Mock indicators
        indicators = {
            'sma_20': 100.0,
            'sma_50': 99.0,
            'macd_signal': 'bullish',
            'adx': 30.0
        }
        
        result = ta_service._analyze_trend(prices, indicators)
        
        # Should return a valid trend
        assert result in ['uptrend', 'downtrend', 'sideways', 'strong_uptrend', 'strong_downtrend']

    def test_signal_generation(self, ta_service):
        """Test signal generation."""
        # Create sample indicators
        indicators = {
            'rsi': 65.0,
            'macd_signal': 'bullish',
            'trend': 'uptrend',
            'bb_upper': 110.0,
            'bb_lower': 90.0
        }
        
        result = ta_service._generate_signals(indicators)
        
        # Should have required signals
        assert 'rsi_signal' in result
        assert 'macd_signal' in result
        assert 'overall' in result
        
        # Signals should be valid
        assert result['rsi_signal'] in ['overbought', 'oversold', 'neutral']
        assert result['macd_signal'] in ['bullish', 'bearish', 'neutral']
        assert result['overall'] in ['buy', 'sell', 'hold']


class TestAnalyzeMarketUseCaseComprehensive:
    """Comprehensive tests for Analyze Market Use Case with research-based thresholds."""

    @pytest.fixture
    def mock_market_data_repo(self):
        """Create mock market data repository."""
        return AsyncMock()

    @pytest.fixture
    def mock_ta_service(self):
        """Create mock TA service."""
        return AsyncMock()

    @pytest.fixture
    def analyze_market_use_case(self, mock_market_data_repo, mock_ta_service):
        """Create analyze market use case."""
        return AnalyzeMarketUseCase(mock_market_data_repo, mock_ta_service)

    def test_adaptive_thresholds_bitcoin_low_volatility(self, analyze_market_use_case):
        """Test adaptive thresholds for Bitcoin-like low volatility."""
        volatility = 0.01  # 1% volatility
        thresholds = analyze_market_use_case._get_adaptive_thresholds(volatility)
        
        # Research-based expectations for < 1.5% volatility
        assert thresholds['moderate_bullish'] == 0.8
        assert thresholds['moderate_bearish'] == -0.8
        assert thresholds['strong_bullish'] == 1.5
        assert thresholds['strong_bearish'] == -1.5
        assert thresholds['atr_multiplier'] == 1.0

    def test_adaptive_thresholds_ethereum_medium_volatility(self, analyze_market_use_case):
        """Test adaptive thresholds for Ethereum-like medium volatility."""
        volatility = 0.025  # 2.5% volatility
        thresholds = analyze_market_use_case._get_adaptive_thresholds(volatility)
        
        # Research-based expectations for 1.5-3% volatility
        assert thresholds['moderate_bullish'] == 1.2
        assert thresholds['moderate_bearish'] == -1.2
        assert thresholds['strong_bullish'] == 2.0
        assert thresholds['strong_bearish'] == -2.0
        assert thresholds['atr_multiplier'] == 1.2

    def test_adaptive_thresholds_altcoin_high_volatility(self, analyze_market_use_case):
        """Test adaptive thresholds for altcoin high volatility."""
        volatility = 0.045  # 4.5% volatility
        thresholds = analyze_market_use_case._get_adaptive_thresholds(volatility)
        
        # Research-based expectations for 3-6% volatility
        assert thresholds['moderate_bullish'] == 1.8
        assert thresholds['moderate_bearish'] == -1.8
        assert thresholds['strong_bullish'] == 3.0
        assert thresholds['strong_bearish'] == -3.0
        assert thresholds['atr_multiplier'] == 1.5

    def test_adaptive_thresholds_meme_coin_extreme_volatility(self, analyze_market_use_case):
        """Test adaptive thresholds for meme coin extreme volatility."""
        volatility = 0.08  # 8% volatility
        thresholds = analyze_market_use_case._get_adaptive_thresholds(volatility)
        
        # Research-based expectations for > 6% volatility
        assert thresholds['moderate_bullish'] == 2.5
        assert thresholds['moderate_bearish'] == -2.5
        assert thresholds['strong_bullish'] == 4.5
        assert thresholds['strong_bearish'] == -4.5
        assert thresholds['atr_multiplier'] == 2.0

    def test_signal_generation_vwap_bullish(self, analyze_market_use_case):
        """Test signal generation with VWAP bullish scenario."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal
        
        # Mock TA result with bullish VWAP
        ta_result = {
            'price_vs_vwap_pct': 1.5,  # 1.5% above VWAP
            'volatility': 0.02,
            'rsi': 65.0,
            'macd_signal': 'bullish',
            'trend': 'uptrend'
        }
        
        condition = MarketCondition.BULLISH
        signal = analyze_market_use_case._generate_signal(condition, ta_result)
        
        # Should generate BUY signal for bullish VWAP
        assert signal == TechnicalSignal.BUY

    def test_signal_generation_vwap_bearish(self, analyze_market_use_case):
        """Test signal generation with VWAP bearish scenario."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal
        
        # Mock TA result with bearish VWAP
        ta_result = {
            'price_vs_vwap_pct': -1.5,  # 1.5% below VWAP
            'volatility': 0.02,
            'rsi': 35.0,
            'macd_signal': 'bearish',
            'trend': 'downtrend'
        }
        
        condition = MarketCondition.BEARISH
        signal = analyze_market_use_case._generate_signal(condition, ta_result)
        
        # Should generate SELL signal for bearish VWAP
        assert signal == TechnicalSignal.SELL

    def test_signal_generation_crypto_rsi_thresholds(self, analyze_market_use_case):
        """Test signal generation with crypto-optimized RSI thresholds."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal
        
        # Test bullish scenario with crypto RSI (80/20 thresholds)
        ta_result = {
            'price_vs_vwap_pct': 0.3,  # Small deviation
            'volatility': 0.02,
            'rsi': 75.0,  # High but not overbought for crypto
            'macd_signal': 'bullish',
            'trend': 'uptrend'
        }
        
        condition = MarketCondition.BULLISH
        signal = analyze_market_use_case._generate_signal(condition, ta_result)
        
        # Should generate BUY signal (RSI < 80 for crypto)
        assert signal == TechnicalSignal.BUY

    def test_signal_generation_crypto_rsi_overbought(self, analyze_market_use_case):
        """Test signal generation with crypto RSI overbought."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal
        
        # Test overbought scenario with crypto RSI
        ta_result = {
            'price_vs_vwap_pct': 0.3,
            'volatility': 0.02,
            'rsi': 85.0,  # Overbought for crypto (80/20 thresholds)
            'macd_signal': 'bullish',
            'trend': 'uptrend'
        }
        
        condition = MarketCondition.BULLISH
        signal = analyze_market_use_case._generate_signal(condition, ta_result)
        
        # Should generate HOLD signal (RSI > 80 for crypto)
        assert signal == TechnicalSignal.HOLD

    def test_confidence_calculation_vwap_driven(self, analyze_market_use_case):
        """Test confidence calculation driven by VWAP analysis."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition
        
        # Mock TA result with strong VWAP deviation
        ta_result = {
            'price_vs_vwap_pct': 2.5,  # Strong deviation
            'volatility': 0.02,
            'rsi': 65.0,
            'macd_signal': 'bullish',
            'trend': 'uptrend',
            'volume_trend': 'increasing'
        }
        
        condition = MarketCondition.BULLISH
        confidence = analyze_market_use_case._calculate_confidence(ta_result, condition)
        
        # Should have high confidence due to strong VWAP deviation
        assert confidence > 0.6  # High confidence
        assert confidence <= 0.95  # Capped at 95%

    def test_confidence_calculation_low_volatility_boost(self, analyze_market_use_case):
        """Test confidence calculation with low volatility boost."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition
        
        # Mock TA result with low volatility
        ta_result = {
            'price_vs_vwap_pct': 1.0,
            'volatility': 0.01,  # Very low volatility
            'rsi': 60.0,
            'macd_signal': 'bullish',
            'trend': 'uptrend',
            'volume_trend': 'stable'
        }
        
        condition = MarketCondition.BULLISH
        confidence = analyze_market_use_case._calculate_confidence(ta_result, condition)
        
        # Should have boosted confidence due to low volatility
        assert confidence > 0.4  # Decent confidence
        assert confidence <= 0.95  # Capped at 95%

    def test_confidence_calculation_high_volatility_penalty(self, analyze_market_use_case):
        """Test confidence calculation with high volatility penalty."""
        from godzillabot.application.use_cases.analyze_market import MarketCondition
        
        # Mock TA result with high volatility
        ta_result = {
            'price_vs_vwap_pct': 1.0,
            'volatility': 0.12,  # High volatility
            'rsi': 60.0,
            'macd_signal': 'bullish',
            'trend': 'uptrend',
            'volume_trend': 'stable'
        }
        
        condition = MarketCondition.BULLISH
        confidence = analyze_market_use_case._calculate_confidence(ta_result, condition)
        
        # Should have reduced confidence due to high volatility
        # Base: 30% + VWAP: 20% + RSI: 18% + Volatility penalty: -10% = 58%
        assert confidence < 0.8  # Lower confidence due to volatility penalty
        assert confidence >= 0.1  # Minimum confidence threshold


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
