"""Unit tests for configuration management."""

import pytest
import os
import tempfile
import json
from pathlib import Path
from godzillabot.shared.config import (
    Settings,
    TradingConfig,
    RiskConfig,
    ExchangeConfig,
    AIConfig,
    LoggingConfig,
    ConfigLoader,
    ConfigValidationError,
)


class TestTradingConfig:
    """Test trading configuration."""

    def test_default_trading_config(self):
        """Test creating trading config with defaults."""
        config = TradingConfig()
        
        assert config.pairs == ["BTC/USD", "ETH/USD"]
        assert config.intervals == ["1h", "4h", "1d"]
        assert config.min_trade_size_usd == 10.0
        assert config.max_trade_size_usd == 10000.0
        assert config.confidence_threshold == 0.7
        assert config.mode == "dry_run"

    def test_trading_config_validation(self):
        """Test trading config validation."""
        # Invalid confidence threshold
        with pytest.raises(ConfigValidationError, match="between 0 and 1"):
            TradingConfig(confidence_threshold=1.5)
        
        # Invalid trading mode
        with pytest.raises(ConfigValidationError, match="Invalid trading mode"):
            TradingConfig(mode="invalid_mode")
        
        # Invalid min/max trade size
        with pytest.raises(ConfigValidationError, match="Min trade size cannot be greater"):
            TradingConfig(min_trade_size_usd=1000, max_trade_size_usd=100)


class TestRiskConfig:
    """Test risk configuration."""

    def test_default_risk_config(self):
        """Test creating risk config with defaults."""
        config = RiskConfig()
        
        assert config.max_position_size == 0.1  # 10% of portfolio
        assert config.stop_loss_percentage == 0.02  # 2%
        assert config.take_profit_percentage == 0.05  # 5%
        assert config.max_daily_loss == 0.1  # 10%
        assert config.max_open_positions == 5

    def test_risk_config_validation(self):
        """Test risk config validation."""
        # Invalid position size
        with pytest.raises(ConfigValidationError, match="between 0 and 1"):
            RiskConfig(max_position_size=1.5)
        
        # Invalid stop loss
        with pytest.raises(ConfigValidationError, match="between 0 and 1"):
            RiskConfig(stop_loss_percentage=-0.1)

    def test_portfolio_allocation_validation(self):
        """Test portfolio allocation sums to 100%."""
        # Valid allocation
        config = RiskConfig(
            portfolio_allocation={
                "BTC": 0.5,
                "ETH": 0.3,
                "CASH": 0.2
            }
        )
        assert sum(config.portfolio_allocation.values()) == 1.0
        
        # Invalid allocation
        with pytest.raises(ConfigValidationError, match="must sum to 1.0"):
            RiskConfig(
                portfolio_allocation={
                    "BTC": 0.6,
                    "ETH": 0.5  # Sums to 1.1
                }
            )


class TestExchangeConfig:
    """Test exchange configuration."""

    def test_default_exchange_config(self):
        """Test creating exchange config with defaults."""
        config = ExchangeConfig()
        
        assert config.name == "kraken"
        assert config.testnet == False
        assert config.rate_limit_per_minute == 60
        assert config.timeout == 30.0

    def test_exchange_config_with_api_keys(self):
        """Test exchange config with API keys."""
        config = ExchangeConfig(
            api_key="test_key",
            api_secret="test_secret"
        )
        
        assert config.api_key == "test_key"
        assert config.api_secret == "test_secret"


class TestAIConfig:
    """Test AI configuration (optional - disabled by default)."""

    def test_default_ai_config(self):
        """Test creating AI config with defaults."""
        config = AIConfig()
        
        assert config.provider == "xai"
        assert config.model == "grok-4-fast-reasoning"
        assert config.temperature == 0.0
        assert config.max_tokens == 8192
        assert config.timeout == 160.0
        assert config.enabled == False  # Disabled by default

    def test_ai_config_validation(self):
        """Test AI config validation."""
        # Invalid temperature
        with pytest.raises(ConfigValidationError, match="between 0 and 2"):
            AIConfig(temperature=3.0)
        
        # Invalid max tokens
        with pytest.raises(ConfigValidationError, match="must be positive"):
            AIConfig(max_tokens=-100)


