"""Performance metrics collection and analysis."""

import time
import asyncio
from typing import Dict, List, Any, Optional, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import defaultdict, deque
from statistics import mean, median, stdev
import json

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.infrastructure.messaging.event_bus import EventHandler
from godzillabot.core.events import (
    TradeExecutedEvent,
    MarketDataFetchedEvent,
    ErrorOccurredEvent,
    DomainEvent
)


@dataclass
class MetricPoint:
    """Single metric data point."""
    timestamp: datetime
    value: float
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class MetricSummary:
    """Summary statistics for a metric."""
    name: str
    count: int
    sum: float
    mean: float
    median: float
    min: float
    max: float
    stddev: float
    p95: float
    p99: float
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            'name': self.name,
            'count': self.count,
            'sum': self.sum,
            'mean': self.mean,
            'median': self.median,
            'min': self.min,
            'max': self.max,
            'stddev': self.stddev,
            'p95': self.p95,
            'p99': self.p99
        }


class MetricsCollector:
    """Collects and analyzes performance metrics."""
    
    def __init__(
        self,
        window_size: int = 3600,  # 1 hour window
        max_points: int = 10000
    ):
        """Initialize metrics collector.
        
        Args:
            window_size: Time window in seconds for metrics
            max_points: Maximum points to keep per metric
        """
        self._window_size = window_size
        self._max_points = max_points
        self._metrics: Dict[str, deque] = defaultdict(lambda: deque(maxlen=max_points))
        self._counters: Dict[str, int] = defaultdict(int)
        self._timers: Dict[str, float] = {}
        self._logger = StructuredLogger(__name__)
        
        # Performance tracking
        self._trade_latencies: deque = deque(maxlen=1000)
        self._api_latencies: Dict[str, deque] = defaultdict(lambda: deque(maxlen=1000))
        self._error_counts: Dict[str, int] = defaultdict(int)
    
    def record_value(
        self,
        metric_name: str,
        value: float,
        labels: Optional[Dict[str, str]] = None
    ) -> None:
        """Record a metric value.
        
        Args:
            metric_name: Name of the metric
            value: Metric value
            labels: Optional labels
        """
        point = MetricPoint(
            timestamp=datetime.now(),
            value=value,
            labels=labels or {}
        )
        
        self._metrics[metric_name].append(point)
    
    def increment_counter(self, counter_name: str, value: int = 1) -> None:
        """Increment a counter metric.
        
        Args:
            counter_name: Name of the counter
            value: Amount to increment
        """
        self._counters[counter_name] += value
    
    def start_timer(self, timer_name: str) -> None:
        """Start a timer.
        
        Args:
            timer_name: Name of the timer
        """
        self._timers[timer_name] = time.time()
    
    def stop_timer(self, timer_name: str) -> Optional[float]:
        """Stop a timer and record duration.
        
        Args:
            timer_name: Name of the timer
            
        Returns:
            Duration in seconds or None if timer not found
        """
        if timer_name not in self._timers:
            return None
        
        duration = time.time() - self._timers[timer_name]
        del self._timers[timer_name]
        
        self.record_value(f"{timer_name}_duration", duration)
        return duration
    
    def get_summary(self, metric_name: str) -> Optional[MetricSummary]:
        """Get summary statistics for a metric.
        
        Args:
            metric_name: Name of the metric
            
        Returns:
            Summary statistics or None if no data
        """
        if metric_name not in self._metrics:
            return None
        
        # Get recent points within window
        now = datetime.now()
        cutoff = now - timedelta(seconds=self._window_size)
        
        values = [
            p.value for p in self._metrics[metric_name]
            if p.timestamp >= cutoff
        ]
        
        if not values:
            return None
        
        # Calculate statistics
        values.sort()
        count = len(values)
        
        return MetricSummary(
            name=metric_name,
            count=count,
            sum=sum(values),
            mean=mean(values),
            median=median(values),
            min=min(values),
            max=max(values),
            stddev=stdev(values) if count > 1 else 0,
            p95=values[int(count * 0.95)] if count > 0 else 0,
            p99=values[int(count * 0.99)] if count > 0 else 0
        )
    
    def get_counter_value(self, counter_name: str) -> int:
        """Get current counter value.
        
        Args:
            counter_name: Name of the counter
            
        Returns:
            Counter value
        """
        return self._counters.get(counter_name, 0)
    
    def record_trade_execution(
        self,
        trade_id: str,
        execution_time: float,
        success: bool
    ) -> None:
        """Record trade execution metrics.
        
        Args:
            trade_id: Trade ID
            execution_time: Execution time in seconds
            success: Whether trade was successful
        """
        self._trade_latencies.append(execution_time)
        self.record_value('trade_execution_time', execution_time)
        
        if success:
            self.increment_counter('trades_successful')
        else:
            self.increment_counter('trades_failed')
    
    def record_api_call(
        self,
        service: str,
        endpoint: str,
        latency: float,
        success: bool
    ) -> None:
        """Record API call metrics.
        
        Args:
            service: Service name (e.g., 'kraken', 'grok')
            endpoint: API endpoint
            latency: Call latency in seconds
            success: Whether call was successful
        """
        key = f"{service}_{endpoint}"
        self._api_latencies[key].append(latency)
        
        self.record_value(f'api_latency_{service}', latency, {'endpoint': endpoint})
        
        if success:
            self.increment_counter(f'api_calls_{service}_success')
        else:
            self.increment_counter(f'api_calls_{service}_failed')
    
    def record_error(self, error_type: str, service: str) -> None:
        """Record error occurrence.
        
        Args:
            error_type: Type of error
            service: Service where error occurred
        """
        key = f"{service}_{error_type}"
        self._error_counts[key] += 1
        self.increment_counter('errors_total')
    
    def get_performance_report(self) -> Dict[str, Any]:
        """Generate comprehensive performance report.
        
        Returns:
            Performance metrics report
        """
        report = {
            'timestamp': datetime.now().isoformat(),
            'window_seconds': self._window_size,
            'metrics': {},
            'counters': dict(self._counters),
            'trading': self._get_trading_metrics(),
            'api': self._get_api_metrics(),
            'errors': dict(self._error_counts),
            'system': self._get_system_metrics()
        }
        
        # Add metric summaries
        for metric_name in self._metrics:
            summary = self.get_summary(metric_name)
            if summary:
                report['metrics'][metric_name] = summary.to_dict()
        
        return report
    
    def _get_trading_metrics(self) -> Dict[str, Any]:
        """Get trading-specific metrics."""
        total_trades = (
            self.get_counter_value('trades_successful') +
            self.get_counter_value('trades_failed')
        )
        
        success_rate = 0
        if total_trades > 0:
            success_rate = (
                self.get_counter_value('trades_successful') / total_trades * 100
            )
        
        avg_latency = 0
        if self._trade_latencies:
            avg_latency = mean(self._trade_latencies)
        
        return {
            'total_trades': total_trades,
            'successful_trades': self.get_counter_value('trades_successful'),
            'failed_trades': self.get_counter_value('trades_failed'),
            'success_rate': success_rate,
            'average_latency': avg_latency,
            'orders_placed': self.get_counter_value('orders_placed'),
            'orders_cancelled': self.get_counter_value('orders_cancelled')
        }
    
    def _get_api_metrics(self) -> Dict[str, Any]:
        """Get API-specific metrics."""
        api_metrics = {}
        
        for key, latencies in self._api_latencies.items():
            if latencies:
                api_metrics[key] = {
                    'count': len(latencies),
                    'avg_latency': mean(latencies),
                    'max_latency': max(latencies),
                    'min_latency': min(latencies)
                }
        
        return api_metrics
    
    def _get_system_metrics(self) -> Dict[str, Any]:
        """Get system-level metrics."""
        import psutil
        
        try:
            process = psutil.Process()
            
            return {
                'cpu_percent': process.cpu_percent(),
                'memory_mb': process.memory_info().rss / 1024 / 1024,
                'threads': process.num_threads(),
                'open_files': len(process.open_files())
            }
        except:
            return {}


