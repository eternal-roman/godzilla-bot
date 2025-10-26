"""Portfolio value calculation with fee-inclusive cost basis."""

from typing import Dict, List, Any, Optional, Callable, Awaitable
from decimal import Decimal
from dataclasses import dataclass

from godzillabot.core.entities import Position
from godzillabot.core.value_objects import Price, Money, Percentage
from godzillabot.core.services.cost_basis_calculator import CostBasisCalculator, CostBasisResult
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class PositionDetail:
    """Position detail with accurate cost basis."""
    asset: str
    amount: Decimal
    current_price: Price
    current_value: Money
    cost_basis: Price  # Fee-inclusive average entry price
    total_invested: Money  # ACTUAL amount paid (not derived)
    pnl_percentage: Decimal
    pnl_usd: Money
    status: str
    confidence_score: float
    cost_basis_method: str


@dataclass
class PortfolioValue:
    """Portfolio value with accurate P&L calculations."""
    total_value: Money
    cash_balance: Money
    invested_value: Money
    total_unrealized_pnl: Money
    total_unrealized_pnl_percentage: Percentage
    position_details: List[PositionDetail]
    accuracy_score: float  # Overall accuracy of calculations


class PortfolioValueCalculator:
    """Portfolio value calculation with accurate cost basis."""
    
    def __init__(
        self,
        cost_basis_calculator: CostBasisCalculator,
        get_trade_history_fn: Optional[Callable[[str], Awaitable[List[Dict[str, Any]]]]] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize portfolio calculator.
        
        Args:
            cost_basis_calculator: Cost basis calculator service
            get_trade_history_fn: Function to fetch trade history for an asset
            logger: Optional logger
        """
        self._cost_basis_calculator = cost_basis_calculator
        self._get_trade_history_fn = get_trade_history_fn
        self._logger = logger or StructuredLogger(__name__)
    
    async def calculate_portfolio_value(
        self,
        positions: List[Position],
        market_prices: Dict[str, Price],
        cash_balance: Money,
        btc_usd_rate: Optional[Decimal] = None
    ) -> PortfolioValue:
        """Calculate comprehensive portfolio value with accurate P&L.
        
        Args:
            positions: List of current positions
            market_prices: Current market prices by asset
            cash_balance: Current cash balance
            btc_usd_rate: Current BTC/USD rate for cross-currency conversion
            
        Returns:
            PortfolioValue with accurate calculations
        """
        position_details = []
        total_current_value = cash_balance.amount
        total_invested_value = Decimal('0')
        total_unrealized_pnl = Decimal('0')
        accuracy_scores = []
        
        # Portfolio calculation in progress
        low_confidence_assets = []
        
        for position in positions:
            if position.is_closed:
                continue
            
            # Get current market price
            if position.asset not in market_prices:
                self._logger.warning(f"No market price for {position.asset}, skipping")
                continue
            
            current_price = market_prices[position.asset]
            position_value = position.quantity.value * current_price.value
            total_current_value += position_value
            
            # Get accurate cost basis (fee-inclusive)
            try:
                cost_basis = await self._get_accurate_cost_basis(
                    position.asset, position.quantity.value, btc_usd_rate
                )
                
                if cost_basis and cost_basis.is_valid:
                    # Use accurate cost basis from trading history
                    avg_entry_price = cost_basis.avg_entry_price
                    total_cost_paid = cost_basis.total_cost_usd
                    confidence_score = cost_basis.confidence_score
                    cost_basis_method = cost_basis.method_used.value
                else:
                    # Fallback to position entry price (less accurate)
                    avg_entry_price = position.entry_price.value
                    total_cost_paid = position.quantity.value * avg_entry_price
                    confidence_score = 0.3  # Low confidence fallback
                    cost_basis_method = "position_fallback"
                    
                    self._logger.debug(
                        f"Using fallback cost basis for {position.asset} - "
                        f"accuracy may be compromised"
                    )
                
            except Exception as e:
                self._logger.error(f"Failed to calculate cost basis for {position.asset}: {e}")
                # Emergency fallback
                avg_entry_price = position.entry_price.value
                total_cost_paid = position.quantity.value * avg_entry_price
                confidence_score = 0.1  # Very low confidence
                cost_basis_method = "emergency_fallback"
            
            # Calculate accurate P&L
            pnl_usd = position_value - total_cost_paid
            pnl_pct = ((current_price.value - avg_entry_price) / avg_entry_price) * 100
            
            total_invested_value += total_cost_paid
            total_unrealized_pnl += pnl_usd
            accuracy_scores.append(confidence_score)
            
            # Track low confidence assets
            if confidence_score < 0.5:
                low_confidence_assets.append({
                    'asset': position.asset,
                    'confidence': confidence_score,
                    'method': cost_basis_method,
                    'holding': float(position.quantity.value)
                })
            
            # Determine position status
            status = self._determine_position_status(pnl_pct, current_price.value, avg_entry_price)
            
            position_detail = PositionDetail(
                asset=position.asset,
                amount=position.quantity.value,
                current_price=current_price,
                current_value=Money(position_value, cash_balance.currency),
                cost_basis=Price(avg_entry_price),
                total_invested=Money(total_cost_paid, cash_balance.currency),
                pnl_percentage=pnl_pct,
                pnl_usd=Money(pnl_usd, cash_balance.currency),
                status=status,
                confidence_score=confidence_score,
                cost_basis_method=cost_basis_method
            )
            
            position_details.append(position_detail)
        
        # Calculate total unrealized P&L percentage
        total_pnl_pct = Decimal('0')
        if total_invested_value > 0:
            total_pnl_pct = (total_unrealized_pnl / total_invested_value) * 100
        
        # Calculate overall accuracy score
        overall_accuracy = sum(accuracy_scores) / len(accuracy_scores) if accuracy_scores else 0.0
        
        # CRITICAL: Fail fast if any held asset has low confidence cost basis
        if low_confidence_assets:
            from godzillabot.shared.constants import Colors
            
            self._logger.error("")
            self._logger.error(f"{Colors.ERROR}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
            self._logger.error(f"{Colors.ERROR}║            CRITICAL: INSUFFICIENT COST BASIS DATA                    ║{Colors.RESET}")
            self._logger.error(f"{Colors.ERROR}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
            self._logger.error("")
            
            for asset_info in low_confidence_assets:
                self._logger.error(f"{Colors.ERROR}[Critical]{Colors.RESET} Asset: {asset_info['asset']}")
                self._logger.error(f"  └─ Holdings: {asset_info['holding']:.6f}")
                self._logger.error(f"  └─ Cost Basis Method: {asset_info['method']}")
                self._logger.error(f"  └─ Confidence: {asset_info['confidence']:.1%}")
                self._logger.error(f"  └─ Status: ❌ UNACCEPTABLE")
                self._logger.error("")
            
            self._logger.error(f"{Colors.ERROR}[Critical]{Colors.RESET} Portfolio calculation accuracy: {overall_accuracy:.1%}")
            self._logger.error(f"{Colors.ERROR}[Critical]{Colors.RESET} This is below the acceptable threshold of 50%.")
            self._logger.error("")
            self._logger.error(f"{Colors.WARNING}[Action Required]{Colors.RESET} To fix this issue:")
            self._logger.error(f"  1. Run: python scripts/import_trade_history.py")
            self._logger.error(f"  2. This will import historical trades from your exchange")
            self._logger.error(f"  3. Accurate cost basis is essential for trading decisions")
            self._logger.error("")
            self._logger.error(f"{Colors.ERROR}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
            self._logger.error(f"{Colors.ERROR}║                   TRADING CYCLE CANNOT CONTINUE                      ║{Colors.RESET}")
            self._logger.error(f"{Colors.ERROR}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
            
            # Raise exception to stop trading cycle
            raise ValueError(
                f"Insufficient cost basis data for {len(low_confidence_assets)} assets. "
                f"Overall portfolio accuracy: {overall_accuracy:.1%}. "
                f"Run 'python scripts/import_trade_history.py' to import historical trades."
            )
        
        portfolio_value = PortfolioValue(
            total_value=Money(total_current_value, cash_balance.currency),
            cash_balance=cash_balance,
            invested_value=Money(total_invested_value, cash_balance.currency),
            total_unrealized_pnl=Money(total_unrealized_pnl, cash_balance.currency),
            total_unrealized_pnl_percentage=Percentage(float(total_pnl_pct), allow_extended_range=True),
            position_details=position_details,
            accuracy_score=overall_accuracy
        )
        
        # Accuracy assessment logged via dual logger in application layer
        
        return portfolio_value
    
    async def _get_accurate_cost_basis(
        self,
        asset: str,
        current_holding: Decimal,
        btc_usd_rate: Optional[Decimal]
    ) -> Optional[CostBasisResult]:
        """Get accurate cost basis for an asset."""
        if not self._get_trade_history_fn:
            self._logger.debug(f"No trade history function available for {asset}")
            return None
        
        try:
            # Fetch trade history for the asset
            trade_history = await self._get_trade_history_fn(asset)
            
            if not trade_history:
                self._logger.debug(f"No trade history available for {asset} - using fallback cost basis")
                return None
            
            # Calculate cost basis using comprehensive algorithm
            return await self._cost_basis_calculator.calculate_position_cost_basis(
                asset=asset,
                current_holding=current_holding,
                trade_history=trade_history,
                btc_usd_rate=btc_usd_rate
            )
            
        except Exception as e:
            self._logger.error(f"Failed to get trade history for {asset}: {e}")
            return None
    
    def _determine_position_status(
        self,
        pnl_percentage: Decimal,
        current_price: Decimal,
        avg_entry_price: Decimal
    ) -> str:
        """Determine position status with user-preferred format."""
        if current_price < avg_entry_price:
            return "⚠️ BELOW COST BASIS"
        elif pnl_percentage > 0:
            return "📈 PROFITABLE"
        else:
            return "📉 AT LOSS"
    
    def format_portfolio_display(
        self,
        portfolio: PortfolioValue
    ) -> str:
        """Format portfolio using exact user-preferred pattern."""
        lines = []
        
        # Header
        total_value = portfolio.total_value.amount
        cash = portfolio.cash_balance.amount
        lines.append(f"PORTFOLIO VALUE: ${total_value:,.2f} (${cash:,.2f} cash)")
        
        if portfolio.position_details:
            lines.append("")
            lines.append("HOLDINGS BREAKDOWN:")
            
            for detail in portfolio.position_details:
                # Main position line - EXACT user format
                lines.append(
                    f"└─ {detail.asset}: {detail.amount:.6f} "
                    f"(${detail.current_value.amount:,.4f} USD @ ${detail.current_price.value:.4f})"
                )
                
                # Cost basis line - CRITICAL ACCURACY with actual invested amounts
                lines.append(
                    f"  └─ Cost Basis: ${detail.cost_basis.value:.4f} | "
                    f"Total Invested: ${detail.total_invested.amount:.2f}"
                )
                
                # P&L line - ACCURATE calculation using actual cost
                pnl_sign = "+" if detail.pnl_usd.amount >= 0 else ""
                lines.append(
                    f"  └─ Current Value: ${detail.current_value.amount:.2f} | "
                    f"P&L: {pnl_sign}{detail.pnl_percentage:.1f}% "
                    f"(${pnl_sign}{detail.pnl_usd.amount:.2f}) {detail.status}"
                )
        
        # Total unrealized P&L - EXACT user format
        total_pnl = portfolio.total_unrealized_pnl.amount
        lines.append("")
        pnl_sign = "+" if total_pnl >= 0 else ""
        
        if total_pnl >= 0:
            status = "📈 PROFITABLE"
        else:
            status = "⚠️ AT LOSS"
        
        lines.append(f"UNREALIZED P&L: ${pnl_sign}{total_pnl:.2f} {status}")
        
        return "\n".join(lines)
    
    def validate_portfolio_calculations(
        self,
        portfolio: PortfolioValue
    ) -> Dict[str, Any]:
        """Validate portfolio calculation accuracy."""
        validation_results = {
            'overall_accuracy': portfolio.accuracy_score,
            'total_positions': len(portfolio.position_details),
            'high_confidence_positions': 0,
            'medium_confidence_positions': 0,
            'low_confidence_positions': 0,
            'accuracy_issues': []
        }
        
        for detail in portfolio.position_details:
            if detail.confidence_score >= 0.8:
                validation_results['high_confidence_positions'] += 1
            elif detail.confidence_score >= 0.5:
                validation_results['medium_confidence_positions'] += 1
            else:
                validation_results['low_confidence_positions'] += 1
                validation_results['accuracy_issues'].append(
                    f"{detail.asset}: Low confidence ({detail.confidence_score:.1%}) "
                    f"using {detail.cost_basis_method}"
                )
        
        # Overall assessment
        if portfolio.accuracy_score < 0.5:
            validation_results['accuracy_issues'].append(
                "Overall portfolio accuracy is below acceptable threshold"
            )
        
        return validation_results
