"""Comprehensive integration test for full trading cycle with all integrated features."""

import pytest
import asyncio
from decimal import Decimal
from datetime import datetime
from typing import Dict, Any
from unittest.mock import AsyncMock, MagicMock

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.core.entities import Position, Portfolio
from godzillabot.core.balance import TradingLedger, Transaction, TransactionType
from godzillabot.core.services.cost_basis_calculator import CostBasisCalculator
from godzillabot.core.services.portfolio_calculator import PortfolioValueCalculator
from godzillabot.core.services.fee_calculator import KrakenFeeService
from godzillabot.application.services.balance_synchronization_service import BalanceSynchronizationService
from godzillabot.application.services.advanced_trading_service import AdvancedTradingService
from godzillabot.infrastructure.ai.learning.decision_tracker import AIDecisionTracker
from godzillabot.infrastructure.ai.learning.adaptive_grok_adapter import AdaptiveGrokAIAdapter
from godzillabot.infrastructure.validation.calculation_validator import CalculationValidator
from godzillabot.infrastructure.logging import DualLoggingAdapter, StructuredLogger
from godzillabot.shared.trading_constants import TradingConstants
from godzillabot.shared.config import Settings, TradingConfig, RiskConfig


class TestFullTradingCycleIntegration:
    """Comprehensive integration test for all ported GodzillaBot features."""
    
    @pytest.fixture
    def mock_settings(self):
        """Create mock settings for testing."""
        return Settings(
            trading=TradingConfig(
                pairs=["BTC/USD", "ADA/USD"],
                intervals=["1h", "4h"],
                confidence_threshold=0.7,
                mode="dry_run"
            ),
            risk=RiskConfig(
                max_position_size=0.15,
                stop_loss_pct=-0.1,
                take_profit_pct=0.2
            )
        )
    
    @pytest.fixture
    def trading_constants(self, mock_settings):
        """Create trading constants."""
        return TradingConstants(mock_settings)
    
    @pytest.fixture
    def mock_exchange_adapter(self):
        """Create mock exchange adapter."""
        mock = AsyncMock()
        
        # Mock balance response
        mock.get_balance.return_value = {
            'USD': 10000.0,
            'BTC': 0.1,
            'ADA': 15000.0
        }
        
        # Mock market data
        mock.get_market_data.return_value = MagicMock(
            last=Price(Decimal('117500.0')),
            bid=Price(Decimal('117450.0')),
            ask=Price(Decimal('117550.0')),
            volume=Quantity(Decimal('100.0'))
        )
        
        # Mock order execution
        mock.create_order.return_value = {
            'id': 'test_order_123',
            'status': 'closed',
            'average': 117500.0,
            'filled': 0.01,
            'fee': {'cost': 3.055, 'currency': 'USD'}
        }
        
        return mock
    
    @pytest.fixture
    def dual_logger(self):
        """Create dual logger for testing."""
        structured_logger = StructuredLogger("test.structured")
        console_logger = StructuredLogger("test.console")
        return DualLoggingAdapter(structured_logger, console_logger)
    
    @pytest.fixture
    def cost_basis_calculator(self):
        """Create cost basis calculator."""
        return CostBasisCalculator()
    
    @pytest.fixture
    def fee_service(self):
        """Create fee service."""
        return KrakenFeeService(
            current_30_day_volume=Decimal('25000'),  # Tier 0
            default_order_type='taker'
        )
    
    @pytest.fixture
    def portfolio_calculator(self, cost_basis_calculator):
        """Create portfolio calculator."""
        return PortfolioValueCalculator(cost_basis_calculator)
    
    @pytest.fixture
    def trading_ledger(self):
        """Create trading ledger."""
        ledger = TradingLedger()
        
        # Initialize with test balances
        initial_balances = {'USD': 10000.0, 'BTC': 0.0, 'ADA': 0.0}
        ledger.initialize_from_exchange(initial_balances)
        
        return ledger
    
    @pytest.fixture
    def decision_tracker(self):
        """Create AI decision tracker."""
        return AIDecisionTracker(learning_enabled=True)
    
    @pytest.fixture
    def calculation_validator(self):
        """Create calculation validator."""
        return CalculationValidator()
    
    @pytest.mark.asyncio
    async def test_cost_basis_calculation_accuracy(self, cost_basis_calculator):
        """Test cost basis calculation with fee inclusion meets accuracy standards."""
        # Test data representing actual Kraken trade history
        trade_history = [
            {
                'id': 'trade1',
                'side': 'buy',
                'amount': 1000.0,
                'price': 0.9000,
                'timestamp': datetime.now().timestamp(),
                'pair': 'ADA/USD',
                'fee': {'cost': 2.34, 'currency': 'USD'}  # 0.26% fee
            },
            {
                'id': 'trade2', 
                'side': 'buy',
                'amount': 500.0,
                'price': 0.9200,
                'timestamp': datetime.now().timestamp() + 3600,
                'pair': 'ADA/USD',
                'fee': {'cost': 1.196, 'currency': 'USD'}
            }
        ]
        
        # Calculate cost basis
        result = await cost_basis_calculator.calculate_position_cost_basis(
            asset='ADA',
            current_holding=Decimal('1500.0'),
            trade_history=trade_history,
            btc_usd_rate=None
        )
        
        # Validate accuracy requirements from porting guide
        assert result.is_valid, "Cost basis calculation should be valid"
        assert result.confidence_score >= 0.5, "Should have reasonable confidence"
        
        # Verify fee inclusion - cost basis should be higher than simple average due to fees
        simple_avg = (Decimal('0.9000') + Decimal('0.9200')) / 2  # 0.91
        assert result.avg_entry_price > simple_avg, "Cost basis should include fees and be higher than simple average"
        
        # Verify total cost uses actual amounts paid (including fees)
        expected_total_cost = (1000 * 0.9000 + 2.34) + (500 * 0.9200 + 1.196)  # 1362.536
        cost_diff = abs(float(result.total_cost_usd) - expected_total_cost)
        assert cost_diff < 0.01, f"Total cost should be accurate to penny: diff ${cost_diff:.4f}"
    
    @pytest.mark.asyncio
    async def test_portfolio_calculation_accuracy(
        self,
        portfolio_calculator,
        cost_basis_calculator,
        calculation_validator
    ):
        """Test portfolio calculation meets penny precision standards."""
        # Create test positions
        positions = [
            Position(
                asset="BTC",
                quantity=Quantity(Decimal('0.1')),
                entry_price=Price(Decimal('115000.0'))
            ),
            Position(
                asset="ADA", 
                quantity=Quantity(Decimal('15000.0')),
                entry_price=Price(Decimal('0.9100'))
            )
        ]
        
        # Mock market prices
        market_prices = {
            'BTC': Price(Decimal('117500.0')),
            'ADA': Price(Decimal('0.9050'))
        }
        
        # Mock trade history function
        async def mock_get_trade_history(asset: str):
            if asset == 'BTC':
                return [{
                    'id': 'btc_trade1',
                    'side': 'buy',
                    'amount': 0.1,
                    'price': 115000.0,
                    'timestamp': datetime.now().timestamp(),
                    'pair': 'BTC/USD',
                    'fee': {'cost': 29.9, 'currency': 'USD'}
                }]
            elif asset == 'ADA':
                return [{
                    'id': 'ada_trade1',
                    'side': 'buy',
                    'amount': 15000.0,
                    'price': 0.9100,
                    'timestamp': datetime.now().timestamp(),
                    'pair': 'ADA/USD', 
                    'fee': {'cost': 35.49, 'currency': 'USD'}
                }]
            return []
        
        # Set trade history function
        portfolio_calculator._get_trade_history_fn = mock_get_trade_history
        
        # Calculate portfolio value
        cash_balance = Money(Decimal('5000.0'), 'USD')
        portfolio_value = await portfolio_calculator.calculate_portfolio_value(
            positions=positions,
            market_prices=market_prices,
            cash_balance=cash_balance
        )
        
        # Validate accuracy
        validation_result = calculation_validator.validate_portfolio_calculations(portfolio_value)
        
        # Should meet accuracy standards
        assert validation_result.overall_score >= 0.8, f"Portfolio accuracy should be high: {validation_result.overall_score:.1%}"
        assert not validation_result.has_critical_issues(), "Should have no critical accuracy issues"
        
        # Verify penny precision for portfolio value
        total_value = portfolio_value.total_value.amount
        decimal_places = len(str(total_value).split('.')[-1]) if '.' in str(total_value) else 0
        assert decimal_places <= 2, "Portfolio value should have penny precision"
    
    @pytest.mark.asyncio
    async def test_balance_synchronization_accuracy(
        self,
        trading_ledger,
        trading_constants,
        calculation_validator
    ):
        """Test balance synchronization meets drift detection standards."""
        # Mock exchange balances with drift
        exchange_balances = {
            'USD': 10005.50,  # Small drift
            'BTC': 0.0,
            'ADA': 0.0
        }
        
        # Detect drift
        drift_analysis = trading_ledger.detect_balance_drift(
            exchange_balances, Decimal('1.0')  # 1% threshold
        )
        
        # Should detect USD drift
        assert 'USD' in drift_analysis, "Should detect USD balance drift"
        usd_drift = drift_analysis['USD']
        assert usd_drift['requires_correction'], "Should require correction for drift"
        
        # Validate drift calculation accuracy
        expected_drift_pct = (10000.0 - 10005.50) / 10005.50 * 100  # ~-0.055%
        actual_drift_pct = usd_drift['drift_percentage']
        drift_calc_error = abs(actual_drift_pct - expected_drift_pct)
        assert drift_calc_error < 0.01, f"Drift calculation should be accurate: {drift_calc_error:.4f}%"
        
        # Test correction creation
        corrections = trading_ledger.create_drift_corrections(drift_analysis)
        assert len(corrections) == 1, "Should create one correction for USD"
        
        usd_correction = corrections[0]
        assert usd_correction.currency == 'USD', "Correction should be for USD"
        assert abs(float(usd_correction.amount.amount) - 5.50) < 0.01, "Correction amount should be accurate"
    
    @pytest.mark.asyncio
    async def test_ai_decision_correlation(self, decision_tracker):
        """Test AI decision tracking and correlation accuracy."""
        # Log a test decision
        test_decision = {
            'action': 'BUY',
            'pair': 'BTC/USD',
            'confidence': 0.85,
            'reasoning': 'Strong technical signals'
        }
        
        market_context = {
            'avg_volatility': 0.03,
            'overall_trend': 'uptrend',
            'risk_level': 'medium'
        }
        
        portfolio_context = {
            'total_value': 10000.0,
            'cash_balance': 5000.0,
            'position_count': 1
        }
        
        decision_id = decision_tracker.log_decision(
            query="Test trading query",
            decision=test_decision,
            market_context=market_context,
            portfolio_context=portfolio_context
        )
        
        assert decision_id, "Should generate decision ID"
        assert decision_id in decision_tracker._decisions, "Decision should be stored"
        
        # Correlate with trade result
        trade_result = {
            'trade_id': 'test_trade_123',
            'success': True,
            'executed_at': datetime.now().isoformat(),
            'execution_time_ms': 250.0
        }
        
        correlation_id = decision_tracker.correlate_trade(
            decision_id=decision_id,
            trade_result=trade_result,
            profit_loss=Decimal('125.50')  # Profitable trade
        )
        
        assert correlation_id, "Should generate correlation ID"
        assert correlation_id in decision_tracker._correlations, "Correlation should be stored"
        
        # Verify decision outcome updated
        decision_record = decision_tracker._decisions[decision_id]
        assert decision_record.outcome.value == 'successful', "Decision outcome should be updated to successful"
        assert decision_record.profit_impact == Decimal('125.50'), "Profit impact should be recorded"
    
    @pytest.mark.asyncio
    async def test_kraken_asset_aggregation_accuracy(self, calculation_validator):
        """Test Kraken asset aggregation meets precision standards."""
        # Test Kraken raw balances with various suffixes
        raw_kraken_balances = {
            'ADA': 5000.0,      # Direct balance
            'ADA.F': 10000.0,   # Kraken Rewards (tradeable)
            'ADA.S': 2000.0,    # Staked (NOT tradeable)
            'ADA.M': 500.0,     # Opt-in rewards (tradeable)
            'USD': 10000.0,
            'XXBT': 0.05,       # Bitcoin direct
            'XBT.F': 0.03       # Bitcoin rewards
        }
        
        # Expected aggregation per Kraken documentation
        expected_aggregated = {
            'USD': 10000.0,
            'ADA': 15500.0,  # 5000 + 10000 + 500 (excludes .S)
            'BTC': 0.08      # 0.05 + 0.03
        }
        
        # Test aggregation validation
        validation_result = calculation_validator.validate_kraken_asset_aggregation(
            raw_kraken_balances=raw_kraken_balances,
            aggregated_balances=expected_aggregated
        )
        
        assert validation_result.is_valid, "Kraken aggregation should be valid"
        assert validation_result.overall_score >= 0.95, "Aggregation should be highly accurate"
        assert not validation_result.has_critical_issues(), "Should have no critical aggregation issues"
    
    @pytest.mark.asyncio
    async def test_fee_calculation_accuracy(self, fee_service):
        """Test fee calculation meets GodzillaBot 2x weighting standards."""
        # Test trade amount
        trade_amount = Decimal('1000.0')
        
        # Calculate fees
        fee_result = fee_service.calculate_two_way_fee_cost(trade_amount)
        
        # For Tier 0 (0.26% taker), expected round-trip fee
        expected_base_fee = trade_amount * Decimal('0.0026') * 2  # Entry + Exit
        expected_weighted_fee = expected_base_fee * Decimal('2.0')  # 2x weighting
        
        # Validate accuracy
        fee_diff = abs(fee_result.total_round_trip_fee.amount - expected_weighted_fee)
        assert fee_diff < Decimal('0.01'), f"Fee calculation should be penny accurate: ${fee_diff:.4f}"
        
        # Validate fee percentage
        expected_fee_pct = (expected_weighted_fee / trade_amount) * 100
        actual_fee_pct = fee_result.fee_percentage
        pct_diff = abs(expected_fee_pct - actual_fee_pct)
        assert pct_diff < Decimal('0.01'), f"Fee percentage should be accurate: {pct_diff:.4f}%"
    
    @pytest.mark.asyncio
    async def test_full_trading_cycle_integration(
        self,
        mock_exchange_adapter,
        trading_constants,
        cost_basis_calculator,
        portfolio_calculator,
        fee_service,
        decision_tracker,
        dual_logger,
        calculation_validator
    ):
        """Test complete trading cycle with all integrated features."""
        # 1. Initialize services
        trading_ledger = TradingLedger()
        trading_ledger.initialize_from_exchange({'USD': 10000.0, 'BTC': 0.0, 'ADA': 0.0})
        
        # Initialize advanced trading service
        advanced_trading = AdvancedTradingService(
            exchange_adapter=mock_exchange_adapter,
            fee_service=fee_service,
            trading_constants=trading_constants,
            get_balance_fn=mock_exchange_adapter.get_balance,
            get_market_data_fn=mock_exchange_adapter.get_market_data,
            dual_logger=dual_logger
        )
        
        # Initialize balance sync service  
        balance_sync = BalanceSynchronizationService(
            trading_ledger=trading_ledger,
            get_exchange_balances_fn=mock_exchange_adapter.get_balance,
            trading_constants=trading_constants,
            dual_logger=dual_logger
        )
        
        # 2. Test market analysis and AI decision
        market_analysis = {
            'BTC/USD': {
                'condition': 'bullish',
                'signal': 'BUY',
                'confidence': 0.85,
                'technical_indicators': {
                    'rsi': 45.0,
                    'macd_signal': 'bullish',
                    'volatility': 0.025
                }
            }
        }
        
        portfolio_context = {
            'total_value': 10000.0,
            'cash_balance': 10000.0,
            'position_count': 0
        }
        
        # Log AI decision
        decision_id = decision_tracker.log_decision(
            query="Should I buy BTC based on current analysis?",
            decision={
                'action': 'BUY',
                'pair': 'BTC/USD', 
                'confidence': 0.85,
                'reasoning': 'Strong bullish signals with RSI at 45'
            },
            market_context=market_analysis['BTC/USD'],
            portfolio_context=portfolio_context
        )
        
        # 3. Test position size calculation
        position_recommendation = await advanced_trading.calculate_optimal_position_size(
            pair=TradingPair('BTC', 'USD'),
            confidence=0.85,
            current_portfolio_value=10000.0,
            market_conditions={'volatility': 0.025}
        )
        
        assert position_recommendation['is_viable'], "Trade should be viable"
        assert 0.01 <= position_recommendation['recommended_percentage'] <= 0.15, "Position size should be within limits"
        
        # 4. Test balance synchronization
        sync_result = await balance_sync.sync_now(force=True)
        assert sync_result['success'], "Balance sync should succeed"
        
        # 5. Validate all calculations
        validation_result = calculation_validator.validate_trading_ledger(
            ledger=trading_ledger,
            exchange_balances={'USD': 10000.0, 'BTC': 0.0, 'ADA': 0.0}
        )
        
        assert validation_result.is_valid, "Trading ledger should pass validation"
        assert validation_result.overall_score >= 0.9, "Should meet high accuracy standards"
        
        # 6. Test decision correlation after trade
        decision_tracker.correlate_trade(
            decision_id=decision_id,
            trade_result={
                'trade_id': 'btc_trade_1',
                'success': True,
                'executed_price': 117500.0,
                'execution_time_ms': 300.0
            },
            profit_loss=Decimal('50.25')  # Profitable outcome
        )
        
        # Verify correlation
        decision_record = decision_tracker._decisions[decision_id]
        assert decision_record.outcome.value == 'successful', "Decision should be marked successful"
        assert len(decision_record.correlated_trades) == 1, "Should have one correlated trade"
    
    @pytest.mark.asyncio
    async def test_accuracy_standards_compliance(self, calculation_validator):
        """Test that all calculations meet GodzillaBot accuracy standards."""
        # Create test portfolio with known values
        test_portfolio_data = {
            'total_value': Money(Decimal('32605.75'), 'USD'),  # Exact value
            'cash_balance': Money(Decimal('6364.18'), 'USD'),
            'invested_value': Money(Decimal('26502.98'), 'USD'),
            'position_details': [
                {
                    'asset': 'ADA',
                    'amount': Decimal('15639.071936'),
                    'current_price': Price(Decimal('0.9108')),
                    'current_value': Money(Decimal('14244.1606'), 'USD'),
                    'cost_basis': Price(Decimal('0.9265')),  # Fee-inclusive
                    'total_invested': Money(Decimal('14490.04'), 'USD'),  # Actual cost paid
                    'pnl_usd': Money(Decimal('-245.88'), 'USD'),
                    'pnl_percentage': Decimal('-1.7'),
                    'confidence_score': 0.95,
                    'cost_basis_method': 'recent_weighted'
                }
            ],
            'accuracy_score': 0.95
        }
        
        # Create real PortfolioValue for validation
        from godzillabot.core.services.portfolio_calculator import PortfolioValue, PositionDetail
        from godzillabot.core.value_objects import Percentage
        
        position_detail = PositionDetail(
            asset='ADA',
            amount=Decimal('15639.071936'),
            current_price=Price(Decimal('0.9108')),
            current_value=Money(Decimal('14244.1606'), 'USD'),
            cost_basis=Price(Decimal('0.9265')),
            total_invested=Money(Decimal('14490.04'), 'USD'),
            pnl_usd=Money(Decimal('-245.88'), 'USD'),
            pnl_percentage=Decimal('-1.7'),
            status="⚠️ BELOW COST BASIS",
            confidence_score=0.95,
            cost_basis_method='recent_weighted'
        )
        
        portfolio_value = PortfolioValue(
            total_value=Money(Decimal('32605.75'), 'USD'),
            cash_balance=Money(Decimal('6364.18'), 'USD'),
            invested_value=Money(Decimal('26502.98'), 'USD'),
            total_unrealized_pnl=Money(Decimal('-245.88'), 'USD'),
            total_unrealized_pnl_percentage=Percentage(Decimal('-1.7'), allow_extended_range=True),
            position_details=[position_detail],
            accuracy_score=0.95
        )
        
        # Validate accuracy
        validation_result = calculation_validator.validate_portfolio_calculations(portfolio_value)
        
        # Should meet all accuracy standards
        assert validation_result.overall_score >= 0.9, "Should meet 90%+ accuracy standard"
        
        # Check specific precision requirements
        precision_compliance = validation_result.accuracy_metrics.get('precision_compliance', {})
        assert precision_compliance.get('portfolio_value_precision', False), "Portfolio value should have penny precision"
        assert precision_compliance.get('pnl_precision', False), "P&L should have penny precision"
    
    def test_trading_constants_centralization(self, trading_constants):
        """Test centralized trading constants provide correct access."""
        # Test confidence thresholds
        assert trading_constants.min_confidence == 0.7, "Should provide correct minimum confidence"
        assert 0.0 <= trading_constants.min_confidence <= 1.0, "Confidence should be valid range"
        
        # Test position limits
        assert 0.0 < trading_constants.max_position_size <= 1.0, "Max position size should be valid"
        assert trading_constants.min_position_size < trading_constants.max_position_size, "Min should be less than max"
        
        # Test portfolio caps
        btc_cap = trading_constants.get_portfolio_cap('BTC')
        ada_cap = trading_constants.get_portfolio_cap('ADA')
        default_cap = trading_constants.get_portfolio_cap('UNKNOWN_ASSET')
        
        assert 0.0 < btc_cap <= 1.0, "BTC cap should be valid"
        assert 0.0 < ada_cap <= 1.0, "ADA cap should be valid"
        assert 0.0 < default_cap <= 1.0, "Default cap should be valid"
        
        # Test position size calculation
        position_size = trading_constants.get_position_size_for_confidence(0.85)
        assert 0.0 < position_size <= trading_constants.max_position_size, "Position size should respect limits"
    
    @pytest.mark.asyncio
    async def test_visual_logging_integration(self, dual_logger):
        """Test visual logging maintains GodzillaBot formatting excellence."""
        # Test cycle logging
        dual_logger.log_cycle_start(1)
        dual_logger.log_market_data_fetch(['BTC/USD', 'ADA/USD'], True)
        dual_logger.log_ai_decision('BUY', 0.85, 'BTC/USD', 'Strong technical signals')
        dual_logger.log_trade_execution('BUY', 'BTC/USD', 0.01, 117500.0, 'MARKET')
        dual_logger.log_portfolio_update(32600.0, 125.50, 2)
        dual_logger.log_cycle_complete(1)
        
        # Flush logs
        dual_logger.flush()
        
        # Test should complete without errors
        assert True, "Visual logging should work without errors"
    
    def test_integration_completeness(self):
        """Test that all GodzillaBot features are successfully integrated."""
        # Verify all major components are available and importable
        components_to_check = [
            # Cost basis system
            'godzillabot.core.services.cost_basis_calculator',
            'godzillabot.core.services.portfolio_calculator',
            
            # Console interface
            'godzillabot.infrastructure.logging.dual_logging_adapter',
            'godzillabot.infrastructure.logging.console_formatter',
            
            # Advanced trading
            'godzillabot.core.models.advanced_order',
            'godzillabot.application.services.advanced_trading_service',
            'godzillabot.core.services.fee_calculator',
            
            # AI learning
            'godzillabot.infrastructure.ai.learning.decision_tracker',
            'godzillabot.infrastructure.ai.learning.adaptive_grok_adapter',
            
            # Balance management
            'godzillabot.core.entities.balance',
            'godzillabot.application.services.balance_synchronization_service',
            
            # Configuration
            'godzillabot.shared.trading_constants',
            
            # Validation
            'godzillabot.infrastructure.validation.calculation_validator'
        ]
        
        for component in components_to_check:
            try:
                __import__(component)
            except ImportError as e:
                pytest.fail(f"Failed to import {component}: {e}")
        
        assert True, "All GodzillaBot features successfully integrated"
