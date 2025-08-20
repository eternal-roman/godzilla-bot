"""Unit tests for performance monitoring and metrics."""

import pytest
from datetime import datetime, timedelta
from unittest.mock import Mock

from godzillabot.infrastructure.monitoring.metrics import (
    MetricsCollector,
    MetricSummary,
    MetricsEventHandler,
    create_metrics_dashboard
)
from godzillabot.infrastructure.monitoring.performance_tracker import (
    PerformanceTracker,
    PerformanceMetrics
)
from godzillabot.core.entities import Trade, TradeSide, TradeStatus
from godzillabot.core.value_objects import (
    TradingPair, Price, Quantity, Money, TradeId
)
from godzillabot.core.events import TradeExecutedEvent


class TestMetricsCollector:
    """Test metrics collector."""
    
    def test_record_value(self):
        """Test recording metric values."""
        collector = MetricsCollector()
        
        collector.record_value('test_metric', 100.5)
        collector.record_value('test_metric', 200.3)
        collector.record_value('test_metric', 150.7)
        
        summary = collector.get_summary('test_metric')
        
        assert summary is not None
        assert summary.count == 3
        assert summary.mean == pytest.approx(150.5, 0.1)
        assert summary.min == 100.5
        assert summary.max == 200.3
    
    def test_increment_counter(self):
        """Test incrementing counters."""
        collector = MetricsCollector()
        
        collector.increment_counter('test_counter')
        collector.increment_counter('test_counter', 5)
        
        assert collector.get_counter_value('test_counter') == 6
        assert collector.get_counter_value('unknown_counter') == 0
    
    def test_timer(self):
        """Test timer functionality."""
        collector = MetricsCollector()
        
        collector.start_timer('test_timer')
        # Simulate some work
        import time
        time.sleep(0.1)
        
        duration = collector.stop_timer('test_timer')
        
        assert duration is not None
        assert duration >= 0.1
        
        # Check metric was recorded
        summary = collector.get_summary('test_timer_duration')
        assert summary is not None
        assert summary.count == 1
    
    def test_trade_execution_metrics(self):
        """Test trade execution metric recording."""
        collector = MetricsCollector()
        
        collector.record_trade_execution('TRADE1', 0.5, True)
        collector.record_trade_execution('TRADE2', 0.3, True)
        collector.record_trade_execution('TRADE3', 0.8, False)
        
        assert collector.get_counter_value('trades_successful') == 2
        assert collector.get_counter_value('trades_failed') == 1
        
        summary = collector.get_summary('trade_execution_time')
        assert summary.count == 3
        assert summary.mean == pytest.approx(0.533, 0.01)
    
    def test_api_call_metrics(self):
        """Test API call metric recording."""
        collector = MetricsCollector()
        
        collector.record_api_call('kraken', 'fetch_ticker', 0.2, True)
        collector.record_api_call('kraken', 'create_order', 0.5, True)
        collector.record_api_call('grok', 'decision', 1.2, False)
        
        assert collector.get_counter_value('api_calls_kraken_success') == 2
        assert collector.get_counter_value('api_calls_grok_failed') == 1
    
    def test_performance_report(self):
        """Test performance report generation."""
        collector = MetricsCollector()
        
        # Add some metrics
        collector.increment_counter('trades_successful', 10)
        collector.increment_counter('trades_failed', 2)
        collector.record_api_call('kraken', 'test', 0.1, True)
        
        report = collector.get_performance_report()
        
        assert 'trading' in report
        assert report['trading']['total_trades'] == 12
        assert report['trading']['success_rate'] == pytest.approx(83.33, 0.1)


