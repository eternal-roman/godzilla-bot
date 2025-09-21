"""Comprehensive fee management system for professional trading."""

from typing import Dict, Any, Optional, Tuple, List
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass
from enum import Enum

from godzillabot.core.value_objects import Money, Price, Quantity
from godzillabot.infrastructure.logging import StructuredLogger


class FeeStructure(Enum):
    """Kraken's 9-tier fee structure."""
    TIER_0 = "tier_0"  # $0 - $50K
    TIER_1 = "tier_1"  # $50K - $100K
    TIER_2 = "tier_2"  # $100K - $250K
    TIER_3 = "tier_3"  # $250K - $500K
    TIER_4 = "tier_4"  # $500K - $1M
    TIER_5 = "tier_5"  # $1M - $2.5M
    TIER_6 = "tier_6"  # $2.5M - $5M
    TIER_7 = "tier_7"  # $5M - $10M
    TIER_8 = "tier_8"  # $10M+


@dataclass
class FeeRates:
    """Fee rates for maker and taker orders."""
    maker: Decimal
    taker: Decimal
    
    def to_dict(self) -> Dict[str, float]:
        """Convert to dictionary for logging."""
        return {
            'maker': float(self.maker),
            'taker': float(self.taker)
        }


@dataclass
class FeeCalculationResult:
    """Result of fee calculation with detailed breakdown."""
    entry_fee: Money
    exit_fee: Money
    total_round_trip_fee: Money
    fee_percentage: Decimal
    fee_tier: FeeStructure
    is_viable: bool
    minimum_profit_needed: Money
    buffer_percentage: Decimal
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/analysis."""
        return {
            'entry_fee': float(self.entry_fee.amount),
            'exit_fee': float(self.exit_fee.amount),
            'total_round_trip_fee': float(self.total_round_trip_fee.amount),
            'fee_percentage': float(self.fee_percentage),
            'fee_tier': self.fee_tier.value,
            'is_viable': self.is_viable,
            'minimum_profit_needed': float(self.minimum_profit_needed.amount),
            'buffer_percentage': float(self.buffer_percentage)
        }


@dataclass
class ArbitrageOpportunity:
    """Analysis of arbitrage opportunity profitability."""
    path_description: str
    gross_profit: Money
    total_fees: Money
    net_profit: Money
    profit_margin: Decimal
    is_profitable: bool
    risk_assessment: str
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for analysis."""
        return {
            'path_description': self.path_description,
            'gross_profit': float(self.gross_profit.amount),
            'total_fees': float(self.total_fees.amount),
            'net_profit': float(self.net_profit.amount),
            'profit_margin': float(self.profit_margin),
            'is_profitable': self.is_profitable,
            'risk_assessment': self.risk_assessment
        }


