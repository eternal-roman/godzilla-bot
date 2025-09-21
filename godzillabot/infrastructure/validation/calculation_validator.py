"""Comprehensive calculation validation framework with professional accuracy standards."""

from typing import Dict, Any, List, Optional, Tuple
from decimal import Decimal
from dataclasses import dataclass
from enum import Enum

from godzillabot.core.entities import Portfolio, Position
from godzillabot.core.balance import TradingLedger, Balance
from godzillabot.core.services.cost_basis_calculator import CostBasisResult
from godzillabot.core.services.portfolio_calculator import PortfolioValue
from godzillabot.infrastructure.logging import StructuredLogger


class ValidationSeverity(Enum):
    """Validation issue severity levels."""
    INFO = "info"
    WARNING = "warning" 
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class ValidationIssue:
    """Individual validation issue."""
    severity: ValidationSeverity
    component: str
    message: str
    current_value: Optional[float] = None
    expected_value: Optional[float] = None
    tolerance: Optional[float] = None
    suggestion: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging."""
        return {
            'severity': self.severity.value,
            'component': self.component,
            'message': self.message,
            'current_value': self.current_value,
            'expected_value': self.expected_value,
            'tolerance': self.tolerance,
            'suggestion': self.suggestion
        }


@dataclass
class ValidationResult:
    """Comprehensive validation result."""
    is_valid: bool
    overall_score: float  # 0.0 to 1.0
    issues: List[ValidationIssue]
    component_scores: Dict[str, float]
    accuracy_metrics: Dict[str, Any]
    
    def get_issues_by_severity(self, severity: ValidationSeverity) -> List[ValidationIssue]:
        """Get issues by severity level."""
        return [issue for issue in self.issues if issue.severity == severity]
    
    def has_critical_issues(self) -> bool:
        """Check if there are critical issues."""
        return any(issue.severity == ValidationSeverity.CRITICAL for issue in self.issues)
    
    def has_errors(self) -> bool:
        """Check if there are errors."""
        return any(issue.severity == ValidationSeverity.ERROR for issue in self.issues)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging."""
        return {
            'is_valid': self.is_valid,
            'overall_score': self.overall_score,
            'issues': [issue.to_dict() for issue in self.issues],
            'component_scores': self.component_scores,
            'accuracy_metrics': self.accuracy_metrics,
            'critical_issues': len(self.get_issues_by_severity(ValidationSeverity.CRITICAL)),
            'errors': len(self.get_issues_by_severity(ValidationSeverity.ERROR)),
            'warnings': len(self.get_issues_by_severity(ValidationSeverity.WARNING))
        }


