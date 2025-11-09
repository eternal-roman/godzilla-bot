"""Portfolio value calculation with fee-inclusive cost basis."""

import asyncio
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
        get_kraken_cost_basis_fn: Optional[Callable[[str, str, Optional[Decimal]], Awaitable[Optional[Dict[str, Any]]]]] = None,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize portfolio calculator.
        
        Args:
            cost_basis_calculator: Cost basis calculator service
            get_trade_history_fn: Function to fetch trade history for an asset
            get_kraken_cost_basis_fn: Function to fetch cost basis directly from Kraken API
            logger: Optional logger
        """
        self._cost_basis_calculator = cost_basis_calculator
        self._get_trade_history_fn = get_trade_history_fn
        self._get_kraken_cost_basis_fn = get_kraken_cost_basis_fn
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
                # Silently skip positions without market data (likely non-tradable assets)
                # This is expected for assets not in allowed trading pairs
                self._logger.debug(f"No market price for {position.asset}, skipping position")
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
                    current_holding = position.quantity.value
                    
                    # CRITICAL: Use total_cost_usd from Kraken if available and matches current holding
                    # Kraken's total_cost_usd is calculated for REMAINING holdings after FIFO
                    # If total_quantity matches current_holding, use total_cost_usd directly
                    # Otherwise, calculate: avg_entry_price * current_holding
                    if hasattr(cost_basis, 'total_cost_usd') and cost_basis.total_cost_usd > 0:
                        # Check if we have quantity info from Kraken
                        # For Kraken API, total_cost_usd is already for remaining holdings
                        # Use it directly if it seems reasonable
                        total_cost_usd = cost_basis.total_cost_usd
                        # Verify: total_cost_usd should approximately equal avg_entry_price * expected_quantity
                        # If it's way off, recalculate
                        expected_cost = avg_entry_price * current_holding
                        cost_diff_pct = abs(total_cost_usd - expected_cost) / expected_cost if expected_cost > 0 else 1.0
                        
                        if cost_diff_pct < 0.1:  # Within 10% - use Kraken's calculation
                            total_cost_paid = total_cost_usd
                        else:
                            # Discrepancy detected - recalculate using avg_entry_price
                            self._logger.warning("")
                            self._logger.warning(f"╔══════════════════════════════════════════════════════════════════════╗")
                            self._logger.warning(f"║  DISCLAIMER: Cost Basis Calculation Discrepancy Detected            ║")
                            self._logger.warning(f"╚══════════════════════════════════════════════════════════════════════╝")
                            self._logger.warning(f"")
                            self._logger.warning(f"Asset: {position.asset}")
                            self._logger.warning(f"  └─ Kraken API total_cost_usd: ${total_cost_usd:.2f}")
                            self._logger.warning(f"  └─ Calculated from avg_entry_price: ${expected_cost:.2f}")
                            self._logger.warning(f"  └─ Difference: {cost_diff_pct:.1%}")
                            self._logger.warning(f"")
                            self._logger.warning(f"Using calculated value for accuracy. This may occur when:")
                            self._logger.warning(f"  • Current holdings differ from Kraken's FIFO calculation")
                            self._logger.warning(f"  • Partial sells have been executed")
                            self._logger.warning(f"  • Trade history synchronization is in progress")
                            self._logger.warning(f"")
                            total_cost_paid = expected_cost
                    else:
                        # No total_cost_usd available - calculate from avg_entry_price
                        total_cost_paid = avg_entry_price * current_holding
                    
                    confidence_score = cost_basis.confidence_score
                    cost_basis_method = cost_basis.method_used.value
                    
                    self._logger.debug(
                        f"Cost basis for {position.asset}: "
                        f"Avg Entry: ${avg_entry_price:.4f}, "
                        f"Current Holding: {current_holding:.6f}, "
                        f"Total Cost Paid: ${total_cost_paid:.2f}"
                    )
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
        
        # Warn about low confidence cost basis, but don't block trading cycle
        # Cost basis accuracy is important but shouldn't prevent trading
        if low_confidence_assets:
            from godzillabot.shared.constants import Colors
            
            self._logger.warning("")
            self._logger.warning(f"{Colors.WARNING}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
            self._logger.warning(f"{Colors.WARNING}║            WARNING: LOW COST BASIS CONFIDENCE                        ║{Colors.RESET}")
            self._logger.warning(f"{Colors.WARNING}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
            self._logger.warning("")
            
            for asset_info in low_confidence_assets:
                self._logger.warning(f"{Colors.WARNING}[Warning]{Colors.RESET} Asset: {asset_info['asset']}")
                self._logger.warning(f"  └─ Holdings: {asset_info['holding']:.6f}")
                # Format method name: uppercase for acronyms (FIFO), title case for others
                method_display = asset_info['method'].upper() if asset_info['method'] == 'fifo' else asset_info['method'].replace('_', ' ').title()
                self._logger.warning(f"  └─ Cost Basis Method: {method_display}")
                self._logger.warning(f"  └─ Confidence: {asset_info['confidence']:.1%}")
                self._logger.warning("")
            
            self._logger.warning(f"{Colors.WARNING}[Warning]{Colors.RESET} Portfolio calculation accuracy: {overall_accuracy:.1%}")
            self._logger.warning(f"{Colors.WARNING}[Info]{Colors.RESET} For better accuracy, run: python scripts/import_trade_history.py")
            self._logger.warning("")
            self._logger.warning(f"{Colors.INFO}[Info]{Colors.RESET} Trading will continue with available data")
            self._logger.warning("")
        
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
        """Get accurate cost basis for an asset.
        
        PRIORITY ORDER (as per user requirement):
        1. Kraken API cost basis fetch (PRIMARY - source of truth)
        2. Database trade history (SECONDARY - if Kraken unavailable)
        3. Position entry price fallback (LAST RESORT - low confidence)
        """
        # PRIMARY: Try Kraken API FIRST (source of truth)
        if self._get_kraken_cost_basis_fn:
            try:
                self._logger.info(
                    f"Fetching cost basis from Kraken API for {asset}..."
                )
                
                # Fetch cost basis from Kraken (uses USD as default quote currency)
                # Add timeout wrapper (30 seconds) to prevent hanging on slow API calls
                # Pass current_holding for accurate confidence calculation
                kraken_data = await asyncio.wait_for(
                    self._get_kraken_cost_basis_fn(asset, 'USD', current_holding),
                    timeout=30.0
                )
                
                if kraken_data and kraken_data.get('avg_entry_price'):
                    # Convert Kraken cost basis data to CostBasisResult format
                    from godzillabot.core.services.cost_basis_calculator import CostBasisMethod
                    
                    result = CostBasisResult(
                        avg_entry_price=Decimal(str(kraken_data['avg_entry_price'])),
                        total_cost_usd=Decimal(str(kraken_data.get('total_cost_usd', 0))),  # FIFO-adjusted cost for remaining holdings
                        method_used=CostBasisMethod.FIFO,  # Kraken uses FIFO
                        trades_count=kraken_data.get('trades_count', 0),
                        is_valid=True,
                        confidence_score=kraken_data.get('confidence_score', 0.9)
                    )
                    
                    self._logger.info(
                        f"Cost basis fetched from Kraken API for {asset}: "
                        f"${result.avg_entry_price:.4f} "
                        f"(trades: {result.trades_count}, confidence: {result.confidence_score:.1%})"
                    )
                    return result
                else:
                    self._logger.warning(
                        f"Kraken API returned no cost basis data for {asset}, "
                        f"trying database trade history..."
                    )
            except asyncio.TimeoutError:
                self._logger.warning(
                    f"Timeout fetching cost basis from Kraken for {asset} (>30s). "
                    f"Trying database trade history..."
                )
            except Exception as e:
                self._logger.warning(
                    f"Failed to fetch cost basis from Kraken for {asset}: {e}. "
                    f"Trying database trade history..."
                )
        
        # SECONDARY: Try database trade history if Kraken unavailable
        if self._get_trade_history_fn:
            try:
                trade_history = await self._get_trade_history_fn(asset)
                
                if trade_history:
                    # Calculate cost basis using comprehensive algorithm
                    result = await self._cost_basis_calculator.calculate_position_cost_basis(
                        asset=asset,
                        current_holding=current_holding,
                        trade_history=trade_history,
                        btc_usd_rate=btc_usd_rate
                    )
                    
                    if result and result.is_valid:
                        # Format method name for display
                        method_display = result.method_used.value.upper() if result.method_used.value == 'fifo' else result.method_used.value.replace('_', ' ').title()
                        self._logger.debug(
                            f"Cost basis calculated from database trade history for {asset}: "
                            f"${result.avg_entry_price:.4f} (method: {method_display}, "
                            f"confidence: {result.confidence_score:.1%})"
                        )
                        return result
            except Exception as e:
                self._logger.warning(f"Failed to get trade history from database for {asset}: {e}")
        
        # LAST RESORT: No trade history available from any source
        self._logger.info("")
        self._logger.info(f"╔══════════════════════════════════════════════════════════════════════╗")
        self._logger.info(f"║  INFO: Using Position Entry Price for Cost Basis                   ║")
        self._logger.info(f"╚══════════════════════════════════════════════════════════════════════╝")
        self._logger.info(f"")
        self._logger.info(f"Asset: {asset}")
        self._logger.info(f"  └─ No cost basis data available from Kraken API or database")
        self._logger.info(f"  └─ Using position entry price (acceptable for portfolio tracking)")
        self._logger.info(f"  └─ For accurate cost basis, ensure trade history is imported")
        self._logger.info(f"")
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
                # Format method name for display
                method_display = detail.cost_basis_method.upper() if detail.cost_basis_method == 'fifo' else detail.cost_basis_method.replace('_', ' ').title()
                validation_results['accuracy_issues'].append(
                    f"{detail.asset}: Low confidence ({detail.confidence_score:.1%}) "
                    f"using {method_display}"
                )
        
        # Overall assessment
        if portfolio.accuracy_score < 0.5:
            validation_results['accuracy_issues'].append(
                "Overall portfolio accuracy is below acceptable threshold"
            )
        
        return validation_results
