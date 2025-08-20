"""Unit tests for trading cycle orchestrator."""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, MagicMock
from datetime import datetime, timedelta

from godzillabot.application.orchestration import (
    TradingState,
    TradingStateMachine,
    TradingCycleOrchestrator,
    TradingCycleConfig
)
from godzillabot.shared.config import Settings
from godzillabot.core.value_objects import TradingPair, Quantity, Price, ConfidenceScore
from godzillabot.application.use_cases.analyze_market import (
    AnalyzeMarketUseCase,
    MarketAnalysisResult,
    MarketCondition,
    TechnicalSignal
)


class TestTradingStateMachine:
    """Test trading state machine."""
    
    def test_initial_state(self):
        """Test initial state is IDLE."""
        sm = TradingStateMachine()
        assert sm.current_state == TradingState.IDLE
        assert len(sm.state_history) == 1
    
    def test_valid_transition(self):
        """Test valid state transition."""
        sm = TradingStateMachine()
        
        # IDLE -> FETCHING_MARKET_DATA is valid
        success = sm.transition_to(
            TradingState.FETCHING_MARKET_DATA,
            reason="Test transition"
        )
        
        assert success is True
        assert sm.current_state == TradingState.FETCHING_MARKET_DATA
        assert len(sm.state_history) == 2
    
    def test_invalid_transition(self):
        """Test invalid state transition."""
        sm = TradingStateMachine()
        
        # IDLE -> EXECUTING_TRADE is not valid
        success = sm.transition_to(
            TradingState.EXECUTING_TRADE,
            reason="Invalid transition"
        )
        
        assert success is False
        assert sm.current_state == TradingState.IDLE
        assert len(sm.state_history) == 1
    
    def test_transition_history(self):
        """Test state transition history."""
        sm = TradingStateMachine()
        
        # Make several transitions
        sm.transition_to(TradingState.FETCHING_MARKET_DATA, "Fetch")
        sm.transition_to(TradingState.ANALYZING_MARKET, "Analyze")
        sm.transition_to(TradingState.IDLE, "Complete")
        
        history = sm.state_history
        assert len(history) == 4  # Initial + 3 transitions
        
        # Check last transition
        last = history[-1]
        assert last.from_state == TradingState.ANALYZING_MARKET
        assert last.to_state == TradingState.IDLE
        assert last.reason == "Complete"
    
    def test_terminal_state(self):
        """Test terminal state detection."""
        sm = TradingStateMachine()
        
        assert sm.is_terminal() is False
        
        # Transition to error then shutdown
        sm.transition_to(TradingState.ERROR, "Error occurred")
        sm.transition_to(TradingState.SHUTDOWN, "Shutting down")
        
        assert sm.is_terminal() is True
        
        # Cannot transition from shutdown
        assert sm.get_allowed_transitions() == []
    
    def test_reset(self):
        """Test state machine reset."""
        sm = TradingStateMachine()
        
        # Move to different state
        sm.transition_to(TradingState.FETCHING_MARKET_DATA, "Fetch")
        sm.transition_to(TradingState.ERROR, "Error")
        
        # Reset
        sm.reset()
        
        assert sm.current_state == TradingState.IDLE
        assert "reset" in sm.state_history[-1].reason