class TestSettings:
    """Test main settings class."""

    def test_default_settings(self):
        """Test creating settings with defaults."""
        settings = Settings()
        
        assert isinstance(settings.trading, TradingConfig)
        assert isinstance(settings.risk, RiskConfig)
        assert isinstance(settings.exchange, ExchangeConfig)
        assert isinstance(settings.ai, AIConfig)  # Optional, but still present
        assert isinstance(settings.logging, LoggingConfig)

    def test_settings_from_dict(self):
        """Test creating settings from dictionary."""
        data = {
            "trading": {
                "pairs": ["BTC/USD"],
                "confidence_threshold": 0.8
            },
            "risk": {
                "max_position_size": 0.15
            }
        }
        
        settings = Settings.from_dict(data)
        
        assert settings.trading.pairs == ["BTC/USD"]
        assert settings.trading.confidence_threshold == 0.8
        assert settings.risk.max_position_size == 0.15

    def test_settings_to_dict(self):
        """Test converting settings to dictionary."""
        settings = Settings()
        data = settings.to_dict()
        
        assert "trading" in data
        assert "risk" in data
        assert "exchange" in data
        assert "ai" in data
        assert "logging" in data


class TestConfigLoader:
    """Test configuration loader."""

    def test_load_from_json_file(self):
        """Test loading configuration from JSON file."""
        # Create temporary config file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({
                "trading": {
                    "pairs": ["ADA/USD"],
                    "confidence_threshold": 0.85
                }
            }, f)
            temp_path = f.name
        
        try:
            # Load config
            loader = ConfigLoader()
            settings = loader.load_from_file(temp_path)
            
            assert settings.trading.pairs == ["ADA/USD"]
            assert settings.trading.confidence_threshold == 0.85
        finally:
            # Cleanup
            os.unlink(temp_path)

    def test_load_from_env_variables(self):
        """Test loading configuration from environment variables."""
        # Set environment variables
        os.environ["GODZILLABOT_TRADING_MODE"] = "live"
        os.environ["GODZILLABOT_TRADING_CONFIDENCE_THRESHOLD"] = "0.9"
        os.environ["GODZILLABOT_RISK_MAX_POSITION_SIZE"] = "0.2"
        
        try:
            loader = ConfigLoader()
            settings = loader.load_from_env()
            
            assert settings.trading.mode == "live"
            assert settings.trading.confidence_threshold == 0.9
            assert settings.risk.max_position_size == 0.2
        finally:
            # Cleanup
            del os.environ["GODZILLABOT_TRADING_MODE"]
            del os.environ["GODZILLABOT_TRADING_CONFIDENCE_THRESHOLD"]
            del os.environ["GODZILLABOT_RISK_MAX_POSITION_SIZE"]

    def test_load_with_override(self):
        """Test loading with file and env override."""
        # Create config file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({
                "trading": {
                    "confidence_threshold": 0.7,
                    "mode": "dry_run"
                }
            }, f)
            temp_path = f.name
        
        # Set environment override
        os.environ["GODZILLABOT_TRADING_MODE"] = "live"
        
        try:
            loader = ConfigLoader()
            settings = loader.load(config_file=temp_path)
            
            # File value
            assert settings.trading.confidence_threshold == 0.7
            # Env override
            assert settings.trading.mode == "live"
        finally:
            os.unlink(temp_path)
            del os.environ["GODZILLABOT_TRADING_MODE"]

    def test_validate_config(self):
        """Test configuration validation."""
        loader = ConfigLoader()
        
        # Valid config
        valid_settings = Settings()
        loader.validate(valid_settings)  # Should not raise
        
        # Test direct validation error during creation
        with pytest.raises(ConfigValidationError):
            TradingConfig(confidence_threshold=2.0)
        
        # Test loader validation
        settings = Settings()
        settings.trading.min_trade_size_usd = -10  # Invalid
        
        with pytest.raises(ConfigValidationError, match="Min trade size must be positive"):
            loader.validate(settings)

    def test_load_nonexistent_file(self):
        """Test loading from nonexistent file."""
        loader = ConfigLoader()
        
        with pytest.raises(FileNotFoundError):
            loader.load_from_file("nonexistent.json")

    def test_load_invalid_json(self):
        """Test loading invalid JSON file."""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write("invalid json{")
            temp_path = f.name
        
        try:
            loader = ConfigLoader()
            with pytest.raises(ConfigValidationError, match="Invalid JSON"):
                loader.load_from_file(temp_path)
        finally:
            os.unlink(temp_path)