class KrakenFeeService:
    """Comprehensive Kraken fee service with 9-tier structure and professional fee management."""
    
    # Kraken's actual fee structure (as of 2024)
    KRAKEN_FEE_TIERS = {
        FeeStructure.TIER_0: FeeRates(Decimal('0.0016'), Decimal('0.0026')),  # 0-50K
        FeeStructure.TIER_1: FeeRates(Decimal('0.0014'), Decimal('0.0024')),  # 50K-100K
        FeeStructure.TIER_2: FeeRates(Decimal('0.0012'), Decimal('0.0022')),  # 100K-250K
        FeeStructure.TIER_3: FeeRates(Decimal('0.0010'), Decimal('0.0020')),  # 250K-500K
        FeeStructure.TIER_4: FeeRates(Decimal('0.0008'), Decimal('0.0018')),  # 500K-1M
        FeeStructure.TIER_5: FeeRates(Decimal('0.0006'), Decimal('0.0016')),  # 1M-2.5M
        FeeStructure.TIER_6: FeeRates(Decimal('0.0004'), Decimal('0.0014')),  # 2.5M-5M
        FeeStructure.TIER_7: FeeRates(Decimal('0.0002'), Decimal('0.0012')),  # 5M-10M
        FeeStructure.TIER_8: FeeRates(Decimal('0.0000'), Decimal('0.0010'))   # 10M+
    }
    
    # Volume thresholds for each tier (in USD)
    VOLUME_THRESHOLDS = {
        FeeStructure.TIER_0: Decimal('0'),
        FeeStructure.TIER_1: Decimal('50000'),
        FeeStructure.TIER_2: Decimal('100000'),
        FeeStructure.TIER_3: Decimal('250000'),
        FeeStructure.TIER_4: Decimal('500000'),
        FeeStructure.TIER_5: Decimal('1000000'),
        FeeStructure.TIER_6: Decimal('2500000'),
        FeeStructure.TIER_7: Decimal('5000000'),
        FeeStructure.TIER_8: Decimal('10000000')
    }
    
    def __init__(
        self,
        current_30_day_volume: Decimal = Decimal('0'),
        default_order_type: str = 'taker',
        fee_weighting: Decimal = Decimal('2.0'),  # 2x weighting for conservative estimation
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize Kraken fee service.
        
        Args:
            current_30_day_volume: Current 30-day trading volume in USD
            default_order_type: Default order type ('maker' or 'taker')
            fee_weighting: Fee weighting factor (2x for conservative estimation)
            logger: Optional logger
        """
        self._current_volume = current_30_day_volume
        self._default_order_type = default_order_type
        self._fee_weighting = fee_weighting
        self._logger = logger or StructuredLogger(__name__)
        
        # Determine current fee tier
        self._current_tier = self._determine_fee_tier(current_30_day_volume)
        self._current_rates = self.KRAKEN_FEE_TIERS[self._current_tier]
        
        self._logger.info(
            f"Fee service initialized: Tier {self._current_tier.value}, "
            f"Rates: {self._current_rates.to_dict()}, "
            f"Volume: ${float(current_30_day_volume):,.2f}"
        )
    
    def calculate_two_way_fee_cost(
        self,
        trade_amount_usd: Decimal,
        entry_order_type: str = 'taker',
        exit_order_type: str = 'taker'
    ) -> FeeCalculationResult:
        """Calculate complete round-trip fee cost with professional methodology.
        
        Args:
            trade_amount_usd: Trade amount in USD
            entry_order_type: Entry order type ('maker' or 'taker')
            exit_order_type: Exit order type ('maker' or 'taker')
            
        Returns:
            Comprehensive fee calculation result
        """
        # Get appropriate fee rates
        entry_rate = (
            self._current_rates.maker if entry_order_type == 'maker' 
            else self._current_rates.taker
        )
        exit_rate = (
            self._current_rates.maker if exit_order_type == 'maker'
            else self._current_rates.taker
        )
        
        # Calculate individual fees
        entry_fee = trade_amount_usd * entry_rate
        exit_fee = trade_amount_usd * exit_rate
        
        # Total round-trip fee
        total_fee = entry_fee + exit_fee
        
        # Apply 2x weighting for conservative fee estimation
        weighted_total_fee = total_fee * self._fee_weighting
        
        # Calculate percentages
        fee_percentage = (weighted_total_fee / trade_amount_usd) * 100
        
        # Determine viability (profit must exceed weighted fees + buffer)
        buffer_percentage = Decimal('0.5')  # 0.5% additional buffer
        minimum_profit_needed = weighted_total_fee + (trade_amount_usd * buffer_percentage / 100)
        
        # Trade is viable if expected profit exceeds minimum needed
        is_viable = True  # Will be determined by caller based on profit expectations
        
        return FeeCalculationResult(
            entry_fee=Money(entry_fee, "USD"),
            exit_fee=Money(exit_fee, "USD"),
            total_round_trip_fee=Money(weighted_total_fee, "USD"),
            fee_percentage=fee_percentage,
            fee_tier=self._current_tier,
            is_viable=is_viable,
            minimum_profit_needed=Money(minimum_profit_needed, "USD"),
            buffer_percentage=buffer_percentage
        )
    
    def assess_trade_viability(
        self,
        entry_price: Decimal,
        target_price: Decimal,
        trade_amount_usd: Decimal,
        position_context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Assess trade viability with position context and enhanced profit analysis.
        
        Args:
            entry_price: Entry price
            target_price: Target exit price
            trade_amount_usd: Trade amount in USD
            position_context: Optional context about existing positions
            
        Returns:
            Comprehensive trade viability assessment
        """
        # Calculate fee costs
        fee_result = self.calculate_two_way_fee_cost(trade_amount_usd)
        
        # Calculate gross profit
        if entry_price <= 0:
            return {
                'is_viable': False,
                'error': 'Invalid entry price',
                'fee_analysis': fee_result.to_dict()
            }
        
        price_change = target_price - entry_price
        gross_profit = (price_change / entry_price) * trade_amount_usd
        
        # Net profit after fees
        net_profit = gross_profit - fee_result.total_round_trip_fee.amount
        
        # Profit margin
        profit_margin = (net_profit / trade_amount_usd) * 100 if trade_amount_usd > 0 else Decimal('0')
        
        # Viability assessment
        is_viable = net_profit > 0 and profit_margin >= fee_result.buffer_percentage
        
        # Risk assessment
        risk_level = "low"
        if fee_result.fee_percentage > 2:  # More than 2% in fees
            risk_level = "high"
        elif fee_result.fee_percentage > 1:  # More than 1% in fees
            risk_level = "medium"
        
        # Position context analysis
        position_impact = "neutral"
        if position_context:
            existing_exposure = position_context.get('current_exposure_usd', 0)
            if existing_exposure > 0:
                new_total_exposure = existing_exposure + trade_amount_usd
                if new_total_exposure > position_context.get('max_position_limit', float('inf')):
                    position_impact = "exceeds_limit"
                elif new_total_exposure > existing_exposure * 1.5:
                    position_impact = "significant_increase"
        
        return {
            'is_viable': is_viable,
            'gross_profit_usd': float(gross_profit),
            'net_profit_usd': float(net_profit),
            'profit_margin_percent': float(profit_margin),
            'fee_analysis': fee_result.to_dict(),
            'risk_assessment': risk_level,
            'position_impact': position_impact,
            'recommendation': self._generate_recommendation(
                is_viable, profit_margin, risk_level, position_impact
            ),
            'trade_metrics': {
                'price_change_percent': float((price_change / entry_price) * 100),
                'profit_after_fees_percent': float(profit_margin),
                'fee_drag_percent': float(fee_result.fee_percentage),
                'risk_adjusted_return': float(profit_margin) if risk_level == "low" else float(profit_margin) * 0.7
            }
        }
    
    def calculate_arbitrage_fee_impact(
        self,
        path_costs: Dict[str, Decimal],
        path_description: str = "Multi-leg arbitrage"
    ) -> ArbitrageOpportunity:
        """Calculate arbitrage opportunity profitability with multi-leg fee optimization.
        
        Args:
            path_costs: Dictionary of path -> cost mappings
            path_description: Description of the arbitrage path
            
        Returns:
            Arbitrage opportunity analysis
        """
        total_volume = sum(path_costs.values())
        total_fees = Decimal('0')
        
        # Calculate fees for each leg
        for path, volume in path_costs.items():
            fee_result = self.calculate_two_way_fee_cost(volume)
            total_fees += fee_result.total_round_trip_fee.amount
        
        # Gross profit is the potential arbitrage profit (would be calculated externally)
        # For now, we'll estimate based on typical arbitrage margins
        estimated_gross_margin = Decimal('0.002')  # 0.2% typical arbitrage margin
        gross_profit = total_volume * estimated_gross_margin
        
        # Net profit after all fees
        net_profit = gross_profit - total_fees
        
        # Profit margin
        profit_margin = (net_profit / total_volume) * 100 if total_volume > 0 else Decimal('0')
        
        # Profitability assessment
        is_profitable = net_profit > 0 and profit_margin >= Decimal('0.1')  # Min 0.1% net margin
        
        # Risk assessment for arbitrage
        fee_to_volume_ratio = (total_fees / total_volume) * 100 if total_volume > 0 else Decimal('100')
        if fee_to_volume_ratio > 1:
            risk_assessment = "high_fee_risk"
        elif fee_to_volume_ratio > 0.5:
            risk_assessment = "moderate_risk"
        else:
            risk_assessment = "low_risk"
        
        return ArbitrageOpportunity(
            path_description=path_description,
            gross_profit=Money(gross_profit, "USD"),
            total_fees=Money(total_fees, "USD"),
            net_profit=Money(net_profit, "USD"),
            profit_margin=profit_margin,
            is_profitable=is_profitable,
            risk_assessment=risk_assessment
        )
    
    def get_optimal_order_type(
        self,
        urgency: str,
        market_conditions: Dict[str, Any]
    ) -> Tuple[str, str]:
        """Get optimal order types for entry and exit based on conditions.
        
        Args:
            urgency: Trade urgency ('low', 'medium', 'high')
            market_conditions: Market condition information
            
        Returns:
            Tuple of (entry_order_type, exit_order_type)
        """
        spread_pct = market_conditions.get('spread_percentage', 0.1)
        volatility = market_conditions.get('volatility', 0.02)
        
        # High urgency or volatile markets favor taker orders
        if urgency == 'high' or volatility > 0.05:
            return ('taker', 'taker')
        
        # Low urgency with tight spreads favor maker orders
        if urgency == 'low' and spread_pct < 0.05:
            return ('maker', 'maker')
        
        # Medium urgency uses mixed approach
        return ('taker', 'maker')
    
    def update_volume_tier(self, new_30_day_volume: Decimal) -> bool:
        """Update the fee tier based on new volume.
        
        Args:
            new_30_day_volume: New 30-day trading volume
            
        Returns:
            True if tier changed, False otherwise
        """
        old_tier = self._current_tier
        new_tier = self._determine_fee_tier(new_30_day_volume)
        
        if new_tier != old_tier:
            self._current_tier = new_tier
            self._current_rates = self.KRAKEN_FEE_TIERS[new_tier]
            self._current_volume = new_30_day_volume
            
            self._logger.info(
                f"Fee tier updated: {old_tier.value} → {new_tier.value}, "
                f"New rates: {self._current_rates.to_dict()}"
            )
            return True
        
        return False
    
    def _determine_fee_tier(self, volume: Decimal) -> FeeStructure:
        """Determine fee tier based on 30-day volume."""
        for tier in reversed(list(FeeStructure)):
            if volume >= self.VOLUME_THRESHOLDS[tier]:
                return tier
        return FeeStructure.TIER_0
    
    def _generate_recommendation(
        self,
        is_viable: bool,
        profit_margin: Decimal,
        risk_level: str,
        position_impact: str
    ) -> str:
        """Generate trading recommendation based on analysis."""
        if not is_viable:
            return "REJECT - Insufficient profit after fees"
        
        if position_impact == "exceeds_limit":
            return "REJECT - Exceeds position limits"
        
        if risk_level == "high" and profit_margin < 2:
            return "CAUTION - High fees with low profit margin"
        
        if profit_margin > 3 and risk_level == "low":
            return "STRONG_BUY - High profit, low risk"
        
        if profit_margin > 1:
            return "BUY - Profitable after fees"
        
        return "MARGINAL - Monitor for better entry"
    
    def get_fee_summary(self) -> Dict[str, Any]:
        """Get comprehensive fee service summary."""
        return {
            'current_tier': self._current_tier.value,
            'current_volume_usd': float(self._current_volume),
            'current_rates': self._current_rates.to_dict(),
            'fee_weighting': float(self._fee_weighting),
            'next_tier_threshold': float(self._get_next_tier_threshold()),
            'volume_to_next_tier': float(self._get_volume_to_next_tier()),
            'all_tiers': {
                tier.value: {
                    'threshold': float(self.VOLUME_THRESHOLDS[tier]),
                    'rates': rates.to_dict()
                }
                for tier, rates in self.KRAKEN_FEE_TIERS.items()
            }
        }
    
    def _get_next_tier_threshold(self) -> Decimal:
        """Get the volume threshold for the next tier."""
        current_tier_index = list(FeeStructure).index(self._current_tier)
        if current_tier_index < len(FeeStructure) - 1:
            next_tier = list(FeeStructure)[current_tier_index + 1]
            return self.VOLUME_THRESHOLDS[next_tier]
        return Decimal('0')  # Already at highest tier
    
    def _get_volume_to_next_tier(self) -> Decimal:
        """Get volume needed to reach next tier."""
        next_threshold = self._get_next_tier_threshold()
        if next_threshold > 0:
            return max(Decimal('0'), next_threshold - self._current_volume)
        return Decimal('0')