class TestTradingCycleOrchestrator:
    """Test trading cycle orchestrator."""
    
    @pytest.fixture
    def settings(self):
        """Create test settings."""
        settings = Settings()
        settings.trading.pairs = ["BTC/USD", "ETH/USD"]
        settings.trading.intervals = ["1h", "4h"]
        settings.trading.confidence_threshold = 0.7
        return settings
    
    @pytest.fixture
    def mocks(self):
        """Create mock dependencies."""
        return {
            'analyze_market': Mock(spec=AnalyzeMarketUseCase),
            'monitor_positions': Mock(),
            'command_bus': Mock(),
            'query_bus': Mock(),
            'event_bus': AsyncMock(),
            'ai_service': Mock(),
            'exchange_service': Mock()
        }
    
    @pytest.fixture
    def orchestrator(self, settings, mocks):
        """Create orchestrator instance."""
        config = TradingCycleConfig(
            market_data_interval=10,  # Short intervals for testing
            ai_decision_interval=30,
            position_monitoring_interval=5
        )
        
        return TradingCycleOrchestrator(
            settings=settings,
            analyze_market_use_case=mocks['analyze_market'],
            monitor_positions_use_case=mocks['monitor_positions'],
            command_bus=mocks['command_bus'],
            query_bus=mocks['query_bus'],
            event_bus=mocks['event_bus'],
            ai_service=mocks['ai_service'],
            exchange_service=mocks['exchange_service'],
            config=config
        )
    
    async def test_start_stop(self, orchestrator):
        """Test starting and stopping orchestrator."""
        # Start
        await orchestrator.start()
        assert orchestrator._running is True
        assert orchestrator._cycle_task is not None
        
        # Stop
        await orchestrator.stop()
        assert orchestrator._running is False
        assert orchestrator._state_machine.current_state == TradingState.SHUTDOWN
    
    async def test_market_data_fetch(self, orchestrator, mocks):
        """Test market data fetching."""
        # Setup mock
        mocks['exchange_service'].get_market_data = AsyncMock(
            return_value={'last': 50000, 'bid': 49900, 'ask': 50100}
        )
        
        # Execute fetch
        await orchestrator._fetch_market_data()
        
        # Verify calls
        assert mocks['exchange_service'].get_market_data.call_count == 2  # 2 pairs
        assert orchestrator._context.last_market_fetch is not None
    
    async def test_market_analysis(self, orchestrator, mocks):
        """Test market analysis."""
        # Setup context
        orchestrator._context.last_market_fetch = datetime.now()
        
        # Setup mock
        analysis_result = MarketAnalysisResult(
            condition=MarketCondition.BULLISH,
            signal=TechnicalSignal.BUY,
            confidence=0.85,
            analysis="Test analysis",
            technical_indicators={'rsi': 65, 'macd_signal': 'bullish'},
            suggested_entry=Price(50000),
            suggested_stop_loss=Price(48000),
            suggested_take_profit=Price(52000)
        )
        
        mocks['analyze_market'].execute = AsyncMock(return_value=analysis_result)
        
        # Execute analysis
        await orchestrator._analyze_markets()
        
        # Verify
        assert mocks['analyze_market'].execute.call_count == 2  # 2 pairs
        assert orchestrator._context.last_analysis is not None
        assert len(orchestrator._context.last_analysis) == 2
    
    async def test_ai_decision_request(self, orchestrator, mocks):
        """Test AI decision request."""
        # Setup context
        orchestrator._context.last_analysis = {
            "BTC/USD": Mock(condition=MarketCondition.BULLISH)
        }
        
        # Setup mocks
        mocks['query_bus'].execute = AsyncMock(return_value=Mock())
        mocks['ai_service'].get_trading_decision = AsyncMock(
            return_value={
                'action': 'BUY',
                'confidence': 0.8,
                'pair': 'BTC/USD',
                'quantity': Quantity(0.1),
                'reasoning': 'Bullish signals'
            }
        )
        
        # Request decision
        orchestrator._state_machine.transition_to(
            TradingState.REQUESTING_AI_DECISION,
            "Test"
        )
        await orchestrator._request_ai_decision()
        
        # Verify
        assert orchestrator._context.last_ai_decision is not None
        assert hasattr(orchestrator._context, 'ai_decision')
        assert orchestrator._context.ai_decision['action'] == 'BUY'
    
    async def test_trade_execution(self, orchestrator, mocks):
        """Test trade execution from AI decision."""
        # Setup context
        orchestrator._context.last_analysis = {
            "BTC/USD": MarketAnalysisResult(
                condition=MarketCondition.BULLISH,
                signal=TechnicalSignal.BUY,
                confidence=0.85,
                analysis="Test",
                technical_indicators={},
                suggested_entry=Price(50000)
            )
        }
        
        orchestrator._context.ai_decision = {
            'action': 'BUY',
            'confidence': 0.8,
            'pair': 'BTC/USD',
            'quantity': Quantity(0.1)
        }
        
        orchestrator._state_machine._current_state = TradingState.EVALUATING_DECISION
        
        # Setup mock
        mocks['command_bus'].execute = AsyncMock(
            return_value=Mock(
                status=Mock(value="SUCCESS"),
                executed_price=Price(50000)
            )
        )
        
        # Execute
        await orchestrator._evaluate_and_execute()
        
        # Verify trade command was executed
        mocks['command_bus'].execute.assert_called_once()
        command = mocks['command_bus'].execute.call_args[0][0]
        assert command.pair.base == "BTC"
        assert command.pair.quote == "USD"
        assert command.quantity == Quantity(0.1)
    
    async def test_position_monitoring(self, orchestrator, mocks):
        """Test position monitoring."""
        # Setup mock
        mocks['monitor_positions'].execute = AsyncMock(
            return_value=[
                Mock(
                    alert_type="PROFIT_TARGET_REACHED",
                    asset="BTC",
                    message="Target reached",
                    recommended_action="CLOSE"
                )
            ]
        )
        
        mocks['command_bus'].execute = AsyncMock()
        
        # Monitor positions
        orchestrator._state_machine.transition_to(
            TradingState.MONITORING_POSITIONS,
            "Test"
        )
        await orchestrator._monitor_positions()
        
        # Verify close command was sent
        mocks['command_bus'].execute.assert_called_once()
        command = mocks['command_bus'].execute.call_args[0][0]
        assert command.asset == "BTC"
        assert command.reason == "profit_target_reached"
    
    async def test_error_handling(self, orchestrator, mocks):
        """Test error handling and recovery."""
        # Setup mock to fail
        mocks['exchange_service'].get_market_data = AsyncMock(
            side_effect=Exception("Connection error")
        )
        
        # Test error handling
        with pytest.raises(Exception):
            await orchestrator._fetch_market_data()
        
        assert orchestrator._state_machine.current_state == TradingState.ERROR
        
        # Test consecutive error tracking
        orchestrator._context.consecutive_errors = 0
        await orchestrator._handle_cycle_error(Exception("Test error"))
        
        assert orchestrator._context.consecutive_errors == 1
        assert orchestrator._state_machine.current_state == TradingState.IDLE
    
    async def test_max_errors_shutdown(self, orchestrator):
        """Test shutdown on max consecutive errors."""
        orchestrator._config.max_consecutive_errors = 3
        orchestrator._context.consecutive_errors = 2
        
        await orchestrator._handle_cycle_error(Exception("Final error"))
        
        assert orchestrator._context.consecutive_errors == 3
        assert orchestrator._running is False
        assert orchestrator._state_machine.current_state == TradingState.SHUTDOWN