"""Lightweight backtesting framework for strategy validation.

Reuses the existing analyze_pair() and multi_timeframe_analysis() functions
from technical_analysis.py -- no duplication of indicator logic.

Supports:
  - Walk-forward optimization (train/test split)
  - All three strategies: trend_following, grid_trading, mean_reversion
  - Performance metrics: Sharpe ratio, max drawdown, win rate, profit factor
  - OHLCV data via CCXT paginated fetch

Usage:
    backtester = Backtester(strategy_engine, risk_config)
    result = await backtester.run(ohlcv_data, pair='BTC/USD')
    print(result)
"""

import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Tuple

import numpy as np

from godzillabot.services.technical_analysis import analyze_pair
from godzillabot.services.strategy_engine import StrategyEngine
from godzillabot.services.mean_reversion_strategy import MeanReversionStrategy
from godzillabot.config import RiskConfig
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class BacktestTrade:
    """Record of a single backtested trade."""
    entry_bar: int
    exit_bar: int
    entry_price: float
    exit_price: float
    side: str             # 'buy' or 'sell'
    quantity: float
    strategy: str
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    reason: str = ''


@dataclass
class BacktestResult:
    """Aggregated backtest performance metrics."""
    pair: str
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    total_pnl_usd: float = 0.0
    total_pnl_pct: float = 0.0
    avg_win_pct: float = 0.0
    avg_loss_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: float = 0.0
    profit_factor: float = 0.0
    initial_capital: float = 0.0
    final_capital: float = 0.0
    max_capital: float = 0.0
    min_capital: float = 0.0
    bars_tested: int = 0
    trades: List[BacktestTrade] = field(default_factory=list)
    equity_curve: List[float] = field(default_factory=list)
    strategy_distribution: Dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        """Generate a formatted summary string."""
        lines = [
            f"{'=' * 60}",
            f"  BACKTEST RESULTS: {self.pair}",
            f"{'=' * 60}",
            f"  Capital: ${self.initial_capital:,.2f} -> ${self.final_capital:,.2f} "
            f"({self.total_pnl_pct:+.1f}%)",
            f"  Trades: {self.total_trades} "
            f"(W: {self.winning_trades} / L: {self.losing_trades})",
            f"  Win Rate: {self.win_rate:.1%}",
            f"  Avg Win: {self.avg_win_pct:+.2f}% | Avg Loss: {self.avg_loss_pct:+.2f}%",
            f"  Profit Factor: {self.profit_factor:.2f}",
            f"  Sharpe Ratio: {self.sharpe_ratio:.2f}",
            f"  Max Drawdown: {self.max_drawdown_pct:.1%}",
            f"  Bars Tested: {self.bars_tested}",
        ]
        if self.strategy_distribution:
            lines.append(f"  Strategy Usage:")
            for strat, count in sorted(self.strategy_distribution.items()):
                lines.append(f"    {strat}: {count} trades")
        lines.append(f"{'=' * 60}")
        return "\n".join(lines)


