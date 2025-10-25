"""Centralized trading constants for professional trading interface."""

from typing import Dict, List, Optional, Any
from decimal import Decimal
from dataclasses import dataclass

from godzillabot.shared.config import Settings
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class ConfidenceThresholds:
    """Confidence threshold configuration."""
    minimum: float = 0.7
    high: float = 0.85
    very_high: float = 0.95
    emergency_exit: float = 0.3


@dataclass
class PositionLimits:
    """Position size and allocation limits."""
    max_position_size: float = 0.15  # 15% of portfolio
    min_position_size: float = 0.01  # 1% of portfolio
    max_total_allocation: float = 0.80  # 80% max invested
    min_cash_reserve: float = 0.20  # 20% cash reserve


@dataclass
class RiskParameters:
    """Risk management parameters."""
    stop_loss_percentage: float = -0.10  # -10% stop loss
    take_profit_percentage: float = 0.20  # +20% take profit
    trailing_stop_percentage: float = 0.05  # 5% trailing stop
    max_drawdown: float = -0.15  # -15% max drawdown
    daily_loss_limit: float = -0.05  # -5% daily loss limit


@dataclass
class TradingTimers:
    """Trading cycle timing parameters."""
    market_data_interval: int = 180  # 3 minutes
    ai_decision_interval: int = 2700  # 45 minutes
    position_monitoring_interval: int = 60  # 1 minute
    balance_sync_interval: int = 900  # 15 minutes
    health_check_interval: int = 300  # 5 minutes


