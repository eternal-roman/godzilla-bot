"""End-to-end test for successful trade flow."""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch
from datetime import datetime

from godzillabot.shared.config import Settings
from godzillabot.application.orchestration import TradingCycleOrchestrator, TradingCycleConfig
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal


class TestSuccessfulTradeFlow:
    """Test complete successful trade flow."""
    
    @pytest.fixture
    def settings(self):
        """Create test settings."""
        settings = Settings()
        settings.trading.pairs = ['BTC/USD']
        settings.trading.intervals = ['1h']
        settings.trading.confidence_threshold = 0.7
        settings.trading.query_interval = 10  # Short for testing
        settings.trading.data_fetch_interval = 5
        return settings
    
    @pytest.fixture
    def mock_dependencies(self):
        """Create mock dependencies."""
        return {
            'analyze_market_use_case': AsyncMock(),
            'monitor_positions_use_case': AsyncMock(),
            'command_bus': AsyncMock(),
            'query_bus': AsyncMock(),
            'event_bus': AsyncMock(),
            'ai_service': AsyncMock(),
            'exchange_service': AsyncMock()
        }
    
    @pytest.fixture
    async def orchestrator(self, settings, mock_dependencies):
        """Create orchestrator with mocked dependencies."""
        config = TradingCycleConfig(
            market_data_interval=5,
            ai_decision_interval=10,
            position_monitoring_interval=5,
            max_consecutive_errors=3
        )
        
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies,
            config=config
        )
        
        # Start event bus
        await mock_dependencies['event_bus'].start()
        
        yield orchestrator
        
        # Cleanup
        await orchestrator.stop()
        await mock_dependencies['event_bus'].stop()
    
    @pytest.mark.asyncio
    async def test_successful_buy_trade(self, orchestrator, mock_dependencies):
        """Test successful buy trade execution."""
        # Setup market data fetch
        mock_dependencies['exchange_service'].get_market_data.return_value = {
            'last': 50000,
            'bid': 49900,
            'ask': 50100,
            'volume': 100
        }
        
        # Setup market analysis
        from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
        
        analysis_result = MarketAnalysisResult(
            condition=MarketCondition.BULLISH,
            signal=TechnicalSignal.BUY,
            confidence=0.85,
            analysis="Strong bullish trend",
            technical_indicators={'rsi': 65, 'macd_signal': 'bullish'},
            suggested_entry=Price(50000),
            suggested_stop_loss=Price(48000),
            suggested_take_profit=Price(52000)
        )
        
        mock_dependencies['analyze_market_use_case'].execute.return_value = analysis_result
        
        # Setup portfolio query
        portfolio_mock = Mock()
        portfolio_mock.cash_balance = Money(10000, 'USD')
        portfolio_mock.total_value = Money(50000, 'USD')
        portfolio_mock.positions = []
        
        mock_dependencies['query_bus'].execute.return_value = portfolio_mock
        
        # Setup AI decision
        mock_dependencies['ai_service'].get_trading_decision.return_value = {
            'action': 'BUY',
            'pair': 'BTC/USD',
            'confidence': 0.8,
            'quantity': Quantity(0.1),
            'reasoning': 'Strong technical signals'
        }
        
        # Setup trade execution
        from godzillabot.application.use_cases.execute_trade import (
            TradeExecutionResult,
            ExecutionStatus
        )
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.SUCCESS,
            exchange_order_id='ORDER123',
            executed_price=Price(50000),
            executed_quantity=Quantity(0.1),
            fees=Money(5, 'USD'),
            message="Trade executed successfully"
        )
        
        mock_dependencies['command_bus'].execute.return_value = trade_result
        
        # Setup position monitoring
        mock_dependencies['monitor_positions_use_case'].execute.return_value = []
        
        # Run one trading cycle
        await orchestrator.start()
        
        # Wait for cycle to complete
        await asyncio.sleep(15)  # Enough time for AI decision interval
        
        # Verify flow
        # 1. Market data fetched
        assert mock_dependencies['exchange_service'].get_market_data.called
        
        # 2. Market analyzed
        assert mock_dependencies['analyze_market_use_case'].execute.called
        
        # 3. AI decision requested
        assert mock_dependencies['ai_service'].get_trading_decision.called
        
        # 4. Trade executed
        assert mock_dependencies['command_bus'].execute.called
        trade_command = mock_dependencies['command_bus'].execute.call_args[0][0]
        assert trade_command.pair == TradingPair('BTC', 'USD')
        assert trade_command.quantity == Quantity(0.1)
        assert trade_command.confidence == 0.8
        
        # 5. Positions monitored
        assert mock_dependencies['monitor_positions_use_case'].execute.called
    
    @pytest.mark.asyncio
    async def test_trade_rejected_low_confidence(self, orchestrator, mock_dependencies):
        """Test trade rejection due to low confidence."""
        # Setup market data
        mock_dependencies['exchange_service'].get_market_data.return_value = {
            'last': 50000
        }
        
        # Setup neutral market analysis
        from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
        
        analysis_result = MarketAnalysisResult(
            condition=MarketCondition.NEUTRAL,
            signal=TechnicalSignal.HOLD,
            confidence=0.5,
            analysis="Market consolidating",
            technical_indicators={'rsi': 50}
        )
        
        mock_dependencies['analyze_market_use_case'].execute.return_value = analysis_result
        
        # Setup portfolio
        portfolio_mock = Mock()
        portfolio_mock.cash_balance = Money(10000, 'USD')
        mock_dependencies['query_bus'].execute.return_value = portfolio_mock
        
        # Setup low confidence AI decision
        mock_dependencies['ai_service'].get_trading_decision.return_value = {
            'action': 'BUY',
            'pair': 'BTC/USD',
            'confidence': 0.6,  # Below threshold of 0.7
            'quantity': Quantity(0.1)
        }
        
        # Run cycle
        await orchestrator.start()
        await asyncio.sleep(15)
        
        # Verify AI decision was requested but trade was NOT executed
        assert mock_dependencies['ai_service'].get_trading_decision.called
        assert not mock_dependencies['command_bus'].execute.called
    
    @pytest.mark.asyncio
    async def test_full_trading_cycle_with_profit(self, orchestrator, mock_dependencies):
        """Test full cycle including position monitoring and closing."""
        # Initial buy setup (similar to test_successful_buy_trade)
        mock_dependencies['exchange_service'].get_market_data.return_value = {
            'last': 50000
        }
        
        # Setup successful trade execution
        from godzillabot.application.use_cases.execute_trade import (
            TradeExecutionResult,
            ExecutionStatus
        )
        
        trade_result = TradeExecutionResult(
            status=ExecutionStatus.SUCCESS,
            exchange_order_id='ORDER123',
            executed_price=Price(50000),
            executed_quantity=Quantity(0.1),
            fees=Money(5, 'USD'),
            message="Trade executed successfully"
        )
        
        # After position is opened, simulate price increase
        mock_dependencies['exchange_service'].get_market_data.return_value = {
            'last': 52000  # Price reached take profit
        }
        
        # Setup position monitoring alert
        from godzillabot.application.use_cases.monitor_positions import PositionAlert
        
        alert = PositionAlert(
            alert_type="PROFIT_TARGET_REACHED",
            asset="BTC",
            message="Take profit target reached",
            current_price=Price(52000),
            target_price=Price(52000),
            recommended_action="CLOSE"
        )
        
        mock_dependencies['monitor_positions_use_case'].execute.return_value = [alert]
        
        # Setup close position result
        close_result = Mock(
            success=True,
            exit_price=Price(52000),
            realized_pnl=195  # (52000-50000)*0.1 - 5 fees
        )
        
        # First call returns buy trade result, second returns close result
        mock_dependencies['command_bus'].execute.side_effect = [
            trade_result,  # Buy trade
            close_result   # Close position
        ]
        
        # Run multiple cycles
        await orchestrator.start()
        await asyncio.sleep(20)  # Allow for multiple cycles
        
        # Verify position was closed
        assert mock_dependencies['command_bus'].execute.call_count >= 2
        
        # Check close command was sent
        close_command = None
        for call in mock_dependencies['command_bus'].execute.call_args_list:
            if hasattr(call[0][0], 'asset'):
                close_command = call[0][0]
                break
        
        assert close_command is not None
        assert close_command.asset == 'BTC'
        assert close_command.reason == 'profit_target_reached'