class CalculationValidator:
    """Validates calculation accuracy for trading decisions with professional standards."""
    
    # Accuracy standards for professional trading
    PRECISION_REQUIREMENTS = {
        'portfolio_value': Decimal('0.01'),      # Penny precision
        'cost_basis': Decimal('0.01'),           # Penny precision
        'pnl_calculation': Decimal('0.10'),      # $0.10 tolerance for trading decisions
        'balance_aggregation': Decimal('0.00000001'),  # 8 decimal crypto precision
        'currency_conversion': Decimal('0.01'),  # Penny precision for USD equivalent
    }
    
    # Critical error thresholds
    CRITICAL_THRESHOLDS = {
        'portfolio_value_error': Decimal('1.00'),    # >$1.00 difference is critical
        'cost_basis_error': Decimal('0.50'),         # >$0.50 cost basis error is critical
        'balance_aggregation_error': Decimal('0.01'), # >$0.01 balance error is critical
    }
    
    def __init__(self, logger: Optional[StructuredLogger] = None):
        """Initialize calculation validator.
        
        Args:
            logger: Optional logger for validation reporting
        """
        self._logger = logger or StructuredLogger(__name__)
    
    def validate_portfolio_calculations(
        self,
        portfolio: PortfolioValue,
        reference_data: Optional[Dict[str, Any]] = None
    ) -> ValidationResult:
        """Validate portfolio calculations against professional accuracy standards.
        
        Args:
            portfolio: Portfolio value to validate
            reference_data: Optional reference data for cross-validation
            
        Returns:
            Comprehensive validation result
        """
        issues = []
        component_scores = {}
        
        # Validate cost basis accuracy
        cost_basis_score, cost_basis_issues = self._validate_cost_basis_accuracy(portfolio)
        issues.extend(cost_basis_issues)
        component_scores['cost_basis'] = cost_basis_score
        
        # Validate P&L calculations
        pnl_score, pnl_issues = self._validate_pnl_calculations(portfolio)
        issues.extend(pnl_issues)
        component_scores['pnl_calculations'] = pnl_score
        
        # Validate balance aggregation
        balance_score, balance_issues = self._validate_balance_aggregation(portfolio)
        issues.extend(balance_issues)
        component_scores['balance_aggregation'] = balance_score
        
        # Validate fee inclusion
        fee_score, fee_issues = self._validate_fee_inclusion(portfolio)
        issues.extend(fee_issues)
        component_scores['fee_inclusion'] = fee_score
        
        # Calculate overall score
        overall_score = sum(component_scores.values()) / len(component_scores) if component_scores else 0.0
        
        # Determine if valid (no critical issues and overall score > 0.7)
        is_valid = not any(
            issue.severity == ValidationSeverity.CRITICAL for issue in issues
        ) and overall_score >= 0.7
        
        # Accuracy metrics
        accuracy_metrics = {
            'portfolio_accuracy': portfolio.accuracy_score,
            'validation_score': overall_score,
            'total_positions': len(portfolio.position_details),
            'high_confidence_positions': sum(
                1 for detail in portfolio.position_details 
                if detail.confidence_score >= 0.8
            ),
            'precision_compliance': self._check_precision_compliance(portfolio)
        }
        
        return ValidationResult(
            is_valid=is_valid,
            overall_score=overall_score,
            issues=issues,
            component_scores=component_scores,
            accuracy_metrics=accuracy_metrics
        )
    
    def _validate_cost_basis_accuracy(
        self,
        portfolio: PortfolioValue
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate cost basis calculation accuracy."""
        issues = []
        score = 1.0
        
        for detail in portfolio.position_details:
            # Check if cost basis includes fees (mandatory requirement)
            if detail.cost_basis_method == "position_fallback":
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.ERROR,
                    component="cost_basis",
                    message=f"{detail.asset}: Cost basis using fallback method - fees may not be included",
                    suggestion="Improve trade history data quality for accurate cost basis"
                ))
                score *= 0.7
            
            elif detail.cost_basis_method == "emergency_fallback":
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.CRITICAL,
                    component="cost_basis",
                    message=f"{detail.asset}: Cost basis using emergency fallback - accuracy compromised",
                    suggestion="Fix trade history access for accurate calculations"
                ))
                score *= 0.3
            
            # Check confidence score
            if detail.confidence_score < 0.5:
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.WARNING,
                    component="cost_basis",
                    message=f"{detail.asset}: Low cost basis confidence ({detail.confidence_score:.1%})",
                    current_value=detail.confidence_score,
                    suggestion="Verify trade history data completeness"
                ))
                score *= 0.9
            
            # Validate that cost basis is reasonable
            current_price = float(detail.current_price.value)
            cost_basis_price = float(detail.cost_basis.value)
            
            # Cost basis shouldn't be wildly different from current price (basic sanity check)
            price_ratio = abs(cost_basis_price - current_price) / current_price
            if price_ratio > 2.0:  # More than 200% difference
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.WARNING,
                    component="cost_basis",
                    message=f"{detail.asset}: Cost basis ({cost_basis_price:.4f}) very different from current price ({current_price:.4f})",
                    current_value=cost_basis_price,
                    expected_value=current_price,
                    suggestion="Verify trade history and price data accuracy"
                ))
        
        return score, issues
    
    def _validate_pnl_calculations(
        self,
        portfolio: PortfolioValue
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate P&L calculations use actual invested amounts."""
        issues = []
        score = 1.0
        
        for detail in portfolio.position_details:
            # Verify P&L uses actual cost, not derived calculation
            current_value = detail.current_value.amount
            total_invested = detail.total_invested.amount
            calculated_pnl = current_value - total_invested
            reported_pnl = detail.pnl_usd.amount
            
            # Check for P&L calculation accuracy (within $0.10 tolerance)
            pnl_diff = abs(calculated_pnl - reported_pnl)
            if pnl_diff > self.PRECISION_REQUIREMENTS['pnl_calculation']:
                severity = (
                    ValidationSeverity.CRITICAL if pnl_diff > Decimal('1.00')
                    else ValidationSeverity.ERROR if pnl_diff > Decimal('0.50')
                    else ValidationSeverity.WARNING
                )
                
                issues.append(ValidationIssue(
                    severity=severity,
                    component="pnl_calculation",
                    message=f"{detail.asset}: P&L calculation error of ${pnl_diff:.2f}",
                    current_value=float(reported_pnl),
                    expected_value=float(calculated_pnl),
                    tolerance=float(self.PRECISION_REQUIREMENTS['pnl_calculation']),
                    suggestion="Check cost basis calculation and current value computation"
                ))
                
                if severity == ValidationSeverity.CRITICAL:
                    score *= 0.3
                elif severity == ValidationSeverity.ERROR:
                    score *= 0.7
                else:
                    score *= 0.9
            
            # Validate percentage calculation
            if total_invested > 0:
                expected_pnl_pct = (calculated_pnl / total_invested) * 100
                reported_pnl_pct = float(detail.pnl_percentage)
                pnl_pct_diff = abs(expected_pnl_pct - reported_pnl_pct)
                
                if pnl_pct_diff > 0.1:  # More than 0.1% difference
                    issues.append(ValidationIssue(
                        severity=ValidationSeverity.WARNING,
                        component="pnl_calculation",
                        message=f"{detail.asset}: P&L percentage calculation off by {pnl_pct_diff:.2f}%",
                        current_value=reported_pnl_pct,
                        expected_value=float(expected_pnl_pct),
                        suggestion="Verify percentage calculation formula"
                    ))
        
        return score, issues
    
    def _validate_balance_aggregation(
        self,
        portfolio: PortfolioValue
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate balance aggregation meets precision requirements."""
        issues = []
        score = 1.0
        
        # Check portfolio value consistency
        calculated_total = portfolio.cash_balance.amount
        for detail in portfolio.position_details:
            calculated_total += detail.current_value.amount
        
        reported_total = portfolio.total_value.amount
        value_diff = abs(calculated_total - reported_total)
        
        if value_diff > self.PRECISION_REQUIREMENTS['portfolio_value']:
            severity = (
                ValidationSeverity.CRITICAL if value_diff > self.CRITICAL_THRESHOLDS['portfolio_value_error']
                else ValidationSeverity.ERROR
            )
            
            issues.append(ValidationIssue(
                severity=severity,
                component="balance_aggregation",
                message=f"Portfolio value aggregation error: ${value_diff:.2f}",
                current_value=float(reported_total),
                expected_value=float(calculated_total),
                tolerance=float(self.PRECISION_REQUIREMENTS['portfolio_value']),
                suggestion="Check individual position value calculations"
            ))
            
            score *= 0.5 if severity == ValidationSeverity.CRITICAL else 0.8
        
        # Validate invested value calculation
        calculated_invested = sum(detail.total_invested.amount for detail in portfolio.position_details)
        reported_invested = portfolio.invested_value.amount
        invested_diff = abs(calculated_invested - reported_invested)
        
        if invested_diff > self.PRECISION_REQUIREMENTS['cost_basis']:
            issues.append(ValidationIssue(
                severity=ValidationSeverity.ERROR,
                component="balance_aggregation",
                message=f"Invested value aggregation error: ${invested_diff:.2f}",
                current_value=float(reported_invested),
                expected_value=float(calculated_invested),
                suggestion="Verify cost basis calculations for all positions"
            ))
            score *= 0.8
        
        return score, issues
    
    def _validate_fee_inclusion(
        self,
        portfolio: PortfolioValue
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate that fees are properly included in calculations."""
        issues = []
        score = 1.0
        
        for detail in portfolio.position_details:
            # Check if cost basis method suggests fee inclusion
            if detail.cost_basis_method in ["recent_weighted", "fifo"]:
                # These methods should include fees
                if detail.confidence_score >= 0.8:
                    continue  # High confidence suggests fees are included
                else:
                    issues.append(ValidationIssue(
                        severity=ValidationSeverity.WARNING,
                        component="fee_inclusion",
                        message=f"{detail.asset}: Moderate confidence in fee-inclusive cost basis",
                        current_value=detail.confidence_score,
                        suggestion="Verify trade history includes complete fee information"
                    ))
                    score *= 0.95
            
            elif detail.cost_basis_method == "proportional":
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.WARNING,
                    component="fee_inclusion",
                    message=f"{detail.asset}: Using proportional method - fee inclusion uncertain",
                    suggestion="Improve trade history to enable FIFO or recent weighted calculation"
                ))
                score *= 0.9
            
            else:
                # Fallback methods likely don't include fees
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.ERROR,
                    component="fee_inclusion",
                    message=f"{detail.asset}: Cost basis method doesn't guarantee fee inclusion",
                    suggestion="Fix trade history access to enable fee-inclusive calculations"
                ))
                score *= 0.7
        
        return score, issues
    
    def _check_precision_compliance(self, portfolio: PortfolioValue) -> Dict[str, bool]:
        """Check compliance with precision requirements."""
        compliance = {}
        
        # Portfolio value precision (penny accuracy)
        portfolio_decimal_places = self._count_decimal_places(portfolio.total_value.amount)
        compliance['portfolio_value_precision'] = portfolio_decimal_places <= 2
        
        # Cost basis precision
        compliance['cost_basis_precision'] = all(
            self._count_decimal_places(detail.cost_basis.value) <= 8  # Crypto precision
            for detail in portfolio.position_details
        )
        
        # P&L precision
        compliance['pnl_precision'] = all(
            self._count_decimal_places(detail.pnl_usd.amount) <= 2  # Dollar precision
            for detail in portfolio.position_details
        )
        
        return compliance
    
    def _count_decimal_places(self, value: Decimal) -> int:
        """Count decimal places in a Decimal value."""
        return -value.as_tuple().exponent if value.as_tuple().exponent < 0 else 0
    
    def validate_trading_ledger(
        self,
        ledger: TradingLedger,
        exchange_balances: Optional[Dict[str, float]] = None
    ) -> ValidationResult:
        """Validate trading ledger accuracy and consistency.
        
        Args:
            ledger: Trading ledger to validate
            exchange_balances: Optional exchange balances for drift checking
            
        Returns:
            Validation result for the ledger
        """
        issues = []
        component_scores = {}
        
        # Validate balance consistency
        balance_score, balance_issues = self._validate_ledger_balance_consistency(ledger)
        issues.extend(balance_issues)
        component_scores['balance_consistency'] = balance_score
        
        # Validate transaction integrity
        transaction_score, transaction_issues = self._validate_transaction_integrity(ledger)
        issues.extend(transaction_issues)
        component_scores['transaction_integrity'] = transaction_score
        
        # Validate drift if exchange data available
        if exchange_balances:
            drift_score, drift_issues = self._validate_balance_drift(ledger, exchange_balances)
            issues.extend(drift_issues)
            component_scores['balance_drift'] = drift_score
        
        # Calculate overall score
        overall_score = sum(component_scores.values()) / len(component_scores) if component_scores else 0.0
        
        is_valid = not any(issue.severity == ValidationSeverity.CRITICAL for issue in issues)
        
        return ValidationResult(
            is_valid=is_valid,
            overall_score=overall_score,
            issues=issues,
            component_scores=component_scores,
            accuracy_metrics={
                'ledger_currencies': len(ledger.balances),
                'total_transactions': len(ledger.transactions),
                'last_sync': ledger.last_sync.isoformat() if ledger.last_sync else None
            }
        )
    
    def _validate_ledger_balance_consistency(
        self,
        ledger: TradingLedger
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate internal ledger balance consistency."""
        issues = []
        score = 1.0
        
        for currency, balance in ledger.balances.items():
            # Check total = available + reserved
            expected_total = balance.available.amount + balance.reserved.amount
            actual_total = balance.total.amount
            diff = abs(expected_total - actual_total)
            
            if diff > self.PRECISION_REQUIREMENTS['balance_aggregation']:
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.CRITICAL,
                    component="balance_consistency",
                    message=f"{currency}: Balance total inconsistency - ${diff:.8f}",
                    current_value=float(actual_total),
                    expected_value=float(expected_total),
                    suggestion="Fix balance aggregation logic"
                ))
                score *= 0.5
            
            # Check for negative balances
            if balance.available.amount < 0:
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.CRITICAL,
                    component="balance_consistency",
                    message=f"{currency}: Negative available balance: {balance.available.amount}",
                    current_value=float(balance.available.amount),
                    suggestion="Investigate transaction history for balance calculation errors"
                ))
                score *= 0.3
        
        return score, issues
    
    def _validate_transaction_integrity(
        self,
        ledger: TradingLedger
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate transaction integrity and audit trail."""
        issues = []
        score = 1.0
        
        # Check for transaction ID uniqueness
        transaction_ids = [str(tx.id) for tx in ledger.transactions]
        if len(transaction_ids) != len(set(transaction_ids)):
            issues.append(ValidationIssue(
                severity=ValidationSeverity.CRITICAL,
                component="transaction_integrity",
                message="Duplicate transaction IDs detected",
                suggestion="Fix transaction ID generation"
            ))
            score *= 0.5
        
        # Check for missing required fields
        for tx in ledger.transactions:
            if not tx.currency or not tx.amount or not tx.transaction_type:
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.ERROR,
                    component="transaction_integrity",
                    message=f"Transaction {tx.id} missing required fields",
                    suggestion="Ensure all transactions have complete data"
                ))
                score *= 0.8
        
        # Check chronological order
        timestamps = [tx.timestamp for tx in ledger.transactions]
        if timestamps != sorted(timestamps):
            issues.append(ValidationIssue(
                severity=ValidationSeverity.WARNING,
                component="transaction_integrity",
                message="Transactions not in chronological order",
                suggestion="Sort transactions by timestamp for accurate auditing"
            ))
            score *= 0.95
        
        return score, issues
    
    def _validate_balance_drift(
        self,
        ledger: TradingLedger,
        exchange_balances: Dict[str, float]
    ) -> Tuple[float, List[ValidationIssue]]:
        """Validate balance drift against exchange."""
        issues = []
        score = 1.0
        
        drift_analysis = ledger.detect_balance_drift(exchange_balances, Decimal('1.0'))  # 1% threshold
        
        for currency, drift_info in drift_analysis.items():
            drift_pct = abs(drift_info['drift_percentage'])
            
            if drift_info['requires_correction']:
                severity = (
                    ValidationSeverity.CRITICAL if drift_pct > 10
                    else ValidationSeverity.ERROR if drift_pct > 5
                    else ValidationSeverity.WARNING
                )
                
                issues.append(ValidationIssue(
                    severity=severity,
                    component="balance_drift",
                    message=f"{currency}: Balance drift of {drift_pct:.2f}%",
                    current_value=drift_info['domain_balance'],
                    expected_value=drift_info['exchange_balance'],
                    tolerance=1.0,
                    suggestion="Run balance synchronization to correct drift"
                ))
                
                if severity == ValidationSeverity.CRITICAL:
                    score *= 0.3
                elif severity == ValidationSeverity.ERROR:
                    score *= 0.7
                else:
                    score *= 0.9
        
        return score, issues
    
    def validate_kraken_asset_aggregation(
        self,
        raw_kraken_balances: Dict[str, float],
        aggregated_balances: Dict[str, float]
    ) -> ValidationResult:
        """Validate Kraken asset suffix aggregation accuracy.
        
        Args:
            raw_kraken_balances: Raw balances from Kraken (with .F, .B, .M, .S suffixes)
            aggregated_balances: Aggregated balances by base asset
            
        Returns:
            Validation result for aggregation accuracy
        """
        issues = []
        component_scores = {'kraken_aggregation': 1.0}
        
        # Expected aggregation per Kraken documentation
        expected_aggregated = {}
        
        for kraken_asset, balance in raw_kraken_balances.items():
            if balance <= 0:
                continue
            
            # Parse asset and suffix
            parts = kraken_asset.split('.')
            base_asset = self._standardize_kraken_asset(parts[0])
            suffix = parts[1] if len(parts) > 1 else ''
            
            # Include in aggregation per Kraken rules
            if suffix in ['', 'F', 'M', 'B']:  # Tradeable assets
                if base_asset not in expected_aggregated:
                    expected_aggregated[base_asset] = 0.0
                expected_aggregated[base_asset] += balance
            # Exclude .S (staked) from tradeable aggregation
        
        # Compare with actual aggregation
        for asset, expected_balance in expected_aggregated.items():
            actual_balance = aggregated_balances.get(asset, 0.0)
            diff = abs(expected_balance - actual_balance)
            
            if diff > float(self.PRECISION_REQUIREMENTS['balance_aggregation']):
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.CRITICAL,
                    component="kraken_aggregation",
                    message=f"Kraken {asset} aggregation error: {diff:.8f}",
                    current_value=actual_balance,
                    expected_value=expected_balance,
                    suggestion="Fix Kraken asset suffix aggregation logic"
                ))
                component_scores['kraken_aggregation'] *= 0.5
        
        # Check for missing assets in aggregation
        for asset in expected_aggregated:
            if asset not in aggregated_balances:
                issues.append(ValidationIssue(
                    severity=ValidationSeverity.ERROR,
                    component="kraken_aggregation",
                    message=f"Missing {asset} in aggregated balances",
                    expected_value=expected_aggregated[asset],
                    suggestion="Ensure all Kraken asset variants are aggregated"
                ))
                component_scores['kraken_aggregation'] *= 0.7
        
        overall_score = component_scores['kraken_aggregation']
        is_valid = not any(issue.severity == ValidationSeverity.CRITICAL for issue in issues)
        
        return ValidationResult(
            is_valid=is_valid,
            overall_score=overall_score,
            issues=issues,
            component_scores=component_scores,
            accuracy_metrics={
                'raw_kraken_assets': len(raw_kraken_balances),
                'aggregated_assets': len(aggregated_balances),
                'expected_aggregated_assets': len(expected_aggregated)
            }
        )
    
    def _standardize_kraken_asset(self, kraken_asset: str) -> str:
        """Convert Kraken asset to standard format."""
        asset_mapping = {
            'XXBT': 'BTC',
            'XBT': 'BTC', 
            'XETH': 'ETH',
            'ZUSD': 'USD',
            'ZEUR': 'EUR',
            'XADA': 'ADA'
        }
        return asset_mapping.get(kraken_asset, kraken_asset)
    
    def generate_validation_report(self, validation_result: ValidationResult) -> str:
        """Generate human-readable validation report.
        
        Args:
            validation_result: Validation result to format
            
        Returns:
            Formatted validation report
        """
        lines = [
            "╔══════════════════════════════════════════════════════════════════╗",
            "║                    CALCULATION VALIDATION REPORT                 ║", 
            "╚══════════════════════════════════════════════════════════════════╝",
            "",
            f"Overall Status: {'✓ VALID' if validation_result.is_valid else '✗ INVALID'}",
            f"Validation Score: {validation_result.overall_score:.1%}",
            f"Total Issues: {len(validation_result.issues)}",
            ""
        ]
        
        # Component scores
        lines.append("COMPONENT SCORES:")
        lines.append("─" * 50)
        for component, score in validation_result.component_scores.items():
            status = "✓" if score >= 0.8 else "⚠️" if score >= 0.6 else "✗"
            lines.append(f"{component}: {score:.1%} {status}")
        
        # Issues by severity
        for severity in [ValidationSeverity.CRITICAL, ValidationSeverity.ERROR, ValidationSeverity.WARNING]:
            severity_issues = validation_result.get_issues_by_severity(severity)
            if severity_issues:
                lines.extend([
                    "",
                    f"{severity.value.upper()} ISSUES:",
                    "─" * 50
                ])
                
                for issue in severity_issues:
                    lines.append(f"• {issue.component}: {issue.message}")
                    if issue.suggestion:
                        lines.append(f"  Suggestion: {issue.suggestion}")
        
        # Accuracy metrics
        lines.extend([
            "",
            "ACCURACY METRICS:",
            "─" * 50
        ])
        
        for metric, value in validation_result.accuracy_metrics.items():
            lines.append(f"{metric}: {value}")
        
        return "\n".join(lines)