class TestPerformanceTracker:
    """Test performance tracker."""
    
    @pytest.fixture
    def create_trade(self):
        """Factory for creating test trades."""
        def _create(pnl: float, executed_at: datetime = None):
            trade = Trade(
                id=TradeId.generate(),
                pair=TradingPair('BTC', 'USD'),
                side=TradeSide.BUY,
                quantity=Quantity(0.1),
                price=Price(50000),
                order_type='MARKET',
                status=TradeStatus.EXECUTED
            )
            trade.profit_loss = Money(pnl, 'USD')
            trade.executed_at = executed_at or datetime.now()
            return trade
        
        return _create
    
    def test_add_trade(self, create_trade):
        """Test adding trades to tracker."""
        tracker = PerformanceTracker(initial_capital=10000)
        
        trade1 = create_trade(100)
        trade2 = create_trade(-50)
        
        tracker.add_trade(trade1)
        tracker.add_trade(trade2)
        
        equity_curve = tracker.get_equity_curve()
        assert len(equity_curve) == 3  # Initial + 2 trades
        assert equity_curve[-1][1] == 10050  # 10000 + 100 - 50
    
    def test_calculate_basic_metrics(self, create_trade):
        """Test basic metric calculations."""
        tracker = PerformanceTracker()
        
        # Add some trades
        tracker.add_trade(create_trade(200))   # Win
        tracker.add_trade(create_trade(150))   # Win
        tracker.add_trade(create_trade(-100))  # Loss
        tracker.add_trade(create_trade(300))   # Win
        tracker.add_trade(create_trade(-50))   # Loss
        
        metrics = tracker.calculate_metrics()
        
        assert metrics.total_trades == 5
        assert metrics.winning_trades == 3
        assert metrics.losing_trades == 2
        assert metrics.win_rate == 60.0
        assert metrics.total_pnl == 500
        assert metrics.average_win == pytest.approx(216.67, 0.1)
        assert metrics.average_loss == 75
        assert metrics.best_trade == 300
        assert metrics.worst_trade == -100
    
    def test_profit_factor(self, create_trade):
        """Test profit factor calculation."""
        tracker = PerformanceTracker()
        
        tracker.add_trade(create_trade(300))
        tracker.add_trade(create_trade(200))
        tracker.add_trade(create_trade(-100))
        tracker.add_trade(create_trade(-50))
        
        metrics = tracker.calculate_metrics()
        
        # Total wins: 500, Total losses: 150
        assert metrics.profit_factor == pytest.approx(3.33, 0.01)
    
    def test_risk_metrics(self, create_trade):
        """Test risk metric calculations."""
        tracker = PerformanceTracker(initial_capital=10000)
        
        # Add trades over time to create returns
        base_date = datetime.now() - timedelta(days=10)
        
        for i in range(10):
            pnl = 100 if i % 2 == 0 else -50
            trade_date = base_date + timedelta(days=i)
            tracker.add_trade(create_trade(pnl, trade_date))
        
        metrics = tracker.calculate_metrics()
        
        # Should have calculated volatility and Sharpe ratio
        assert metrics.volatility > 0
        assert metrics.sharpe_ratio != 0
    
    def test_drawdown_calculation(self, create_trade):
        """Test maximum drawdown calculation."""
        tracker = PerformanceTracker(initial_capital=10000)
        
        # Create a drawdown scenario
        trades = [
            (100, 0),   # 10100
            (200, 1),   # 10300 (peak)
            (-150, 2),  # 10150
            (-200, 3),  # 9950 (trough)
            (100, 4),   # 10050
            (150, 5)    # 10200
        ]
        
        base_date = datetime.now()
        for pnl, days in trades:
            trade_date = base_date + timedelta(days=days)
            tracker.add_trade(create_trade(pnl, trade_date))
        
        metrics = tracker.calculate_metrics()
        
        # Max drawdown from 10300 to 9950 = 350/10300 = 3.4%
        assert metrics.max_drawdown == pytest.approx(3.4, 0.1)
        assert metrics.max_drawdown_duration >= 2  # At least 2 days
    
    def test_monthly_performance(self, create_trade):
        """Test monthly performance breakdown."""
        tracker = PerformanceTracker()
        
        # Add trades across different months
        base_date = datetime.now().replace(day=1)
        
        # Month 1: Net +200
        tracker.add_trade(create_trade(300, base_date))
        tracker.add_trade(create_trade(-100, base_date + timedelta(days=5)))
        
        # Month 2: Net -50
        next_month = base_date + timedelta(days=32)
        tracker.add_trade(create_trade(100, next_month))
        tracker.add_trade(create_trade(-150, next_month + timedelta(days=5)))
        
        monthly = tracker.get_monthly_performance()
        
        assert len(monthly) == 2
        
        # Check first month
        month1_key = base_date.strftime('%Y-%m')
        assert monthly[month1_key].total_trades == 2
        assert monthly[month1_key].total_pnl == 200
    
    def test_performance_report(self, create_trade):
        """Test performance report generation."""
        tracker = PerformanceTracker()
        
        # Add some trades
        for i in range(5):
            pnl = 100 if i % 2 == 0 else -50
            tracker.add_trade(create_trade(pnl))
        
        report = tracker.generate_report()
        
        assert "PERFORMANCE REPORT" in report
        assert "Total Trades: 5" in report
        assert "Win Rate:" in report
        assert "Total P&L:" in report
        assert "Sharpe Ratio:" in report


class TestMetricsEventHandler:
    """Test metrics event handler."""
    
    def test_handle_trade_executed_event(self):
        """Test handling trade executed events."""
        collector = MetricsCollector()
        handler = MetricsEventHandler(collector)
        
        event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=datetime.now()
        )
        
        import asyncio
        asyncio.run(handler.handle(event))
        
        assert collector.get_counter_value('trades_executed') == 1
        
        summary = collector.get_summary('trade_price')
        assert summary is not None
        assert summary.count == 1
        assert summary.mean == 50000