class TradingConstants:
    """Centralized access to all trading configuration constants.
    
    This class provides a clean interface to all trading parameters,
    implementing centralized configuration for professional trading.
    """
    
    def __init__(self, settings: Settings, logger: Optional[StructuredLogger] = None):
        """Initialize trading constants from settings.
        
        Args:
            settings: Application settings
            logger: Optional logger
        """
        self._settings = settings
        self._logger = logger or StructuredLogger(__name__)
        
        # Initialize configuration objects
        self._confidence_thresholds = ConfidenceThresholds(
            minimum=settings.trading.confidence_threshold,
            high=getattr(settings.trading, 'high_confidence_threshold', 0.85),
            very_high=getattr(settings.trading, 'very_high_confidence_threshold', 0.95),
            emergency_exit=getattr(settings.trading, 'emergency_exit_threshold', 0.3)
        )
        
        self._position_limits = PositionLimits(
            max_position_size=getattr(settings.risk, 'max_position_size', 0.15),
            min_position_size=getattr(settings.risk, 'min_position_size', 0.01),
            max_total_allocation=getattr(settings.risk, 'max_allocation', 0.80),
            min_cash_reserve=getattr(settings.risk, 'min_cash_reserve', 0.20)
        )
        
        self._risk_parameters = RiskParameters(
            stop_loss_percentage=getattr(settings.risk, 'stop_loss_pct', -0.10),
            take_profit_percentage=getattr(settings.risk, 'take_profit_pct', 0.20),
            trailing_stop_percentage=getattr(settings.risk, 'trailing_stop_pct', 0.05),
            max_drawdown=getattr(settings.risk, 'max_drawdown', -0.15),
            daily_loss_limit=getattr(settings.risk, 'daily_loss_limit', -0.05)
        )
        
        self._trading_timers = TradingTimers(
            market_data_interval=settings.trading.data_fetch_interval,
            ai_decision_interval=settings.trading.query_interval,
            position_monitoring_interval=getattr(settings.trading, 'position_interval', 60),
            balance_sync_interval=getattr(settings.trading, 'balance_sync_interval', 900),
            health_check_interval=getattr(settings.trading, 'health_check_interval', 300)
        )
        
        # Portfolio caps by asset
        self._portfolio_caps = getattr(settings.risk, 'portfolio_caps', {
            'BTC': 0.40,  # Max 40% BTC
            'ADA': 0.30,  # Max 30% ADA
            'ETH': 0.30,  # Max 30% ETH
            'default': 0.15  # 15% for other assets
        })
        
        self._logger.info("Trading constants initialized:")
        self._log_configuration_summary()
    
    def _log_configuration_summary(self) -> None:
        """Log trading configuration in a clean, readable format."""
        # Confidence thresholds
        self._logger.info(f"  Confidence Thresholds:")
        self._logger.info(f"    • Minimum: {self.min_confidence:.1%}")
        self._logger.info(f"    • High: {self.high_confidence:.1%}")
        self._logger.info(f"    • Very High: {self.very_high_confidence:.1%}")
        self._logger.info(f"    • Emergency Exit: {self.emergency_exit_confidence:.1%}")
        
        # Position limits
        self._logger.info(f"  Position Limits:")
        self._logger.info(f"    • Max Position Size: {self.max_position_size:.1%}")
        self._logger.info(f"    • Min Position Size: {self.min_position_size:.1%}")
        self._logger.info(f"    • Max Total Allocation: {self.max_total_allocation:.1%}")
        self._logger.info(f"    • Min Cash Reserve: {self.min_cash_reserve:.1%}")
        
        # Risk parameters
        self._logger.info(f"  Risk Parameters:")
        self._logger.info(f"    • Stop Loss: {self.stop_loss_pct:.1%}")
        self._logger.info(f"    • Take Profit: {self.take_profit_pct:.1%}")
        self._logger.info(f"    • Trailing Stop: {self.trailing_stop_pct:.1%}")
        self._logger.info(f"    • Max Drawdown: {self.max_drawdown_pct:.1%}")
        self._logger.info(f"    • Daily Loss Limit: {self.daily_loss_limit_pct:.1%}")
        
        # Timing intervals
        self._logger.info(f"  Timing Intervals:")
        self._logger.info(f"    • Market Data: {self.market_data_interval_sec}s ({self.market_data_interval_sec//60}m)")
        self._logger.info(f"    • AI Decisions: {self.ai_decision_interval_sec}s ({self.ai_decision_interval_sec//60}m)")
        self._logger.info(f"    • Position Monitoring: {self.position_monitoring_interval_sec}s")
        self._logger.info(f"    • Balance Sync: {self.balance_sync_interval_sec}s ({self.balance_sync_interval_sec//60}m)")
        
        # Portfolio caps
        self._logger.info(f"  Portfolio Caps:")
        for asset, cap in self._portfolio_caps.items():
            self._logger.info(f"    • {asset}: {cap:.1%}")
        
        # Trading configuration
        self._logger.info(f"  Trading Configuration:")
        self._logger.info(f"    • Mode: {self.get_trading_mode()}")
        self._logger.info(f"    • Live Trading: {self.is_live_trading()}")
        self._logger.info(f"    • Pairs: {', '.join(self.get_trading_pairs())}")
        self._logger.info(f"    • Intervals: {', '.join(self.get_trading_intervals())}")
        
        # AI configuration
        self._logger.info(f"  AI Configuration:")
        self._logger.info(f"    • Model: {self.get_ai_model()}")
        self._logger.info(f"    • Temperature: {self.get_ai_temperature()}")
        self._logger.info(f"    • Timeout: {self.get_ai_timeout()}s")
    
    # Confidence threshold properties
    @property
    def min_confidence(self) -> float:
        """Minimum confidence threshold for trade execution."""
        return self._confidence_thresholds.minimum
    
    @property
    def high_confidence(self) -> float:
        """High confidence threshold for larger positions."""
        return self._confidence_thresholds.high
    
    @property
    def very_high_confidence(self) -> float:
        """Very high confidence threshold for maximum positions."""
        return self._confidence_thresholds.very_high
    
    @property
    def emergency_exit_confidence(self) -> float:
        """Emergency exit confidence threshold."""
        return self._confidence_thresholds.emergency_exit
    
    # Position limit properties
    @property
    def max_position_size(self) -> float:
        """Maximum position size as fraction of portfolio."""
        return self._position_limits.max_position_size
    
    @property
    def min_position_size(self) -> float:
        """Minimum position size as fraction of portfolio."""
        return self._position_limits.min_position_size
    
    @property
    def max_total_allocation(self) -> float:
        """Maximum total allocation (leaving cash reserve)."""
        return self._position_limits.max_total_allocation
    
    @property
    def min_cash_reserve(self) -> float:
        """Minimum cash reserve percentage."""
        return self._position_limits.min_cash_reserve
    
    # Risk parameter properties
    @property
    def stop_loss_pct(self) -> float:
        """Default stop loss percentage."""
        return self._risk_parameters.stop_loss_percentage
    
    @property
    def take_profit_pct(self) -> float:
        """Default take profit percentage."""
        return self._risk_parameters.take_profit_percentage
    
    @property
    def trailing_stop_pct(self) -> float:
        """Default trailing stop percentage."""
        return self._risk_parameters.trailing_stop_percentage
    
    @property
    def max_drawdown_pct(self) -> float:
        """Maximum acceptable drawdown."""
        return self._risk_parameters.max_drawdown
    
    @property
    def daily_loss_limit_pct(self) -> float:
        """Daily loss limit percentage."""
        return self._risk_parameters.daily_loss_limit
    
    # Timing properties
    @property
    def market_data_interval_sec(self) -> int:
        """Market data fetch interval in seconds."""
        return self._trading_timers.market_data_interval
    
    @property
    def ai_decision_interval_sec(self) -> int:
        """AI decision interval in seconds."""
        return self._trading_timers.ai_decision_interval
    
    @property
    def position_monitoring_interval_sec(self) -> int:
        """Position monitoring interval in seconds."""
        return self._trading_timers.position_monitoring_interval
    
    @property
    def balance_sync_interval_sec(self) -> int:
        """Balance synchronization interval in seconds."""
        return self._trading_timers.balance_sync_interval
    
    # Portfolio management methods
    def get_portfolio_cap(self, asset: str) -> float:
        """Get portfolio cap for specific asset.
        
        Args:
            asset: Asset symbol (e.g., 'BTC', 'ADA')
            
        Returns:
            Maximum allocation percentage for the asset
        """
        return self._portfolio_caps.get(asset, self._portfolio_caps.get('default', 0.15))
    
    def get_position_size_for_confidence(self, confidence: float, base_size: float = 0.1) -> float:
        """Calculate position size based on confidence level.
        
        Args:
            confidence: AI confidence level (0.0 to 1.0)
            base_size: Base position size (default 10%)
            
        Returns:
            Adjusted position size as fraction of portfolio
        """
        if confidence >= self.very_high_confidence:
            return min(base_size * 1.5, self.max_position_size)
        elif confidence >= self.high_confidence:
            return min(base_size * 1.2, self.max_position_size)
        elif confidence >= self.min_confidence:
            return base_size
        else:
            return 0.0  # No trade below minimum confidence
    
    def validate_position_size(
        self,
        asset: str,
        position_size_usd: float,
        portfolio_value_usd: float,
        current_allocation_pct: float = 0.0
    ) -> Dict[str, Any]:
        """Validate position size against limits and portfolio caps.
        
        Args:
            asset: Asset symbol
            position_size_usd: Proposed position size in USD
            portfolio_value_usd: Total portfolio value in USD
            current_allocation_pct: Current allocation percentage for this asset
            
        Returns:
            Validation result with recommendations
        """
        if portfolio_value_usd <= 0:
            return {
                'is_valid': False,
                'reason': 'Invalid portfolio value',
                'recommended_size': 0.0
            }
        
        # Calculate position as percentage of portfolio
        position_pct = position_size_usd / portfolio_value_usd
        new_total_allocation = current_allocation_pct + position_pct
        
        # Check minimum position size
        if position_pct < self.min_position_size:
            return {
                'is_valid': False,
                'reason': f'Position too small (min {self.min_position_size:.1%})',
                'recommended_size': portfolio_value_usd * self.min_position_size
            }
        
        # Check maximum position size
        if position_pct > self.max_position_size:
            return {
                'is_valid': False,
                'reason': f'Position too large (max {self.max_position_size:.1%})',
                'recommended_size': portfolio_value_usd * self.max_position_size
            }
        
        # Check asset-specific portfolio cap
        asset_cap = self.get_portfolio_cap(asset)
        if new_total_allocation > asset_cap:
            remaining_cap = asset_cap - current_allocation_pct
            return {
                'is_valid': False,
                'reason': f'Exceeds {asset} portfolio cap ({asset_cap:.1%})',
                'recommended_size': portfolio_value_usd * remaining_cap if remaining_cap > 0 else 0.0
            }
        
        # Check total allocation limit
        if position_pct > (self.max_total_allocation - current_allocation_pct):
            return {
                'is_valid': False,
                'reason': f'Exceeds total allocation limit ({self.max_total_allocation:.1%})',
                'recommended_size': portfolio_value_usd * (self.max_total_allocation - current_allocation_pct)
            }
        
        return {
            'is_valid': True,
            'reason': 'Position size within all limits',
            'recommended_size': position_size_usd,
            'position_percentage': position_pct,
            'new_asset_allocation': new_total_allocation
        }
    
    def get_trading_pairs(self) -> List[str]:
        """Get configured trading pairs."""
        return self._settings.trading.pairs
    
    def get_trading_intervals(self) -> List[str]:
        """Get configured trading intervals."""
        return self._settings.trading.intervals
    
    def get_trading_mode(self) -> str:
        """Get current trading mode."""
        return self._settings.trading.mode
    
    def is_live_trading(self) -> bool:
        """Check if in live trading mode."""
        return self._settings.trading.mode == "live"
    
    def is_dry_run(self) -> bool:
        """Check if in dry run mode."""
        return self._settings.trading.mode == "dry_run"
    
    def get_ai_model(self) -> str:
        """Get AI model configuration."""
        return getattr(self._settings.ai, 'model', 'grok-4-0709')
    
    def get_ai_temperature(self) -> float:
        """Get AI temperature setting."""
        return getattr(self._settings.ai, 'temperature', 0.0)
    
    def get_ai_timeout(self) -> int:
        """Get AI request timeout."""
        return getattr(self._settings.ai, 'timeout', 160)
    
    def get_summary(self) -> Dict[str, Any]:
        """Get comprehensive configuration summary."""
        return {
            'confidence_thresholds': {
                'minimum': self.min_confidence,
                'high': self.high_confidence,
                'very_high': self.very_high_confidence,
                'emergency_exit': self.emergency_exit_confidence
            },
            'position_limits': {
                'max_position_size': self.max_position_size,
                'min_position_size': self.min_position_size,
                'max_total_allocation': self.max_total_allocation,
                'min_cash_reserve': self.min_cash_reserve
            },
            'risk_parameters': {
                'stop_loss': self.stop_loss_pct,
                'take_profit': self.take_profit_pct,
                'trailing_stop': self.trailing_stop_pct,
                'max_drawdown': self.max_drawdown_pct,
                'daily_loss_limit': self.daily_loss_limit_pct
            },
            'timing': {
                'market_data_interval': self.market_data_interval_sec,
                'ai_decision_interval': self.ai_decision_interval_sec,
                'position_monitoring_interval': self.position_monitoring_interval_sec,
                'balance_sync_interval': self.balance_sync_interval_sec
            },
            'portfolio_caps': self._portfolio_caps,
            'trading': {
                'pairs': self.get_trading_pairs(),
                'intervals': self.get_trading_intervals(),
                'mode': self.get_trading_mode(),
                'is_live': self.is_live_trading()
            },
            'ai': {
                'model': self.get_ai_model(),
                'temperature': self.get_ai_temperature(),
                'timeout': self.get_ai_timeout()
            }
        }
    
    def update_confidence_threshold(self, new_threshold: float) -> bool:
        """Runtime update of confidence threshold.
        
        Args:
            new_threshold: New minimum confidence threshold
            
        Returns:
            True if updated successfully
        """
        if not 0.0 <= new_threshold <= 1.0:
            self._logger.warning(f"Invalid confidence threshold: {new_threshold}")
            return False
        
        old_threshold = self._confidence_thresholds.minimum
        self._confidence_thresholds.minimum = new_threshold
        
        self._logger.info(
            f"Confidence threshold updated: {old_threshold:.1%} → {new_threshold:.1%}"
        )
        return True
    
    def update_position_limits(
        self,
        max_position: Optional[float] = None,
        min_position: Optional[float] = None,
        max_allocation: Optional[float] = None
    ) -> bool:
        """Runtime update of position limits.
        
        Args:
            max_position: New maximum position size
            min_position: New minimum position size
            max_allocation: New maximum total allocation
            
        Returns:
            True if updated successfully
        """
        updates = {}
        
        if max_position is not None:
            if 0.0 <= max_position <= 1.0:
                self._position_limits.max_position_size = max_position
                updates['max_position_size'] = max_position
            else:
                return False
        
        if min_position is not None:
            if 0.0 <= min_position <= self._position_limits.max_position_size:
                self._position_limits.min_position_size = min_position
                updates['min_position_size'] = min_position
            else:
                return False
        
        if max_allocation is not None:
            if 0.0 <= max_allocation <= 1.0:
                self._position_limits.max_total_allocation = max_allocation
                updates['max_total_allocation'] = max_allocation
            else:
                return False
        
        if updates:
            self._logger.info(f"Position limits updated: {updates}")
        
        return True
    
    def update_portfolio_cap(self, asset: str, new_cap: float) -> bool:
        """Update portfolio cap for specific asset.
        
        Args:
            asset: Asset symbol
            new_cap: New portfolio cap percentage
            
        Returns:
            True if updated successfully
        """
        if not 0.0 <= new_cap <= 1.0:
            self._logger.warning(f"Invalid portfolio cap for {asset}: {new_cap}")
            return False
        
        old_cap = self._portfolio_caps.get(asset, self._portfolio_caps.get('default', 0.15))
        self._portfolio_caps[asset] = new_cap
        
        self._logger.info(
            f"Portfolio cap updated for {asset}: {old_cap:.1%} → {new_cap:.1%}"
        )
        return True
    
    def calculate_adaptive_confidence_threshold(
        self,
        recent_win_rate: float,
        portfolio_performance: float,
        market_volatility: float
    ) -> float:
        """Calculate adaptive confidence threshold based on performance.
        
        Args:
            recent_win_rate: Recent trading win rate (0.0 to 1.0)
            portfolio_performance: Recent portfolio performance (-1.0 to 1.0)
            market_volatility: Market volatility (0.0 to 1.0)
            
        Returns:
            Adjusted confidence threshold
        """
        base_threshold = self.min_confidence
        
        # Adjust based on win rate
        if recent_win_rate > 0.7:
            threshold_adjustment = -0.1  # Lower threshold for good performance
        elif recent_win_rate < 0.4:
            threshold_adjustment = 0.15  # Raise threshold for poor performance
        else:
            threshold_adjustment = 0.0
        
        # Adjust based on portfolio performance
        if portfolio_performance < -0.1:  # 10% loss
            threshold_adjustment += 0.1  # More conservative
        elif portfolio_performance > 0.1:  # 10% gain
            threshold_adjustment -= 0.05  # Slightly more aggressive
        
        # Adjust based on market volatility
        if market_volatility > 0.3:  # High volatility
            threshold_adjustment += 0.05  # More conservative
        
        # Calculate final threshold
        adaptive_threshold = base_threshold + threshold_adjustment
        
        # Ensure within reasonable bounds
        return max(0.5, min(0.95, adaptive_threshold))
    
    def get_position_size_recommendation(
        self,
        confidence: float,
        asset: str,
        portfolio_value_usd: float,
        current_allocation_pct: float = 0.0,
        market_conditions: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Get position size recommendation based on multiple factors.
        
        Args:
            confidence: AI confidence level
            asset: Asset symbol
            portfolio_value_usd: Total portfolio value
            current_allocation_pct: Current allocation for this asset
            market_conditions: Optional market condition data
            
        Returns:
            Position size recommendation with reasoning
        """
        if confidence < self.min_confidence:
            return {
                'recommended_size_usd': 0.0,
                'recommended_percentage': 0.0,
                'reasoning': f'Confidence {confidence:.1%} below minimum {self.min_confidence:.1%}'
            }
        
        # Base position size from confidence
        base_size_pct = self.get_position_size_for_confidence(confidence)
        
        # Adjust for asset-specific cap
        asset_cap = self.get_portfolio_cap(asset)
        remaining_cap = asset_cap - current_allocation_pct
        max_additional_size_pct = max(0.0, remaining_cap)
        
        # Apply cap limit
        recommended_size_pct = min(base_size_pct, max_additional_size_pct)
        
        # Adjust for market conditions
        if market_conditions:
            volatility = market_conditions.get('volatility', 0.02)
            if volatility > 0.05:  # High volatility
                recommended_size_pct *= 0.8  # Reduce by 20%
            elif volatility < 0.02:  # Low volatility
                recommended_size_pct *= 1.1  # Increase by 10%
        
        # Final validation
        recommended_size_pct = max(
            self.min_position_size,
            min(recommended_size_pct, self.max_position_size)
        )
        
        recommended_size_usd = portfolio_value_usd * recommended_size_pct
        
        # Generate reasoning
        reasoning_parts = [
            f"Base size: {base_size_pct:.1%} (confidence: {confidence:.1%})",
            f"Asset cap: {asset_cap:.1%} ({asset})",
            f"Remaining cap: {max_additional_size_pct:.1%}"
        ]
        
        if market_conditions and 'volatility' in market_conditions:
            reasoning_parts.append(f"Volatility adjustment: {market_conditions['volatility']:.1%}")
        
        return {
            'recommended_size_usd': recommended_size_usd,
            'recommended_percentage': recommended_size_pct,
            'reasoning': ' | '.join(reasoning_parts),
            'confidence_factor': confidence,
            'asset_cap_utilization': (current_allocation_pct + recommended_size_pct) / asset_cap,
            'within_limits': True
        }
