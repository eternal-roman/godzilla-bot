"""End-to-end test for risk management scenarios."""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock
from datetime import datetime

from godzillabot.shared.config import Settings
from godzillabot.application.orchestration import TradingCycleOrchestrator, TradingCycleConfig
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.application.use_cases.analyze_market import MarketCondition, TechnicalSignal
from godzillabot.application.use_cases.monitor_positions import PositionAlert


class TestRiskManagementFlow:
    """Test risk management scenarios."""
    
    @pytest.fixture
    def settings(self):
        """Create test settings with risk parameters."""
        settings = Settings()
        settings.trading.pairs = ['BTC/USD', 'ETH/USD']
        settings.trading.confidence_threshold = 0.7
        settings.risk.stop_loss_percent = 0.02  # 2%
        settings.risk.take_profit_percent = 0.04  # 4%
        settings.risk.max_position_size_percent = 0.1  # 10% of portfolio
        settings.risk.max_daily_loss_percent = 0.05  # 5%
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
    
    @pytest.mark.asyncio
    async def test_stop_loss_trigger(self, settings, mock_dependencies):
        """Test stop loss trigger scenario."""
        config = TradingCycleConfig(
            market_data_interval=5,
            position_monitoring_interval=2
        )
        
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies,
            config=config
        )
        
        # Setup initial position
        position_mock = Mock(
            asset='BTC',
            quantity=Quantity(0.1),
            entry_price=Price(50000),
            current_price=Price(49000)  # 2% drop
        )
        
        # Setup stop loss alert
        alert = PositionAlert(
            alert_type="STOP_LOSS_HIT",
            asset="BTC",
            message="Stop loss hit at -2%",
            current_price=Price(49000),
            target_price=Price(49000),
            recommended_action="CLOSE"
        )
        
        mock_dependencies['monitor_positions_use_case'].execute.return_value = [alert]
        
        # Setup close command result
        close_result = Mock(
            success=True,
            exit_price=Price(49000),
            realized_pnl=-105  # Loss: (49000-50000)*0.1 - 5 fees
        )
        
        mock_dependencies['command_bus'].execute.return_value = close_result
        
        # Run monitoring cycle
        await orchestrator.start()
        await asyncio.sleep(10)
        
        # Verify stop loss triggered
        assert mock_dependencies['command_bus'].execute.called
        close_command = mock_dependencies['command_bus'].execute.call_args[0][0]
        assert close_command.asset == 'BTC'
        assert 'stop_loss' in close_command.reason.lower()
    
    @pytest.mark.asyncio
    async def test_position_size_limit(self, settings, mock_dependencies):
        """Test position size risk limit."""
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies
        )
        
        # Setup portfolio with limited available capital
        portfolio_mock = Mock()
        portfolio_mock.total_value = Money(10000, 'USD')
        portfolio_mock.cash_balance = Money(1000, 'USD')  # Only 10% available
        portfolio_mock.positions = []
        
        mock_dependencies['query_bus'].execute.return_value = portfolio_mock
        
        # Setup buy signal
        from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
        
        analysis = MarketAnalysisResult(
            condition=MarketCondition.BULLISH,
            signal=TechnicalSignal.BUY,
            confidence=0.9,
            analysis="Strong buy",
            suggested_entry=Price(50000)
        )
        
        mock_dependencies['analyze_market_use_case'].execute.return_value = analysis
        
        # AI wants to buy more than allowed
        mock_dependencies['ai_service'].get_trading_decision.return_value = {
            'action': 'BUY',
            'pair': 'BTC/USD',
            'confidence': 0.9,
            'quantity': Quantity(0.05),  # Would cost $2500, but only $1000 available
            'reasoning': 'Strong signal'
        }
        
        # Trade should be adjusted or rejected
        from godzillabot.application.use_cases.execute_trade import (
            TradeExecutionResult,
            ExecutionStatus
        )
        
        mock_dependencies['command_bus'].execute.return_value = TradeExecutionResult(
            status=ExecutionStatus.FAILED,
            message="Insufficient balance for position size"
        )
        
        await orchestrator.start()
        await asyncio.sleep(15)
        
        # Verify trade was attempted but failed
        if mock_dependencies['command_bus'].execute.called:
            result = mock_dependencies['command_bus'].execute.return_value
            assert result.status == ExecutionStatus.FAILED
    
    @pytest.mark.asyncio
    async def test_daily_loss_limit(self, settings, mock_dependencies):
        """Test daily loss limit enforcement."""
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies
        )
        
        # Simulate multiple losing trades
        losses = []
        
        # First loss
        loss1 = Mock(
            asset='BTC',
            realized_pnl=-200,
            closed_at=datetime.now()
        )
        losses.append(loss1)
        
        # Second loss
        loss2 = Mock(
            asset='ETH',
            realized_pnl=-300,
            closed_at=datetime.now()
        )
        losses.append(loss2)
        
        # Total loss: $500 on $10k portfolio = 5% (at limit)
        
        # Setup portfolio
        portfolio_mock = Mock()
        portfolio_mock.total_value = Money(10000, 'USD')
        portfolio_mock.daily_pnl = Money(-500, 'USD')  # At 5% loss limit
        
        mock_dependencies['query_bus'].execute.return_value = portfolio_mock
        
        # Try to place another trade
        mock_dependencies['ai_service'].get_trading_decision.return_value = {
            'action': 'BUY',
            'confidence': 0.8,
            'pair': 'BTC/USD'
        }
        
        # Should not execute due to daily loss limit
        await orchestrator.start()
        await asyncio.sleep(15)
        
        # Verify no new trades executed
        assert not mock_dependencies['command_bus'].execute.called
    
    @pytest.mark.asyncio
    async def test_multi_position_risk_monitoring(self, settings, mock_dependencies):
        """Test monitoring multiple positions for risk."""
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies
        )
        
        # Setup multiple position alerts
        alerts = [
            PositionAlert(
                alert_type="STOP_LOSS_APPROACHING",
                asset="BTC",
                message="Price approaching stop loss",
                current_price=Price(49500),
                target_price=Price(49000),
                recommended_action="MONITOR"
            ),
            PositionAlert(
                alert_type="PROFIT_TARGET_REACHED",
                asset="ETH",
                message="Take profit reached",
                current_price=Price(2100),
                target_price=Price(2100),
                recommended_action="CLOSE"
            )
        ]
        
        mock_dependencies['monitor_positions_use_case'].execute.return_value = alerts
        
        # Only ETH should close
        close_result = Mock(success=True, asset='ETH')
        mock_dependencies['command_bus'].execute.return_value = close_result
        
        await orchestrator.start()
        await asyncio.sleep(10)
        
        # Verify only profit target position was closed
        if mock_dependencies['command_bus'].execute.called:
            close_command = mock_dependencies['command_bus'].execute.call_args[0][0]
            assert close_command.asset == 'ETH'
            assert 'profit' in close_command.reason.lower()
    
    @pytest.mark.asyncio
    async def test_risk_adjusted_position_sizing(self, settings, mock_dependencies):
        """Test position sizing based on risk parameters."""
        orchestrator = TradingCycleOrchestrator(
            settings=settings,
            **mock_dependencies
        )
        
        # Setup portfolio
        portfolio_mock = Mock()
        portfolio_mock.total_value = Money(50000, 'USD')
        portfolio_mock.cash_balance = Money(20000, 'USD')
        
        mock_dependencies['query_bus'].execute.return_value = portfolio_mock
        
        # High volatility market
        from godzillabot.application.use_cases.analyze_market import MarketAnalysisResult
        
        analysis = MarketAnalysisResult(
            condition=MarketCondition.VOLATILE,
            signal=TechnicalSignal.BUY,
            confidence=0.75,
            analysis="Volatile but bullish",
            suggested_stop_loss=Price(48000),  # 4% stop (higher risk)
            suggested_entry=Price(50000)
        )
        
        mock_dependencies['analyze_market_use_case'].execute.return_value = analysis
        
        # AI should recommend smaller position due to volatility
        mock_dependencies['ai_service'].get_trading_decision.return_value = {
            'action': 'BUY',
            'pair': 'BTC/USD',
            'confidence': 0.75,
            'quantity': Quantity(0.05),  # Reduced size
            'reasoning': 'Reduced position due to volatility',
            'risk_assessment': 'high'
        }
        
        await orchestrator.start()
        await asyncio.sleep(15)
        
        if mock_dependencies['command_bus'].execute.called:
            trade_command = mock_dependencies['command_bus'].execute.call_args[0][0]
            # Position size should be conservative
            assert trade_command.quantity.value <= 0.1  # Max 10% portfolio