class MetricsEventHandler(EventHandler):
    """Event handler for collecting metrics from events."""
    
    def __init__(self, collector: MetricsCollector):
        """Initialize metrics event handler.
        
        Args:
            collector: Metrics collector instance
        """
        self._collector = collector
        self._logger = StructuredLogger(__name__)
    
    async def handle(self, event: DomainEvent) -> None:
        """Handle domain events for metrics.
        
        Args:
            event: Domain event to handle
        """
        try:
            if isinstance(event, TradeExecutedEvent):
                # Record trade metrics
                self._collector.increment_counter('trades_executed')
                self._collector.record_value(
                    'trade_price',
                    float(event.executed_price.value)
                )
                
            elif isinstance(event, MarketDataFetchedEvent):
                # Record market data metrics
                self._collector.increment_counter('market_data_fetched')
                self._collector.record_value(
                    'market_price',
                    float(event.last_price.value),
                    {'pair': str(event.pair)}
                )
                
            elif isinstance(event, ErrorOccurredEvent):
                # Record error metrics
                self._collector.record_error(
                    event.error_type,
                    event.service
                )
                
        except Exception as e:
            self._logger.error(f"Error handling event for metrics: {e}")


def create_metrics_dashboard(collector: MetricsCollector) -> str:
    """Create a text-based metrics dashboard.
    
    Args:
        collector: Metrics collector instance
        
    Returns:
        Formatted dashboard string
    """
    report = collector.get_performance_report()
    
    lines = [
        "╔══════════════════════════════════════════════════════════════════╗",
        "║                    PERFORMANCE DASHBOARD                         ║",
        "╚══════════════════════════════════════════════════════════════════╝",
        "",
        f"Timestamp: {report['timestamp']}",
        f"Window: {report['window_seconds']}s",
        "",
        "TRADING METRICS:",
        "─" * 50
    ]
    
    trading = report['trading']
    lines.extend([
        f"Total Trades: {trading['total_trades']}",
        f"Success Rate: {trading['success_rate']:.1f}%",
        f"Avg Latency: {trading['average_latency']:.3f}s",
        "",
        "API PERFORMANCE:",
        "─" * 50
    ])
    
    for service, metrics in report['api'].items():
        lines.append(
            f"{service}: {metrics['count']} calls, "
            f"avg: {metrics['avg_latency']:.3f}s"
        )
    
    if report['errors']:
        lines.extend([
            "",
            "ERRORS:",
            "─" * 50
        ])
        
        for error_key, count in report['errors'].items():
            lines.append(f"{error_key}: {count}")
    
    lines.extend([
        "",
        "SYSTEM RESOURCES:",
        "─" * 50
    ])
    
    system = report.get('system', {})
    if system:
        lines.extend([
            f"CPU: {system.get('cpu_percent', 0):.1f}%",
            f"Memory: {system.get('memory_mb', 0):.1f} MB",
            f"Threads: {system.get('threads', 0)}"
        ])
    
    return "\n".join(lines)