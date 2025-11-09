"""Configuration management for GodzillaBot."""

import os
import json
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any
from pathlib import Path
from decimal import Decimal


class ConfigValidationError(ValueError):
    """Raised when configuration validation fails."""
    pass


@dataclass
class TradingConfig:
    """Trading-related configuration."""
    
    pairs: List[str] = field(default_factory=lambda: ["ADA/USD"])
    intervals: List[str] = field(default_factory=lambda: ["4h", "1d"])
    min_trade_size_usd: float = 10.0
    max_trade_size_usd: float = 10000.0
    confidence_threshold: float = 0.7
    mode: str = "dry_run"  # dry_run, backtest, live
    query_interval: int = 3600  # seconds between AI queries
    data_fetch_interval: int = 180  # seconds between market data fetches
    
    def __post_init__(self):
        """Validate configuration after initialization."""
        if not 0 <= self.confidence_threshold <= 1:
            raise ConfigValidationError("Confidence threshold must be between 0 and 1")
        
        if self.mode not in ["dry_run", "backtest", "live"]:
            raise ConfigValidationError(f"Invalid trading mode: {self.mode}")
        
        if self.min_trade_size_usd > self.max_trade_size_usd:
            raise ConfigValidationError("Min trade size cannot be greater than max trade size")


@dataclass
class RiskConfig:
    """Risk management configuration."""
    
    max_position_size: float = 0.1  # 10% of portfolio
    stop_loss_percentage: float = 0.02  # 2%
    take_profit_percentage: float = 0.05  # 5%
    max_daily_loss: float = 0.1  # 10%
    max_open_positions: int = 5
    portfolio_allocation: Dict[str, float] = field(default_factory=dict)
    
    def __post_init__(self):
        """Validate configuration after initialization."""
        if not 0 <= self.max_position_size <= 1:
            raise ConfigValidationError("Max position size must be between 0 and 1")
        
        if not 0 <= self.stop_loss_percentage <= 1:
            raise ConfigValidationError("Stop loss percentage must be between 0 and 1")
        
        if not 0 <= self.take_profit_percentage <= 1:
            raise ConfigValidationError("Take profit percentage must be between 0 and 1")
        
        if self.portfolio_allocation:
            total = sum(self.portfolio_allocation.values())
            if not 0.999 <= total <= 1.001:  # Allow small floating point errors
                raise ConfigValidationError(f"Portfolio allocation must sum to 1.0, got {total}")


@dataclass
class ExchangeConfig:
    """Exchange configuration."""
    
    name: str = "kraken"
    testnet: bool = False
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    rate_limit_per_minute: int = 60
    timeout: float = 30.0
    retry_attempts: int = 3
    retry_delay: float = 1.0


@dataclass
class AIConfig:
    """AI service configuration (OPTIONAL - not used with Turtle Trading Strategy)."""
    
    provider: str = "xai"
    model: str = "grok-4-fast-reasoning"
    api_key: Optional[str] = None
    temperature: float = 0.0
    max_tokens: int = 8192
    timeout: float = 160.0
    base_url: Optional[str] = None
    enabled: bool = False  # Disabled by default - using Turtle Trading
    
    def __post_init__(self):
        """Validate configuration after initialization."""
        if not 0 <= self.temperature <= 2:
            raise ConfigValidationError("Temperature must be between 0 and 2")
        
        if self.max_tokens <= 0:
            raise ConfigValidationError("Max tokens must be positive")


@dataclass
class LoggingConfig:
    """Logging configuration."""
    
    level: str = "INFO"
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    console_enabled: bool = True
    file_enabled: bool = True
    log_dir: str = "logs"
    max_file_size: int = 10_485_760  # 10MB
    backup_count: int = 5
    performance_logging: bool = True


