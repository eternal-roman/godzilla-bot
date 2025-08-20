"""Performance tracking and analytics."""

from typing import Dict, List, Optional, Tuple, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, field
import numpy as np
from collections import defaultdict

from godzillabot.core.entities import Trade
from godzillabot.core.value_objects import Money
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class PerformanceMetrics:
    """Trading performance metrics."""
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    
    total_pnl: float = 0.0
    average_win: float = 0.0
    average_loss: float = 0.0
    profit_factor: float = 0.0
    
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_duration: int = 0  # days
    
    roi: float = 0.0
    annualized_return: float = 0.0
    volatility: float = 0.0
    
    best_trade: Optional[float] = None
    worst_trade: Optional[float] = None
    average_trade_duration: Optional[timedelta] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for display."""
        return {
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': f"{self.win_rate:.1f}%",
            'total_pnl': f"${self.total_pnl:,.2f}",
            'average_win': f"${self.average_win:,.2f}",
            'average_loss': f"${self.average_loss:,.2f}",
            'profit_factor': f"{self.profit_factor:.2f}",
            'sharpe_ratio': f"{self.sharpe_ratio:.2f}",
            'sortino_ratio': f"{self.sortino_ratio:.2f}",
            'max_drawdown': f"{self.max_drawdown:.1f}%",
            'max_drawdown_duration': f"{self.max_drawdown_duration} days",
            'roi': f"{self.roi:.1f}%",
            'annualized_return': f"{self.annualized_return:.1f}%",
            'volatility': f"{self.volatility:.1f}%",
            'best_trade': f"${self.best_trade:,.2f}" if self.best_trade else "N/A",
            'worst_trade': f"${self.worst_trade:,.2f}" if self.worst_trade else "N/A",
            'avg_trade_duration': str(self.average_trade_duration) if self.average_trade_duration else "N/A"
        }


class PerformanceTracker:
    """Track and analyze trading performance."""
    
    def __init__(self, initial_capital: float = 10000.0):
        """Initialize performance tracker.
        
        Args:
            initial_capital: Starting capital amount
        """
        self._initial_capital = initial_capital
        self._equity_curve: List[Tuple[datetime, float]] = [(datetime.now(), initial_capital)]
        self._trades: List[Trade] = []
        self._daily_returns: List[float] = []
        self._logger = StructuredLogger(__name__)
    
    def add_trade(self, trade: Trade) -> None:
        """Add a completed trade.
        
        Args:
            trade: Completed trade
        """
        if trade.profit_loss:
            self._trades.append(trade)
            self._update_equity_curve(trade)
    
    def _update_equity_curve(self, trade: Trade) -> None:
        """Update equity curve with trade result."""
        last_equity = self._equity_curve[-1][1]
        new_equity = last_equity + float(trade.profit_loss.amount)
        self._equity_curve.append((trade.executed_at or datetime.now(), new_equity))
        
        # Calculate daily return
        if len(self._equity_curve) > 1:
            daily_return = (new_equity - last_equity) / last_equity
            self._daily_returns.append(daily_return)
    
    def calculate_metrics(self, period_days: Optional[int] = None) -> PerformanceMetrics:
        """Calculate performance metrics.
        
        Args:
            period_days: Calculate for specific period (None = all time)
            
        Returns:
            Performance metrics
        """
        metrics = PerformanceMetrics()
        
        if not self._trades:
            return metrics
        
        # Filter trades by period if specified
        trades = self._trades
        if period_days:
            cutoff = datetime.now() - timedelta(days=period_days)
            trades = [t for t in self._trades if t.executed_at and t.executed_at >= cutoff]
        
        if not trades:
            return metrics
        
        # Basic statistics
        metrics.total_trades = len(trades)
        
        # Separate wins and losses
        wins = [float(t.profit_loss.amount) for t in trades if t.profit_loss.amount > 0]
        losses = [abs(float(t.profit_loss.amount)) for t in trades if t.profit_loss.amount < 0]
        
        metrics.winning_trades = len(wins)
        metrics.losing_trades = len(losses)
        metrics.win_rate = (metrics.winning_trades / metrics.total_trades * 100) if metrics.total_trades > 0 else 0
        
        # P&L metrics
        metrics.total_pnl = sum(float(t.profit_loss.amount) for t in trades)
        metrics.average_win = np.mean(wins) if wins else 0
        metrics.average_loss = np.mean(losses) if losses else 0
        
        # Profit factor
        total_wins = sum(wins) if wins else 0
        total_losses = sum(losses) if losses else 0
        metrics.profit_factor = (total_wins / total_losses) if total_losses > 0 else float('inf')
        
        # Best and worst trades
        all_pnl = [float(t.profit_loss.amount) for t in trades]
        metrics.best_trade = max(all_pnl) if all_pnl else None
        metrics.worst_trade = min(all_pnl) if all_pnl else None
        
        # Trade duration
        durations = []
        for trade in trades:
            if trade.created_at and trade.executed_at:
                duration = trade.executed_at - trade.created_at
                durations.append(duration)
        
        if durations:
            avg_seconds = np.mean([d.total_seconds() for d in durations])
            metrics.average_trade_duration = timedelta(seconds=avg_seconds)
        
        # Calculate advanced metrics
        self._calculate_risk_metrics(metrics)
        self._calculate_return_metrics(metrics)
        
        return metrics
    
    def _calculate_risk_metrics(self, metrics: PerformanceMetrics) -> None:
        """Calculate risk-adjusted metrics."""
        if len(self._daily_returns) < 2:
            return
        
        returns = np.array(self._daily_returns)
        
        # Volatility (annualized)
        daily_vol = np.std(returns)
        metrics.volatility = daily_vol * np.sqrt(252) * 100  # Annualized
        
        # Sharpe Ratio (assuming 0% risk-free rate)
        if daily_vol > 0:
            daily_sharpe = np.mean(returns) / daily_vol
            metrics.sharpe_ratio = daily_sharpe * np.sqrt(252)
        
        # Sortino Ratio (downside deviation)
        negative_returns = returns[returns < 0]
        if len(negative_returns) > 0:
            downside_vol = np.std(negative_returns)
            if downside_vol > 0:
                daily_sortino = np.mean(returns) / downside_vol
                metrics.sortino_ratio = daily_sortino * np.sqrt(252)
        
        # Maximum Drawdown
        self._calculate_drawdown(metrics)
    
    def _calculate_drawdown(self, metrics: PerformanceMetrics) -> None:
        """Calculate maximum drawdown and duration."""
        if len(self._equity_curve) < 2:
            return
        
        equity_values = [eq[1] for eq in self._equity_curve]
        dates = [eq[0] for eq in self._equity_curve]
        
        # Calculate running maximum
        running_max = np.maximum.accumulate(equity_values)
        
        # Calculate drawdown
        drawdown = (equity_values - running_max) / running_max * 100
        
        # Find maximum drawdown
        max_dd_idx = np.argmin(drawdown)
        metrics.max_drawdown = abs(drawdown[max_dd_idx])
        
        # Calculate drawdown duration
        if metrics.max_drawdown > 0:
            # Find start of max drawdown
            start_idx = max_dd_idx
            while start_idx > 0 and drawdown[start_idx - 1] < 0:
                start_idx -= 1
            
            # Find recovery point (if any)
            end_idx = max_dd_idx
            while end_idx < len(drawdown) - 1 and drawdown[end_idx + 1] < 0:
                end_idx += 1
            
            if start_idx < end_idx:
                duration = dates[end_idx] - dates[start_idx]
                metrics.max_drawdown_duration = duration.days
    
    def _calculate_return_metrics(self, metrics: PerformanceMetrics) -> None:
        """Calculate return metrics."""
        if not self._equity_curve:
            return
        
        initial_equity = self._equity_curve[0][1]
        final_equity = self._equity_curve[-1][1]
        
        # ROI
        metrics.roi = ((final_equity - initial_equity) / initial_equity * 100)
        
        # Annualized return
        if len(self._equity_curve) > 1:
            days = (self._equity_curve[-1][0] - self._equity_curve[0][0]).days
            if days > 0:
                years = days / 365.25
                metrics.annualized_return = (
                    ((final_equity / initial_equity) ** (1 / years) - 1) * 100
                )
    
    def get_equity_curve(self) -> List[Tuple[datetime, float]]:
        """Get equity curve data.
        
        Returns:
            List of (timestamp, equity) tuples
        """
        return self._equity_curve.copy()
    
    def get_daily_returns(self) -> List[float]:
        """Get daily returns.
        
        Returns:
            List of daily return percentages
        """
        return self._daily_returns.copy()
    
    def get_monthly_performance(self) -> Dict[str, PerformanceMetrics]:
        """Get performance broken down by month.
        
        Returns:
            Dictionary of month -> performance metrics
        """
        monthly_trades = defaultdict(list)
        
        for trade in self._trades:
            if trade.executed_at:
                month_key = trade.executed_at.strftime('%Y-%m')
                monthly_trades[month_key].append(trade)
        
        monthly_metrics = {}
        for month, trades in monthly_trades.items():
            tracker = PerformanceTracker(self._initial_capital)
            for trade in trades:
                tracker.add_trade(trade)
            monthly_metrics[month] = tracker.calculate_metrics()
        
        return monthly_metrics
    
    def generate_report(self) -> str:
        """Generate performance report.
        
        Returns:
            Formatted performance report
        """
        metrics = self.calculate_metrics()
        
        report = [
            "╔══════════════════════════════════════════════════════════════════╗",
            "║                    PERFORMANCE REPORT                             ║",
            "╚══════════════════════════════════════════════════════════════════╝",
            "",
            "TRADING STATISTICS:",
            "─" * 50,
            f"Total Trades: {metrics.total_trades}",
            f"Win Rate: {metrics.win_rate:.1f}%",
            f"Profit Factor: {metrics.profit_factor:.2f}",
            "",
            "PROFIT & LOSS:",
            "─" * 50,
            f"Total P&L: ${metrics.total_pnl:,.2f}",
            f"Average Win: ${metrics.average_win:,.2f}",
            f"Average Loss: ${metrics.average_loss:,.2f}",
            f"Best Trade: ${metrics.best_trade:,.2f}" if metrics.best_trade else "Best Trade: N/A",
            f"Worst Trade: ${metrics.worst_trade:,.2f}" if metrics.worst_trade else "Worst Trade: N/A",
            "",
            "RISK METRICS:",
            "─" * 50,
            f"Sharpe Ratio: {metrics.sharpe_ratio:.2f}",
            f"Sortino Ratio: {metrics.sortino_ratio:.2f}",
            f"Max Drawdown: {metrics.max_drawdown:.1f}%",
            f"Volatility: {metrics.volatility:.1f}%",
            "",
            "RETURNS:",
            "─" * 50,
            f"ROI: {metrics.roi:.1f}%",
            f"Annualized Return: {metrics.annualized_return:.1f}%"
        ]
        
        return "\n".join(report)