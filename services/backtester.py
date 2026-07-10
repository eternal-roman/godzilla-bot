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
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

import numpy as np

from decimal import Decimal

from services.technical_analysis import analyze_pair
from services.strategy_engine import StrategyEngine
from services.mean_reversion_strategy import MeanReversionStrategy
from services.fee_calculator import calculate_fees
from config import RiskConfig, TradingConfig
from constants import Colors
from services.risk_manager import RiskManager, RiskAssessment
from services.ai_decision_engine import AIDecision
from services.technical_analysis import compute_session_context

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

    # Assumed confidence for MR signals passing the deterministic RSI/BB
    # oversold gates. MR is rule-based (no AI call in the backtester), so
    # we inject a fixed value here to feed the risk manager's confidence gate.
    MR_DEFAULT_CONFIDENCE = 0.72

    def __init__(
        self,
        strategy_engine: Optional[StrategyEngine] = None,
        risk_config: Optional[RiskConfig] = None,
        initial_capital: float = 600.0,
        risk_manager: Optional[RiskManager] = None,
        trading_config: Optional[TradingConfig] = None,
        backtest_slippage_pct: float = 0.0,
        backtest_half_spread_pct: float = 0.0,
        param_store: Any = None,
    ):
        self._strategy_engine = strategy_engine or StrategyEngine()
        self._mean_reversion = MeanReversionStrategy()
        self._risk_config = risk_config or RiskConfig()
        self._initial_capital = initial_capital
        self._risk_manager = risk_manager
        self._trading_config = trading_config
        self._slip_pct = max(0.0, float(backtest_slippage_pct))
        self._half_spread_pct = max(0.0, float(backtest_half_spread_pct))
        # Optional ParameterStore so grid spacing / MR stops / etc.
        # agree with the live path. None is fine (falls back to defaults).
        self._param_store = param_store

    def _friction_buy_price(self, price: float) -> float:
        pct = self._slip_pct + self._half_spread_pct
        if pct <= 0:
            return price
        return price * (1.0 + pct / 100.0)

    def _friction_sell_price(self, price: float) -> float:
        pct = self._slip_pct + self._half_spread_pct
        if pct <= 0:
            return price
        return price * (1.0 - pct / 100.0)

    @staticmethod
    def _bar_utc(bar: List[float]) -> datetime:
        ts = float(bar[0])
        ts_sec = ts / 1000.0 if ts > 1e12 else ts
        return datetime.fromtimestamp(ts_sec, tz=timezone.utc)

    def _assess_buy_with_risk(
        self,
        *,
        pair: str,
        current_bar: List[float],
        entry_fill: float,
        atr_val: float,
        sl_distance: float,
        tp_price: float,
        confidence: float,
        capital: float,
    ) -> Optional[RiskAssessment]:
        """Run live RiskManager gates; None means caller should use backtest-only sizing."""
        if self._risk_manager is None:
            return None
        if entry_fill <= 0 or sl_distance <= 0:
            return None
        sl_pct = sl_distance / entry_fill
        tp_pct = (tp_price - entry_fill) / entry_fill
        sess = compute_session_context(utc_now=self._bar_utc(current_bar))
        decision = AIDecision(
            action='BUY',
            confidence=confidence,
            reasoning='backtest',
            pair=pair,
            suggested_size_pct=self._risk_config.max_position_pct,
            stop_loss_pct=sl_pct,
            take_profit_pct=tp_pct,
        )
        return self._risk_manager.assess_trade(
            decision,
            entry_fill,
            atr_val,
            capital,
            capital,
            {},
            session=sess,
        )

    async def run(
        self,
        ohlcv_data: List[List[float]],
        pair: str = 'BTC/USD',
        risk_per_trade_pct: float = 0.02,
        stop_loss_atr_mult: float = 2.0,
        take_profit_mult: float = 2.5,
        _quiet: bool = False,
        trade_start_index: Optional[int] = None,
    ) -> BacktestResult:
        """Simulate trading on historical OHLCV data.

        Args:
            ohlcv_data: List of [timestamp, open, high, low, close, volume] candles.
            pair: Trading pair name for reporting.
            risk_per_trade_pct: Fraction of capital to risk per trade.
            stop_loss_atr_mult: ATR multiplier for stop loss distance.
            take_profit_mult: Multiplier of SL distance for TP.
            trade_start_index: Optional bar index at which to start EMITTING
                trades. Bars before this index are only used for indicator
                warm-up (relevant for walk-forward test sets that include
                lookback overlap from the training region).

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

        # Effective loop start: respects the caller-supplied warm-up window
        # (for walk-forward) while still enforcing MIN_LOOKBACK.
        loop_start = max(self.MIN_LOOKBACK, trade_start_index or 0)
        for i in range(loop_start, len(ohlcv_data)):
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
                    exec_exit = self._friction_sell_price(exit_price)
                    exit_value = Decimal(str(exec_exit)) * Decimal(str(position['qty']))
                    exit_fee = float(calculate_fees(exit_value, exit_type='taker').exit_fee_usd)
                    entry_fee_paid = position.get('entry_fee', 0.0)
                    # Per-trade P&L is net of BOTH entry and exit fees so
                    # avg_win_usd / win_rate / expectancy reflect realistic
                    # round-trip economics. Aggregate capital was already
                    # debited the entry fee at entry-time, so only the
                    # exit fee is deducted from capital here.
                    pnl_usd = (
                        (exec_exit - position['entry_price']) * position['qty']
                        - entry_fee_paid
                        - exit_fee
                    )
                    entry_cost = position['entry_price'] * position['qty']
                    entry_cost_with_fee = entry_cost + entry_fee_paid
                    pnl_pct = pnl_usd / entry_cost_with_fee * 100 if entry_cost_with_fee > 0 else 0
                    capital += (exec_exit - position['entry_price']) * position['qty'] - exit_fee

                    trade = BacktestTrade(
                        entry_bar=position['bar'],
                        exit_bar=i,
                        entry_price=position['entry_price'],
                        exit_price=exec_exit,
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
                atr_ind = indicators.get('atr')
                atr_val = atr_ind.value if atr_ind else 0

                if strategy == 'trend_following':
                    # Entry on bullish signal with sufficient confidence
                    signal = analysis.get('signal', 'neutral')
                    confidence = analysis.get('confidence', 0)
                    if signal == 'bullish' and confidence >= 0.60 and atr_val > 0:
                        sl_distance = atr_val * stop_loss_atr_mult
                        entry_fill = self._friction_buy_price(current_price)
                        sl_price = entry_fill - sl_distance
                        tp_price = entry_fill + (sl_distance * take_profit_mult)
                        risk_budget = capital * risk_per_trade_pct
                        qty = risk_budget / sl_distance if sl_distance > 0 else 0

                        # Cap position size to the configured max position pct.
                        # The 0.999 factor avoids float-precision edge cases
                        # where qty * price overshoots the cap by a tiny epsilon.
                        max_pos_value = capital * self._risk_config.max_position_pct
                        if qty > 0 and qty * entry_fill > max_pos_value:
                            qty = (max_pos_value / entry_fill) * 0.999

                        risk_res = self._assess_buy_with_risk(
                            pair=pair,
                            current_bar=current_bar,
                            entry_fill=entry_fill,
                            atr_val=atr_val,
                            sl_distance=sl_distance,
                            tp_price=tp_price,
                            confidence=confidence,
                            capital=capital,
                        )
                        if risk_res is not None:
                            if not risk_res.approved:
                                qty = 0.0
                            else:
                                qty_rm = risk_res.position_size_qty
                                if qty_rm <= 0 and risk_res.position_size_usd > 0:
                                    qty_rm = risk_res.position_size_usd / entry_fill
                                qty = qty_rm
                                if qty * entry_fill > max_pos_value:
                                    qty = (max_pos_value / entry_fill) * 0.999

                        if qty > 0 and qty * entry_fill <= max_pos_value:
                            entry_value = Decimal(str(entry_fill)) * Decimal(str(qty))
                            entry_fee = float(calculate_fees(entry_value, entry_type='maker').entry_fee_usd)
                            capital -= entry_fee
                            position = {
                                'entry_price': entry_fill,
                                'qty': qty,
                                'sl': sl_price,
                                'tp': tp_price,
                                'strategy': 'trend_following',
                                'bar': i,
                                'entry_fee': entry_fee,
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
                        _quiet=_quiet,
                    )
                    if signal.action == 'BUY' and atr_val > 0:
                        sl_distance = atr_val * stop_loss_atr_mult
                        entry_fill = self._friction_buy_price(current_price)
                        sl_price = entry_fill - sl_distance
                        tp_price = params.get('bb_middle') or (entry_fill + sl_distance * take_profit_mult)
                        # Replicate the live MR guard: reject entries where
                        # the mean-reversion target (BB middle) is at or
                        # below entry -- that's a guaranteed-loss setup.
                        if tp_price <= entry_fill:
                            qty = 0.0
                        else:
                            risk_budget = capital * risk_per_trade_pct * 0.5  # half size
                            qty = risk_budget / sl_distance if sl_distance > 0 else 0

                        # Cap position size to half the configured max position pct
                        # (MR is a half-size strategy). The 0.999 factor avoids
                        # float-precision edge cases.
                        max_mr_value = capital * (self._risk_config.max_position_pct * 0.5)
                        if qty > 0 and qty * entry_fill > max_mr_value:
                            qty = (max_mr_value / entry_fill) * 0.999

                        risk_res = self._assess_buy_with_risk(
                            pair=pair,
                            current_bar=current_bar,
                            entry_fill=entry_fill,
                            atr_val=atr_val,
                            sl_distance=sl_distance,
                            tp_price=tp_price,
                            confidence=self.MR_DEFAULT_CONFIDENCE,
                            capital=capital,
                        )
                        if risk_res is not None:
                            if not risk_res.approved:
                                qty = 0.0
                            else:
                                qty_rm = risk_res.position_size_qty
                                if qty_rm <= 0 and risk_res.position_size_usd > 0:
                                    qty_rm = risk_res.position_size_usd / entry_fill
                                qty = qty_rm
                                if qty * entry_fill > max_mr_value:
                                    qty = (max_mr_value / entry_fill) * 0.999

                        if qty > 0 and qty * entry_fill <= max_mr_value:
                            entry_value = Decimal(str(entry_fill)) * Decimal(str(qty))
                            entry_fee = float(calculate_fees(entry_value, entry_type='maker').entry_fee_usd)
                            capital -= entry_fee
                            position = {
                                'entry_price': entry_fill,
                                'qty': qty,
                                'sl': sl_price,
                                'tp': tp_price,
                                'strategy': 'mean_reversion',
                                'bar': i,
                                'entry_fee': entry_fee,
                            }
                            strategy_counts['mean_reversion'] = strategy_counts.get('mean_reversion', 0) + 1

                elif strategy == 'grid_trading':
                    # Grid simulation: buy-low/sell-high within ATR-spaced levels.
                    # Triggers when a bar's intraday RANGE covers a spacing
                    # step -- more faithful to a real grid than bar-to-bar
                    # closes, which underestimate fills.
                    #
                    # Spacing uses ``strategy.grid.spacing_atr_mult`` from the
                    # ParameterStore (default 0.5) so backtest and live agree
                    # on grid geometry.
                    donchian = indicators.get('donchian_20')
                    if donchian and atr_val > 0 and len(window) >= 2:
                        grid_spacing_mult = 0.5
                        if self._param_store is not None:
                            try:
                                grid_spacing_mult = float(
                                    self._param_store.get_float(
                                        'strategy.grid.spacing_atr_mult', 0.5
                                    )
                                )
                            except Exception:
                                grid_spacing_mult = 0.5
                        spacing = atr_val * grid_spacing_mult
                        bar_range = current_high - current_low

                        if spacing > 0 and bar_range >= spacing:
                            grid_entry = self._friction_buy_price(current_price)
                            grid_exit = self._friction_sell_price(current_price + spacing)
                            grid_profit_per_unit = grid_exit - grid_entry

                            risk_budget = capital * risk_per_trade_pct
                            grid_qty = risk_budget / grid_entry if grid_entry > 0 else 0

                            # Cap grid position size using the configured max
                            # position pct, scaled down for grid (quarter size).
                            max_grid_value = capital * (self._risk_config.max_position_pct * 0.25)
                            if grid_qty > 0 and grid_qty * grid_entry > max_grid_value:
                                grid_qty = (max_grid_value / grid_entry) * 0.999

                            if grid_qty > 0:
                                grid_entry_value = Decimal(str(grid_entry)) * Decimal(str(grid_qty))
                                grid_exit_value = Decimal(str(grid_exit)) * Decimal(str(grid_qty))
                                entry_fee = float(calculate_fees(grid_entry_value, entry_type='maker').entry_fee_usd)
                                exit_fee = float(calculate_fees(Decimal(str(grid_exit_value)), exit_type='taker').exit_fee_usd)
                                fee_cost = Decimal(str(entry_fee)) + Decimal(str(exit_fee))
                                gross_pnl = grid_profit_per_unit * grid_qty
                                net_pnl = gross_pnl - float(fee_cost)

                                # Execute all grid fills -- live grids commit
                                # to the fill at placement, so the backtest
                                # must not retro-filter on profitability.
                                # Negative net_pnl reflects spacing < 2*fees.
                                capital += net_pnl
                                entry_cost_with_fee = float(grid_entry_value) + entry_fee
                                trade = BacktestTrade(
                                    entry_bar=i,
                                    exit_bar=i,
                                    entry_price=grid_entry,
                                    exit_price=grid_exit,
                                    side='buy',
                                    quantity=grid_qty,
                                    strategy='grid_trading',
                                    pnl_usd=net_pnl,
                                    pnl_pct=(net_pnl / entry_cost_with_fee) * 100 if entry_cost_with_fee > 0 else 0,
                                    reason='GRID_FILL',
                                )
                                trades.append(trade)
                                strategy_counts['grid_trading'] = strategy_counts.get('grid_trading', 0) + 1

                # cash_preservation: do nothing

            # Track equity (mark-to-market at realistic exit price, net of fees)
            pos_value = 0
            if position is not None:
                mtm_exit_price = self._friction_sell_price(current_price)
                mtm_exit_value = Decimal(str(mtm_exit_price)) * Decimal(str(position['qty']))
                mtm_exit_fee = float(calculate_fees(mtm_exit_value, exit_type='taker').exit_fee_usd)
                pos_value = (mtm_exit_price - position['entry_price']) * position['qty'] - mtm_exit_fee
            equity_curve.append(capital + pos_value)
            peak_capital = max(peak_capital, capital + pos_value)

        # Close any remaining position at last bar's close
        if position is not None:
            last_raw = ohlcv_data[-1][4]
            last_price = self._friction_sell_price(last_raw)
            end_exit_value = Decimal(str(last_price)) * Decimal(str(position['qty']))
            end_exit_fee = float(calculate_fees(end_exit_value, exit_type='taker').exit_fee_usd)
            pnl_usd = (last_price - position['entry_price']) * position['qty'] - end_exit_fee
            entry_cost = position['entry_price'] * position['qty']
            entry_cost_with_fee = entry_cost + position.get('entry_fee', 0.0)
            pnl_pct = pnl_usd / entry_cost_with_fee * 100 if entry_cost_with_fee > 0 else 0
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

        # Derive bars-per-year from actual candle spacing for accurate Sharpe
        periods_per_year = self._detect_periods_per_year(ohlcv_data)

        return self._compute_results(pair, trades, equity_curve, strategy_counts, _quiet=_quiet, periods_per_year=periods_per_year)

    def _compute_results(
        self,
        pair: str,
        trades: List[BacktestTrade],
        equity_curve: List[float],
        strategy_counts: Dict[str, int],
        _quiet: bool = False,
        periods_per_year: float = 365 * 24,
    ) -> BacktestResult:
        """Compute aggregate performance metrics from trade list.

        Args:
            pair: Trading pair name.
            trades: List of completed backtested trades.
            equity_curve: List of equity values at each bar.
            strategy_counts: Map of strategy -> trade count.
            periods_per_year: Number of bars per year for Sharpe annualization.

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

        # Sharpe ratio (annualized, timeframe derived from data)
        sharpe = self._sharpe_ratio(equity_curve, periods_per_year=periods_per_year)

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

        if not _quiet:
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
    def _detect_periods_per_year(ohlcv_data: List[List[float]]) -> float:
        """Detect candle timeframe from OHLCV timestamps and return bars per year.

        Examines the median interval between consecutive candles to determine
        the timeframe, then maps to the correct annualization factor.

        Falls back to hourly (365*24 = 8760) if detection fails.
        """
        if len(ohlcv_data) < 3:
            return 365.0 * 24

        # Sample intervals from the first 20 candles (enough to detect)
        sample = ohlcv_data[:min(20, len(ohlcv_data))]
        intervals_ms = []
        for j in range(1, len(sample)):
            delta = sample[j][0] - sample[j - 1][0]
            if delta > 0:
                intervals_ms.append(delta)

        if not intervals_ms:
            return 365.0 * 24

        median_ms = sorted(intervals_ms)[len(intervals_ms) // 2]
        median_hours = median_ms / (1000 * 3600)

        # Map to standard Kraken timeframes
        # 1m=0.017h, 5m=0.083h, 15m=0.25h, 30m=0.5h, 1h=1, 4h=4, 1d=24, 1w=168
        hours_per_year = 365.25 * 24
        periods = hours_per_year / median_hours if median_hours > 0 else 365.0 * 24
        return periods

    @staticmethod
    def _sharpe_ratio(
        equity_curve: List[float],
        risk_free_rate: float = 0.05,
        periods_per_year: float = 365 * 24,
    ) -> float:
        """Calculate annualized Sharpe ratio from equity curve.

        Args:
            equity_curve: List of portfolio values over time.
            risk_free_rate: Annual risk-free rate (default 5%).
            periods_per_year: Number of bars per year for annualization.
                Detected automatically from OHLCV timestamps in run().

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

        # Include lookback overlap so the test set has enough history for
        # indicator warm-up. Only bars after split_idx are "new" test bars.
        test_start = max(0, split_idx - self.MIN_LOOKBACK)
        test_data = ohlcv_data[test_start:]
        actual_test_bars = len(ohlcv_data) - split_idx

        if len(train_data) < self.MIN_LOOKBACK or actual_test_bars < 20:
            logger.warning(
                f"{Colors.WARNING}[Backtest]{Colors.RESET} "
                f"Insufficient data for walk-forward: "
                f"train={len(train_data)}, test={actual_test_bars} tradeable bars"
            )
            return {'best_params': None, 'train_result': None, 'test_result': None}

        # Generate all parameter combinations
        risk_values = param_grid.get('risk_per_trade_pct', [0.02])
        sl_values = param_grid.get('stop_loss_atr_mult', [2.0])
        tp_values = param_grid.get('take_profit_mult', [2.5])

        best_sharpe = float('-inf')
        best_params = {}
        all_results = []

        combo_count = len(risk_values) * len(sl_values) * len(tp_values)
        logger.info(
            f"{Colors.INFO}[Backtest]{Colors.RESET} "
            f"Walk-forward: testing {combo_count} "
            f"parameter combinations on {len(train_data)} training bars "
            f"({actual_test_bars} test bars)..."
        )

        for risk_pct in risk_values:
            for sl_mult in sl_values:
                for tp_mult in tp_values:
                    result = await self.run(
                        train_data, pair,
                        risk_per_trade_pct=risk_pct,
                        stop_loss_atr_mult=sl_mult,
                        take_profit_mult=tp_mult,
                        _quiet=True,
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

        # Validate on test set. The test data carries MIN_LOOKBACK bars of
        # overlap from the training region for indicator warm-up; emit
        # trades only from the new (post-split) region so train bars don't
        # contaminate out-of-sample metrics.
        train_result = await self.run(
            train_data, pair, **best_params,
        )
        test_trade_start = self.MIN_LOOKBACK  # skip the warm-up overlap
        test_result = await self.run(
            test_data, pair, trade_start_index=test_trade_start, **best_params,
        )

        # Check for overfitting. The 0.5x ratio only makes sense when train
        # Sharpe is positive; for a negative train Sharpe, multiplying by 0.5
        # inverts the comparison. Fall back to a simple "test worse than train"
        # check when train is non-positive.
        overfit = False
        if train_result.sharpe_ratio > 0:
            if test_result.sharpe_ratio < train_result.sharpe_ratio * 0.5:
                overfit = True
        else:
            if test_result.sharpe_ratio < train_result.sharpe_ratio:
                overfit = True
        if overfit:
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