class Backtester:
    """Lightweight backtesting engine reusing existing analysis functions."""

    # Minimum bars needed for EMA200 + safety margin
    MIN_LOOKBACK = 210

    def __init__(
        self,
        strategy_engine: Optional[StrategyEngine] = None,
        risk_config: Optional[RiskConfig] = None,
        initial_capital: float = 600.0,
    ):
        self._strategy_engine = strategy_engine or StrategyEngine()
        self._mean_reversion = MeanReversionStrategy()
        self._risk_config = risk_config or RiskConfig()
        self._initial_capital = initial_capital

    async def run(
        self,
        ohlcv_data: List[List[float]],
        pair: str = 'BTC/USD',
        risk_per_trade_pct: float = 0.02,
        stop_loss_atr_mult: float = 2.0,
        take_profit_mult: float = 2.5,
    ) -> BacktestResult:
        """Simulate trading on historical OHLCV data.

        Args:
            ohlcv_data: List of [timestamp, open, high, low, close, volume] candles.
            pair: Trading pair name for reporting.
            risk_per_trade_pct: Fraction of capital to risk per trade.
            stop_loss_atr_mult: ATR multiplier for stop loss distance.
            take_profit_mult: Multiplier of SL distance for TP.

        Returns:
            BacktestResult with complete performance metrics.
        """
        if len(ohlcv_data) < self.MIN_LOOKBACK:
            logger.warning(
                f"{Colors.WARNING}[Backtest]{Colors.RESET} "
                f"Insufficient data: {len(ohlcv_data)} bars "
                f"(need {self.MIN_LOOKBACK})"
            )
            return BacktestResult(pair=pair, initial_capital=self._initial_capital)

        capital = self._initial_capital
        peak_capital = capital
        position = None   # None or dict with entry_price, qty, sl, tp, strategy
        trades: List[BacktestTrade] = []
        equity_curve = [capital]
        strategy_counts: Dict[str, int] = {}

        for i in range(self.MIN_LOOKBACK, len(ohlcv_data)):
            window = ohlcv_data[:i + 1]
            current_bar = window[-1]
            current_price = current_bar[4]  # close
            current_high = current_bar[2]
            current_low = current_bar[3]

            # Check exits first
            if position is not None:
                exit_price = None
                exit_reason = ''

                # Stop loss check (use low of bar)
                if current_low <= position['sl']:
                    exit_price = position['sl']
                    exit_reason = 'STOP_LOSS'

                # Take profit check (use high of bar)
                elif current_high >= position['tp']:
                    exit_price = position['tp']
                    exit_reason = 'TAKE_PROFIT'

                # Mean reversion exit: close at BB middle
                elif position['strategy'] == 'mean_reversion':
                    analysis = analyze_pair(window, timeframe='1h')
                    bb = analysis.get('indicators', {}).get('bollinger')
                    # Use current BB middle if available; fall back to the
                    # original take-profit (BB middle captured at entry).
                    bb_middle = position['tp']
                    if bb and hasattr(bb, 'details') and bb.details:
                        bb_middle = bb.details.get('middle', bb_middle)
                    if current_price >= bb_middle:
                        exit_price = current_price
                        exit_reason = 'MR_TARGET'

                if exit_price is not None:
                    # FUTURE_RESEARCH [HIGH — GATE]:
                    # PnL here is gross — no fee deduction (C-05 from TRADING_AUDIT.md).
                    # Every backtest result overstates performance. For a $1000 trade on
                    # Kraken tier-0, the round-trip fee is $6.50 (0.65%). On a 1% target
                    # trade that's a 65% drag on gross profit.
                    # Concrete sketch: import calculate_fees from fee_calculator;
                    #   fee = calculate_fees(Decimal(str(position['qty'] * exit_price)));
                    #   pnl_usd -= float(fee.round_trip_fee_usd). ~5 lines.
                    # Gate: before using backtests to make capital allocation decisions.
                    # Do NOT rely on current backtest results for sizing decisions.
                    pnl_usd = (exit_price - position['entry_price']) * position['qty']
                    pnl_pct = (exit_price - position['entry_price']) / position['entry_price'] * 100
                    capital += pnl_usd

                    trade = BacktestTrade(
                        entry_bar=position['bar'],
                        exit_bar=i,
                        entry_price=position['entry_price'],
                        exit_price=exit_price,
                        side='buy',
                        quantity=position['qty'],
                        strategy=position['strategy'],
                        pnl_usd=pnl_usd,
                        pnl_pct=pnl_pct,
                        reason=exit_reason,
                    )
                    trades.append(trade)
                    position = None

            # Only look for new entries if not in a position
            if position is None:
                # Run analysis on window
                analysis = analyze_pair(window, timeframe='1h')
                regime = analysis.get('regime', 'unknown')
                strategy = self._strategy_engine.select_strategy(regime, analysis)

                indicators = analysis.get('indicators', {})
                atr_result = indicators.get('atr')
                atr_val = atr_result if isinstance(atr_result, (int, float)) else 0

                if strategy == 'trend_following':
                    # Entry on bullish signal with sufficient confidence
                    signal = analysis.get('signal', 'neutral')
                    confidence = analysis.get('confidence', 0)
                    if signal == 'bullish' and confidence >= 0.60 and atr_val > 0:
                        sl_distance = atr_val * stop_loss_atr_mult
                        sl_price = current_price - sl_distance
                        tp_price = current_price + (sl_distance * take_profit_mult)
                        risk_budget = capital * risk_per_trade_pct
                        qty = risk_budget / sl_distance if sl_distance > 0 else 0

                        # Cap position size to max 20% of capital.
                        # The 0.999 factor avoids float-precision edge cases
                        # where qty * price overshoots the cap by a tiny epsilon.
                        max_pos_value = capital * 0.20
                        if qty > 0 and qty * current_price > max_pos_value:
                            qty = (max_pos_value / current_price) * 0.999

                        if qty > 0 and qty * current_price <= capital * 0.20:
                            position = {
                                'entry_price': current_price,
                                'qty': qty,
                                'sl': sl_price,
                                'tp': tp_price,
                                'strategy': 'trend_following',
                                'bar': i,
                            }
                            strategy_counts['trend_following'] = strategy_counts.get('trend_following', 0) + 1

                elif strategy == 'mean_reversion':
                    params = self._strategy_engine.get_strategy_params(strategy, analysis)
                    signal = self._mean_reversion.evaluate(
                        current_price=current_price,
                        rsi=params.get('rsi', 50),
                        bb_pct_b=params.get('bb_pct_b', 0.5),
                        bb_middle=params.get('bb_middle') or current_price,
                        volume_ratio=params.get('volume_ratio', 1.0),
                    )
                    if signal.action == 'BUY' and atr_val > 0:
                        sl_price = current_price * (1 - 0.02)  # 2% stop
                        tp_price = params.get('bb_middle') or (current_price * 1.02)
                        risk_budget = capital * risk_per_trade_pct * 0.5  # half size
                        sl_dist = current_price - sl_price
                        qty = risk_budget / sl_dist if sl_dist > 0 else 0

                        # Cap position size to max 10% of capital.
                        # The 0.999 factor avoids float-precision edge cases.
                        max_mr_value = capital * 0.10
                        if qty > 0 and qty * current_price > max_mr_value:
                            qty = (max_mr_value / current_price) * 0.999

                        if qty > 0 and qty * current_price <= capital * 0.10:
                            position = {
                                'entry_price': current_price,
                                'qty': qty,
                                'sl': sl_price,
                                'tp': tp_price,
                                'strategy': 'mean_reversion',
                                'bar': i,
                            }
                            strategy_counts['mean_reversion'] = strategy_counts.get('mean_reversion', 0) + 1

                elif strategy == 'grid_trading':
                    # Simplified grid simulation: profit from grid spacing
                    donchian = indicators.get('donchian_20', {})
                    if donchian and atr_val > 0:
                        spacing = atr_val * 0.5
                        # Simulate one grid fill per bar if price moved > spacing
                        if len(window) > 1:
                            prev_close = window[-2][4]
                            if abs(current_price - prev_close) >= spacing:
                                grid_profit = (current_price - prev_close) * 0.3  # conservative grid capture (can be negative)
                                grid_qty = (capital * 0.02) / current_price if current_price > 0 else 0
                                pnl = grid_profit * grid_qty
                                pre_trade_capital = capital
                                capital += pnl
                                trade = BacktestTrade(
                                    entry_bar=i,
                                    exit_bar=i,
                                    entry_price=prev_close,
                                    exit_price=current_price,
                                    side='buy',
                                    quantity=grid_qty,
                                    strategy='grid_trading',
                                    pnl_usd=pnl,
                                    pnl_pct=(pnl / pre_trade_capital) * 100 if pre_trade_capital > 0 else 0,
                                    reason='GRID_FILL',
                                )
                                trades.append(trade)
                                strategy_counts['grid_trading'] = strategy_counts.get('grid_trading', 0) + 1

                # cash_preservation: do nothing

            # Track equity
            pos_value = 0
            if position is not None:
                pos_value = (current_price - position['entry_price']) * position['qty']
            equity_curve.append(capital + pos_value)
            peak_capital = max(peak_capital, capital + pos_value)

        # Close any remaining position at last bar's close
        if position is not None:
            last_price = ohlcv_data[-1][4]
            pnl_usd = (last_price - position['entry_price']) * position['qty']
            pnl_pct = (last_price - position['entry_price']) / position['entry_price'] * 100
            capital += pnl_usd
            trades.append(BacktestTrade(
                entry_bar=position['bar'],
                exit_bar=len(ohlcv_data) - 1,
                entry_price=position['entry_price'],
                exit_price=last_price,
                side='buy',
                quantity=position['qty'],
                strategy=position['strategy'],
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                reason='END_OF_DATA',
            ))

        return self._compute_results(pair, trades, equity_curve, strategy_counts)

    def _compute_results(
        self,
        pair: str,
        trades: List[BacktestTrade],
        equity_curve: List[float],
        strategy_counts: Dict[str, int],
    ) -> BacktestResult:
        """Compute aggregate performance metrics from trade list.

        Args:
            pair: Trading pair name.
            trades: List of completed backtested trades.
            equity_curve: List of equity values at each bar.
            strategy_counts: Map of strategy -> trade count.

        Returns:
            BacktestResult with all metrics calculated.
        """
        if not trades:
            return BacktestResult(
                pair=pair,
                initial_capital=self._initial_capital,
                final_capital=self._initial_capital,
                bars_tested=len(equity_curve),
                equity_curve=equity_curve,
            )

        winners = [t for t in trades if t.pnl_usd > 0]
        losers = [t for t in trades if t.pnl_usd < 0]
        total_wins = sum(t.pnl_usd for t in winners)
        total_losses = abs(sum(t.pnl_usd for t in losers))

        win_rate = len(winners) / len(trades) if trades else 0
        avg_win_pct = (sum(t.pnl_pct for t in winners) / len(winners)) if winners else 0
        avg_loss_pct = (sum(t.pnl_pct for t in losers) / len(losers)) if losers else 0
        profit_factor = (total_wins / total_losses) if total_losses > 0 else float('inf')

        # Max drawdown from equity curve
        max_dd = self._max_drawdown(equity_curve)

        # Sharpe ratio (annualized, using daily returns approximation)
        sharpe = self._sharpe_ratio(equity_curve)

        final_capital = equity_curve[-1] if equity_curve else self._initial_capital
        total_pnl = final_capital - self._initial_capital
        total_pnl_pct = (total_pnl / self._initial_capital * 100) if self._initial_capital > 0 else 0

        result = BacktestResult(
            pair=pair,
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=win_rate,
            total_pnl_usd=total_pnl,
            total_pnl_pct=total_pnl_pct,
            avg_win_pct=avg_win_pct,
            avg_loss_pct=avg_loss_pct,
            max_drawdown_pct=max_dd,
            sharpe_ratio=sharpe,
            profit_factor=profit_factor,
            initial_capital=self._initial_capital,
            final_capital=final_capital,
            max_capital=max(equity_curve) if equity_curve else self._initial_capital,
            min_capital=min(equity_curve) if equity_curve else self._initial_capital,
            bars_tested=len(equity_curve),
            trades=trades,
            equity_curve=equity_curve,
            strategy_distribution=strategy_counts,
        )

        logger.info(
            f"\n{Colors.HEADER}{result.summary()}{Colors.RESET}"
        )

        return result

    @staticmethod
    def _max_drawdown(equity_curve: List[float]) -> float:
        """Calculate maximum drawdown from equity curve.

        Args:
            equity_curve: List of portfolio values over time.

        Returns:
            Max drawdown as a fraction (e.g., 0.10 = 10%).
        """
        if not equity_curve or len(equity_curve) < 2:
            return 0.0

        peak = equity_curve[0]
        max_dd = 0.0

        for value in equity_curve:
            if value > peak:
                peak = value
            dd = (peak - value) / peak if peak > 0 else 0
            if dd > max_dd:
                max_dd = dd

        return max_dd

    @staticmethod
    def _sharpe_ratio(
        equity_curve: List[float],
        risk_free_rate: float = 0.05,
        periods_per_year: float = 365 * 24,  # hourly bars -- assumes 1h candles
    ) -> float:
        """Calculate annualized Sharpe ratio from equity curve.

        Note: periods_per_year assumes hourly bars (365*24). If using a
        different timeframe, pass the correct value or detect from candle
        timestamps to avoid skewed annualization.

        Args:
            equity_curve: List of portfolio values over time.
            risk_free_rate: Annual risk-free rate (default 5%).
            periods_per_year: Number of bars per year for annualization.

        Returns:
            Annualized Sharpe ratio.
        """
        if len(equity_curve) < 3:
            return 0.0

        arr = np.array(equity_curve, dtype=float)
        returns = np.diff(arr) / arr[:-1]

        if len(returns) == 0 or np.std(returns) == 0:
            return 0.0

        mean_return = np.mean(returns)
        std_return = np.std(returns, ddof=1)
        rf_per_period = risk_free_rate / periods_per_year

        sharpe = (mean_return - rf_per_period) / std_return
        # Annualize
        sharpe_annualized = sharpe * math.sqrt(periods_per_year)

        return float(sharpe_annualized)

    async def walk_forward_optimize(
        self,
        ohlcv_data: List[List[float]],
        pair: str = 'BTC/USD',
        train_pct: float = 0.70,
        param_grid: Optional[Dict[str, List[float]]] = None,
    ) -> Dict[str, Any]:
        """Run walk-forward optimization: train on 70%, test on 30%.

        Tests parameter combinations on the training set, selects the
        best by Sharpe ratio, then validates on the test set.

        Args:
            ohlcv_data: Full historical OHLCV data.
            pair: Trading pair name.
            train_pct: Fraction of data for training (default 70%).
            param_grid: Parameter combinations to test. Defaults to
                        reasonable ranges for risk_per_trade, sl_atr_mult,
                        tp_mult.

        Returns:
            Dict with:
                'best_params': optimal parameter set
                'train_result': BacktestResult on training data
                'test_result': BacktestResult on test data
                'all_results': List of (params, sharpe) for all combinations
        """
        if param_grid is None:
            param_grid = {
                'risk_per_trade_pct': [0.01, 0.02, 0.03],
                'stop_loss_atr_mult': [1.5, 2.0, 2.5],
                'take_profit_mult': [2.0, 2.5, 3.0],
            }

        split_idx = int(len(ohlcv_data) * train_pct)
        train_data = ohlcv_data[:split_idx]
        test_data = ohlcv_data[split_idx:]

        if len(train_data) < self.MIN_LOOKBACK or len(test_data) < self.MIN_LOOKBACK:
            logger.warning(
                f"{Colors.WARNING}[Backtest]{Colors.RESET} "
                f"Insufficient data for walk-forward: "
                f"train={len(train_data)}, test={len(test_data)}"
            )
            return {'best_params': None, 'train_result': None, 'test_result': None}

        # Generate all parameter combinations
        risk_values = param_grid.get('risk_per_trade_pct', [0.02])
        sl_values = param_grid.get('stop_loss_atr_mult', [2.0])
        tp_values = param_grid.get('take_profit_mult', [2.5])

        best_sharpe = float('-inf')
        best_params = {}
        all_results = []

        logger.info(
            f"{Colors.INFO}[Backtest]{Colors.RESET} "
            f"Walk-forward: testing {len(risk_values) * len(sl_values) * len(tp_values)} "
            f"parameter combinations on {len(train_data)} training bars..."
        )

        for risk_pct in risk_values:
            for sl_mult in sl_values:
                for tp_mult in tp_values:
                    result = await self.run(
                        train_data, pair,
                        risk_per_trade_pct=risk_pct,
                        stop_loss_atr_mult=sl_mult,
                        take_profit_mult=tp_mult,
                    )
                    params = {
                        'risk_per_trade_pct': risk_pct,
                        'stop_loss_atr_mult': sl_mult,
                        'take_profit_mult': tp_mult,
                    }
                    all_results.append((params, result.sharpe_ratio))

                    if result.sharpe_ratio > best_sharpe:
                        best_sharpe = result.sharpe_ratio
                        best_params = params

        logger.info(
            f"{Colors.SUCCESS}[Backtest]{Colors.RESET} "
            f"Best params (Sharpe={best_sharpe:.2f}): {best_params}"
        )

        # Validate on test set
        train_result = await self.run(
            train_data, pair, **best_params,
        )
        test_result = await self.run(
            test_data, pair, **best_params,
        )

        # Check for overfitting
        if test_result.sharpe_ratio < train_result.sharpe_ratio * 0.5:
            logger.warning(
                f"{Colors.WARNING}[Backtest]{Colors.RESET} "
                f"Possible overfitting: train Sharpe={train_result.sharpe_ratio:.2f} "
                f"vs test Sharpe={test_result.sharpe_ratio:.2f}"
            )

        logger.info(
            f"{Colors.SUCCESS}[Backtest]{Colors.RESET} "
            f"Walk-forward complete: "
            f"Train Sharpe={train_result.sharpe_ratio:.2f}, "
            f"Test Sharpe={test_result.sharpe_ratio:.2f}"
        )

        return {
            'best_params': best_params,
            'train_result': train_result,
            'test_result': test_result,
            'all_results': all_results,
        }