@dataclass
class Settings:
    """Main settings container."""
    
    trading: TradingConfig = field(default_factory=TradingConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    exchange: ExchangeConfig = field(default_factory=ExchangeConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Settings':
        """Create settings from dictionary."""
        settings = cls()
        
        if "trading" in data:
            trading_data = data["trading"]
            settings.trading = TradingConfig(**trading_data)
        
        if "risk" in data:
            risk_data = data["risk"]
            settings.risk = RiskConfig(**risk_data)
        
        if "exchange" in data:
            exchange_data = data["exchange"]
            settings.exchange = ExchangeConfig(**exchange_data)
        
        if "ai" in data:
            ai_data = data["ai"]
            settings.ai = AIConfig(**ai_data)
        
        if "logging" in data:
            logging_data = data["logging"]
            settings.logging = LoggingConfig(**logging_data)
        
        return settings
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert settings to dictionary."""
        return {
            "trading": asdict(self.trading),
            "risk": asdict(self.risk),
            "exchange": asdict(self.exchange),
            "ai": asdict(self.ai),
            "logging": asdict(self.logging),
        }


class ConfigLoader:
    """Configuration loader with multiple sources."""
    
    ENV_PREFIX = "GODZILLABOT_"
    
    def load(self, config_file: Optional[str] = None) -> Settings:
        """Load configuration from file and environment variables.
        
        Environment variables override file settings.
        """
        # Start with defaults
        settings = Settings()
        
        # Load from file if provided
        if config_file:
            settings = self.load_from_file(config_file)
        
        # Override with environment variables
        env_settings = self.load_from_env()
        settings = self._merge_settings(settings, env_settings)
        
        # Validate final configuration
        self.validate(settings)
        
        return settings
    
    def load_from_file(self, file_path: str) -> Settings:
        """Load configuration from JSON file."""
        path = Path(file_path)
        
        if not path.exists():
            raise FileNotFoundError(f"Configuration file not found: {file_path}")
        
        try:
            with open(path, 'r') as f:
                data = json.load(f)
            return Settings.from_dict(data)
        except json.JSONDecodeError as e:
            raise ConfigValidationError(f"Invalid JSON in config file: {e}")
    
    def save_to_file(self, settings: Settings, file_path: str) -> None:
        """Save configuration to JSON file.
        
        Args:
            settings: Settings object to save
            file_path: Path to configuration file
        """
        path = Path(file_path)
        
        # Ensure directory exists
        path.parent.mkdir(parents=True, exist_ok=True)
        
        try:
            # Convert to dict and save as JSON with indentation
            data = settings.to_dict()
            with open(path, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            raise ConfigValidationError(f"Failed to save config file: {e}")
    
    def load_from_env(self) -> Settings:
        """Load configuration from environment variables."""
        data = {
            "trading": {},
            "risk": {},
            "exchange": {},
            "ai": {},
            "logging": {}
        }
        
        # Parse environment variables with GODZILLABOT_ prefix
        for key, value in os.environ.items():
            if key.startswith(self.ENV_PREFIX):
                # Remove prefix and split by underscore
                parts = key[len(self.ENV_PREFIX):].lower().split('_')
                
                if len(parts) < 2:
                    continue
                
                section = parts[0]
                field_name = '_'.join(parts[1:])
                
                if section in data:
                    # Convert value to appropriate type
                    data[section][field_name] = self._parse_env_value(value)
        
        # Support legacy environment variable names for compatibility
        legacy_mappings = {
            'KRAKEN_API_KEY': ('exchange', 'api_key'),
            'KRAKEN_SECRET_KEY': ('exchange', 'api_secret'),
            'XAI_API_KEY': ('ai', 'api_key'),
        }
        
        for env_key, (section, field_name) in legacy_mappings.items():
            if env_key in os.environ and not data[section].get(field_name):
                data[section][field_name] = self._parse_env_value(os.environ[env_key])
        
        # Remove empty sections
        data = {k: v for k, v in data.items() if v}
        
        return Settings.from_dict(data)
    
    def _parse_env_value(self, value: str) -> Any:
        """Parse environment variable value to appropriate type."""
        # Try to parse as JSON first (for lists, dicts, etc.)
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
        
        # Try to parse as number
        try:
            if '.' in value:
                return float(value)
            return int(value)
        except ValueError:
            pass
        
        # Boolean
        if value.lower() in ['true', 'false']:
            return value.lower() == 'true'
        
        # String
        return value
    
    def _merge_settings(self, base: Settings, override: Settings) -> Settings:
        """Merge two settings objects, with override taking precedence."""
        base_dict = base.to_dict()
        override_dict = override.to_dict()
        
        # Deep merge
        merged = self._deep_merge(base_dict, override_dict)
        
        return Settings.from_dict(merged)
    
    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Deep merge two dictionaries."""
        result = base.copy()
        
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            elif value is not None and value != {}:
                result[key] = value
        
        return result
    
    def validate(self, settings: Settings) -> None:
        """Validate settings for consistency and correctness."""
        # Trading validation
        if settings.trading.min_trade_size_usd <= 0:
            raise ConfigValidationError("Min trade size must be positive")
        
        # Risk validation
        if settings.risk.max_open_positions <= 0:
            raise ConfigValidationError("Max open positions must be positive")
        
        # Exchange validation
        if settings.exchange.rate_limit_per_minute <= 0:
            raise ConfigValidationError("Rate limit must be positive")
        
        # AI validation
        if settings.ai.timeout <= 0:
            raise ConfigValidationError("AI timeout must be positive")
        
        # Logging validation
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if settings.logging.level not in valid_levels:
            raise ConfigValidationError(f"Invalid log level: {settings.logging.level}")