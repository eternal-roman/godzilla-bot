"""True-Value High-Value (TVHV) backtester. Supply < 45% accumulation; sell when supply >= 60% and in profit; DCA 3-6 lots. Uses weekly (1w) for full range 2014-now."""

import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

import numpy as np

try:
    from godzillabot.services.technical_analysis import analyze_pair
    from godzillabot.services.strategy_engine import StrategyEngine
except ImportError:
    from technical_analysis import analyze_pair  # type: ignore
    from strategy_engine import StrategyEngine   # type: ignore

from dataclasses import dataclass as _dc

@_dc
class RiskConfig:
    stop_loss_atr_multiplier: float = 2.0
    risk_per_trade_pct: float = 0.02

logger = logging.getLogger(__name__)

TIMEFRAME = "1w"
SUPPLY_HIGH_VALUE_MAX = 45.0
SUPPLY_HIGH_VALUE_MIN = 0.0
SUPPLY_SELL_THRESHOLD_DEFAULT = 60.0
ACCUMULATION_SUPPLY_BARS_MIN = 6
ACCUMULATION_POSITION_CAP_PCT = 0.025
TAKE_PROFIT_MULT = 2.5
MAX_BUY_LOTS_DEFAULT = 6
MAX_SELL_TRANCHES_DEFAULT = 6


@dataclass
class BacktestTrade:
    entry_bar: int
    exit_bar: int
    entry_price: float
    exit_price: float
    side: str
    quantity: float
    strategy: str
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    reason: str = ""


@dataclass
class BacktestResult:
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
    pnl_by_strategy: Dict[str, float] = field(default_factory=dict)
    eod_exit_pnl_usd: float = 0.0
    eod_exit_trades: int = 0
    return_pct_excluding_eod: Optional[float] = None

    def summary(self) -> str:
        lines = [
            "=" * 60,
            f"  BACKTEST RESULTS: {self.pair} (Camp_TVHV True-Value High-Value)",
            "=" * 60,
            f"  Capital: ${self.initial_capital:,.2f} -> ${self.final_capital:,.2f} ({self.total_pnl_pct:+.1f}%)",
            f"  Trades: {self.total_trades} (W: {self.winning_trades} / L: {self.losing_trades})",
            f"  Win Rate: {self.win_rate:.1%}",
            f"  Avg Win: {self.avg_win_pct:+.2f}% | Avg Loss: {self.avg_loss_pct:+.2f}%",
            f"  Profit Factor: {self.profit_factor:.2f}",
            f"  Sharpe Ratio: {self.sharpe_ratio:.2f}",
            f"  Max Drawdown: {self.max_drawdown_pct:.1%}",
            f"  Bars Tested: {self.bars_tested}",
        ]
        if self.strategy_distribution:
            lines.append("  Strategy Usage:")
            for strat, count in sorted(self.strategy_distribution.items()):
                lines.append(f"    {strat}: {count} trades")
        lines.append("=" * 60)
        return "\n".join(lines)


class Backtester:
    MIN_LOOKBACK = 52  # 1 year of weekly bars for indicator warmup

    def __init__(
        self,
        strategy_engine: Optional[StrategyEngine] = None,
        risk_config: Optional[RiskConfig] = None,
        initial_capital: float = 10000.0,
    ):
        self._strategy_engine = strategy_engine or StrategyEngine()
        self._risk_config = risk_config or RiskConfig()
        self._initial_capital = initial_capital

    def run(
        self,
        ohlcv_data: List[List[float]],
        pair: str = "BTC/USD",
        risk_per_trade_pct: float = 0.02,
        take_profit_mult: float = TAKE_PROFIT_MULT,
        supply_series: Optional[List[float]] = None,
        true_value_series: Optional[List[float]] = None,
        use_true_value_filter: bool = False,
        supply_min: float = SUPPLY_HIGH_VALUE_MIN,
        supply_max: float = SUPPLY_HIGH_VALUE_MAX,
        supply_sell_threshold: float = SUPPLY_SELL_THRESHOLD_DEFAULT,
        max_buy_lots: int = MAX_BUY_LOTS_DEFAULT,
        max_sell_tranches: int = MAX_SELL_TRANCHES_DEFAULT,
        grid_slippage_pct: float = 0.0,
        truncate_to_last_supply_above: Optional[float] = None,
        grid_enabled: bool = False,
    ) -> BacktestResult:
        """
        TVHV rules: entry when supply < supply_max (45%); sell when supply >= supply_sell_threshold (60%)
        and in profit; no re-entry until supply < 45% again. DCA: up to max_buy_lots (3-6) lump buys,
        up to max_sell_tranches lump sells per cycle. No stop-loss for accumulation; exit TP, cycle-exit, or EOD. All lots closed at EOD.
        """
        if len(ohlcv_data) < self.MIN_LOOKBACK:
            logger.warning("Insufficient data: %d bars (need %d)", len(ohlcv_data), self.MIN_LOOKBACK)
            return BacktestResult(pair=pair, initial_capital=self._initial_capital)
        if supply_series is not None and len(supply_series) != len(ohlcv_data):
            supply_series = None
        if true_value_series is not None and len(true_value_series) != len(ohlcv_data):
            true_value_series = None

        if truncate_to_last_supply_above is not None and supply_series is not None:
            last_j = None
            for j in range(len(supply_series) - 1, -1, -1):
                s = supply_series[j]
                if s is not None and s == s and s >= truncate_to_last_supply_above:
                    last_j = j
                    break
            if last_j is not None and (last_j + 1) >= self.MIN_LOOKBACK:
                ohlcv_data = ohlcv_data[: last_j + 1]
                supply_series = supply_series[: last_j + 1]
                if true_value_series is not None:
                    true_value_series = true_value_series[: last_j + 1]
                logger.info("Truncated to last bar where supply >= %s: %d bars", truncate_to_last_supply_above, len(ohlcv_data))

        capital = self._initial_capital
        peak_capital = capital
        lots: List[Dict[str, Any]] = []
        grid_inventory: List[Dict[str, Any]] = []
        re_entry_allowed = True
        trades: List[BacktestTrade] = []
        equity_curve = [capital]
        strategy_counts: Dict[str, int] = {}

        for i in range(self.MIN_LOOKBACK, len(ohlcv_data)):
            window = ohlcv_data[: i + 1]
            current_bar = window[-1]
            current_price = current_bar[4]
            current_high = current_bar[2]
            current_low = current_bar[3]

            supply_pct = supply_series[i] if supply_series is not None and i < len(supply_series) else None
            supply_high_value = (
                supply_pct is not None
                and supply_pct == supply_pct
                and supply_min <= supply_pct < supply_max
            )
            true_val = true_value_series[i] if true_value_series is not None and i < len(true_value_series) else float("nan")
            above_floor = not use_true_value_filter or (true_val == true_val and current_price > true_val)

            accumulation_confirmed = False
            if supply_high_value and above_floor and supply_series is not None and i >= ACCUMULATION_SUPPLY_BARS_MIN - 1:
                all_in_range = True
                for k in range(ACCUMULATION_SUPPLY_BARS_MIN):
                    s = supply_series[i - k] if i - k < len(supply_series) else None
                    if s is None or (s != s) or s < supply_min or s >= supply_max:
                        all_in_range = False
                        break
                accumulation_confirmed = all_in_range

            # Re-entry: when flat and supply < 45%, allow new accumulation again
            if len(lots) == 0 and supply_pct is not None and supply_pct == supply_pct and supply_pct < supply_max:
                re_entry_allowed = True

            # Exit: 78% rule — sell one in-profit accumulation lot per bar when supply >= supply_sell_threshold
            if supply_series is not None and supply_pct is not None and supply_pct == supply_pct and supply_pct >= supply_sell_threshold:
                for idx, lot in enumerate(lots):
                    if lot.get("strategy") == "accumulation" and current_price > lot["entry_price"]:
                        exit_price = current_price
                        pnl_usd = (exit_price - lot["entry_price"]) * lot["qty"]
                        pnl_pct = (exit_price - lot["entry_price"]) / lot["entry_price"] * 100
                        capital += pnl_usd
                        trades.append(
                            BacktestTrade(
                                entry_bar=lot["bar"],
                                exit_bar=i,
                                entry_price=lot["entry_price"],
                                exit_price=exit_price,
                                side="buy",
                                quantity=lot["qty"],
                                strategy=lot["strategy"],
                                pnl_usd=pnl_usd,
                                pnl_pct=pnl_pct,
                                reason="CYCLE_EXIT_TAKE_PROFIT",
                            )
                        )
                        lots.pop(idx)
                        re_entry_allowed = False
                        break

            # Exit: TP / SL for remaining lots (accumulation: no SL so only TP)
            to_remove: List[int] = []
            for idx, lot in enumerate(lots):
                exit_price = None
                exit_reason = ""
                if lot.get("strategy") == "accumulation":
                    if current_high >= lot["tp"]:
                        exit_price = lot["tp"]
                        exit_reason = "TAKE_PROFIT"
                else:
                    if lot.get("sl") and current_low <= lot["sl"]:
                        exit_price = lot["sl"]
                        exit_reason = "STOP_LOSS"
                    elif current_high >= lot["tp"]:
                        exit_price = lot["tp"]
                        exit_reason = "TAKE_PROFIT"
                if exit_price is not None:
                    pnl_usd = (exit_price - lot["entry_price"]) * lot["qty"]
                    pnl_pct = (exit_price - lot["entry_price"]) / lot["entry_price"] * 100
                    capital += pnl_usd
                    trades.append(
                        BacktestTrade(
                            entry_bar=lot["bar"],
                            exit_bar=i,
                            entry_price=lot["entry_price"],
                            exit_price=exit_price,
                            side="buy",
                            quantity=lot["qty"],
                            strategy=lot["strategy"],
                            pnl_usd=pnl_usd,
                            pnl_pct=pnl_pct,
                            reason=exit_reason,
                        )
                    )
                    to_remove.append(idx)
            for idx in reversed(to_remove):
                lots.pop(idx)

            # Entry / add lot: supply < 45%, (re_entry_allowed if flat) or already have lots, up to max_buy_lots
            can_add = (
                len(lots) < max_buy_lots
                and (len(lots) > 0 or re_entry_allowed)
                and supply_high_value
                and above_floor
                and accumulation_confirmed
            )
            if can_add:
                analysis = analyze_pair(window, timeframe=TIMEFRAME)
                regime = analysis.get("regime", "unknown")
                strategy = self._strategy_engine.select_strategy(
                    regime, analysis, supply_high_value=accumulation_confirmed
                )
                indicators = analysis.get("indicators", {})
                atr_result = indicators.get("atr")
                atr_val = atr_result if isinstance(atr_result, (int, float)) else 0
                # When flat we need strategy == accumulation; when already in we're adding
                if (len(lots) > 0 or strategy == "accumulation") and atr_val > 0:
                    sl_distance = atr_val * 2.0
                    tp_price = current_price + (sl_distance * take_profit_mult)
                    risk_budget = capital * risk_per_trade_pct * 0.5
                    qty = risk_budget / sl_distance if sl_distance > 0 else 0
                    max_pos_value = capital * ACCUMULATION_POSITION_CAP_PCT
                    if qty > 0 and qty * current_price > max_pos_value:
                        qty = (max_pos_value / current_price) * 0.999
                    if qty > 0 and qty * current_price <= max_pos_value:
                        lots.append({
                            "entry_price": current_price,
                            "qty": qty,
                            "sl": 0.0,
                            "tp": tp_price,
                            "strategy": "accumulation",
                            "bar": i,
                        })
                        strategy_counts["accumulation"] = strategy_counts.get("accumulation", 0) + 1
            elif grid_enabled and len(lots) == 0:
                analysis = analyze_pair(window, timeframe=TIMEFRAME)
                regime = analysis.get("regime", "unknown")
                strategy = self._strategy_engine.select_strategy(
                    regime, analysis, supply_high_value=accumulation_confirmed
                )
                indicators = analysis.get("indicators", {})
                atr_result = indicators.get("atr")
                atr_val = atr_result if isinstance(atr_result, (int, float)) else 0
                if strategy == "grid_trading":
                    donchian = indicators.get("donchian_20") or indicators.get("donchian") or {}
                    if donchian and atr_val > 0:
                        spacing = atr_val * 0.5
                        min_profit_per_unit = spacing * 0.3 * (1.0 - grid_slippage_pct)
                        grid_qty = (capital * 0.02) / current_price if current_price > 0 else 0
                        max_inv_value = capital * 0.10
                        if len(window) > 1 and grid_qty > 0:
                            prev_close = window[-2][4]
                            current_inv_value = sum(lot["entry_price"] * lot["qty"] for lot in grid_inventory)
                            to_remove_grid: List[int] = []
                            for idx, lot in enumerate(grid_inventory):
                                if current_price >= lot["entry_price"] + min_profit_per_unit:
                                    exit_price = current_price
                                    pnl_usd = (exit_price - lot["entry_price"]) * lot["qty"]
                                    capital_before = capital
                                    capital += pnl_usd
                                    trades.append(
                                        BacktestTrade(
                                            entry_bar=i,
                                            exit_bar=i,
                                            entry_price=lot["entry_price"],
                                            exit_price=exit_price,
                                            side="buy",
                                            quantity=lot["qty"],
                                            strategy="grid_trading",
                                            pnl_usd=pnl_usd,
                                            pnl_pct=(pnl_usd / capital_before * 100) if capital_before > 0 else 0,
                                            reason="GRID_FILL",
                                        )
                                    )
                                    strategy_counts["grid_trading"] = strategy_counts.get("grid_trading", 0) + 1
                                    to_remove_grid.append(idx)
                            for idx in reversed(to_remove_grid):
                                grid_inventory.pop(idx)
                            if current_price < prev_close - spacing and (current_inv_value + grid_qty * current_price) <= max_inv_value and capital >= grid_qty * current_price:
                                capital -= grid_qty * current_price
                                grid_inventory.append({"entry_price": current_price, "qty": grid_qty, "bar": i})

            pos_value = sum((current_price - lot["entry_price"]) * lot["qty"] for lot in lots)
            pos_value += sum((current_price - lot["entry_price"]) * lot["qty"] for lot in grid_inventory)
            equity_curve.append(capital + pos_value)
            peak_capital = max(peak_capital, capital + pos_value)

            if i == len(ohlcv_data) - 2 and len(ohlcv_data) >= self.MIN_LOOKBACK + 2:
                for lot in lots:
                    pnl_usd = (current_price - lot["entry_price"]) * lot["qty"]
                    pnl_pct = (current_price - lot["entry_price"]) / lot["entry_price"] * 100
                    capital += pnl_usd
                    strat = lot["strategy"]
                    trades.append(
                        BacktestTrade(
                            entry_bar=lot["bar"],
                            exit_bar=i,
                            entry_price=lot["entry_price"],
                            exit_price=current_price,
                            side="buy",
                            quantity=lot["qty"],
                            strategy=strat,
                            pnl_usd=pnl_usd,
                            pnl_pct=pnl_pct,
                            reason="DEATH_CROSS_CIRCUIT_BREAKER",
                        )
                    )
                    strategy_counts[strat] = strategy_counts.get(strat, 0) + 1
                lots.clear()
                for lot in grid_inventory:
                    pnl_usd = (current_price - lot["entry_price"]) * lot["qty"]
                    pnl_pct = (current_price - lot["entry_price"]) / lot["entry_price"] * 100 if lot["entry_price"] > 0 else 0
                    capital += pnl_usd
                    trades.append(
                        BacktestTrade(
                            entry_bar=lot.get("bar", i),
                            exit_bar=i,
                            entry_price=lot["entry_price"],
                            exit_price=current_price,
                            side="buy",
                            quantity=lot["qty"],
                            strategy="grid_trading",
                            pnl_usd=pnl_usd,
                            pnl_pct=pnl_pct,
                            reason="DEATH_CROSS_CIRCUIT_BREAKER",
                        )
                    )
                    strategy_counts["grid_trading"] = strategy_counts.get("grid_trading", 0) + 1
                grid_inventory.clear()
                equity_curve[-1] = capital

        last_price = ohlcv_data[-1][4]
        for lot in lots:
            pnl_usd = (last_price - lot["entry_price"]) * lot["qty"]
            pnl_pct = (last_price - lot["entry_price"]) / lot["entry_price"] * 100
            capital += pnl_usd
            trades.append(
                BacktestTrade(
                    entry_bar=lot["bar"],
                    exit_bar=len(ohlcv_data) - 1,
                    entry_price=lot["entry_price"],
                    exit_price=last_price,
                    side="buy",
                    quantity=lot["qty"],
                    strategy=lot["strategy"],
                    pnl_usd=pnl_usd,
                    pnl_pct=pnl_pct,
                    reason="END_OF_DATA",
                )
            )
        for lot in grid_inventory:
            pnl_usd = (last_price - lot["entry_price"]) * lot["qty"]
            pnl_pct = (last_price - lot["entry_price"]) / lot["entry_price"] * 100 if lot["entry_price"] > 0 else 0
            capital += pnl_usd
            trades.append(
                BacktestTrade(
                    entry_bar=lot.get("bar", len(ohlcv_data) - 1),
                    exit_bar=len(ohlcv_data) - 1,
                    entry_price=lot["entry_price"],
                    exit_price=last_price,
                    side="buy",
                    quantity=lot["qty"],
                    strategy="grid_trading",
                    pnl_usd=pnl_usd,
                    pnl_pct=pnl_pct,
                    reason="GRID_EOD",
                )
            )
            strategy_counts["grid_trading"] = strategy_counts.get("grid_trading", 0) + 1

        return self._compute_results(pair, trades, equity_curve, strategy_counts)

    def _compute_results(
        self,
        pair: str,
        trades: List[BacktestTrade],
        equity_curve: List[float],
        strategy_counts: Dict[str, int],
    ) -> BacktestResult:
        if not trades:
            return BacktestResult(
                pair=pair,
                initial_capital=self._initial_capital,
                final_capital=self._initial_capital,
                bars_tested=len(equity_curve),
                equity_curve=equity_curve,
            )
        winners = [t for t in trades if t.pnl_usd > 0]
        losers = [t for t in trades if t.pnl_usd <= 0]
        total_wins = sum(t.pnl_usd for t in winners)
        total_losses = abs(sum(t.pnl_usd for t in losers))
        win_rate = len(winners) / len(trades)
        avg_win_pct = (sum(t.pnl_pct for t in winners) / len(winners)) if winners else 0
        avg_loss_pct = (sum(t.pnl_pct for t in losers) / len(losers)) if losers else 0
        profit_factor = (total_wins / total_losses) if total_losses > 0 else float("inf")
        max_dd = self._max_drawdown(equity_curve)
        sharpe = self._sharpe_ratio(equity_curve)
        final_capital = equity_curve[-1] if equity_curve else self._initial_capital
        total_pnl_pct = (final_capital - self._initial_capital) / self._initial_capital * 100 if self._initial_capital > 0 else 0
        pnl_by_strategy: Dict[str, float] = {}
        for t in trades:
            pnl_by_strategy[t.strategy] = pnl_by_strategy.get(t.strategy, 0.0) + t.pnl_usd
        eod_trades = [t for t in trades if t.reason in ("END_OF_DATA", "GRID_EOD", "DEATH_CROSS_CIRCUIT_BREAKER")]
        eod_exit_pnl_usd = sum(t.pnl_usd for t in eod_trades)
        eod_exit_trades_count = len(eod_trades)
        capital_before_eod = final_capital - eod_exit_pnl_usd
        return_pct_excluding_eod = (capital_before_eod - self._initial_capital) / self._initial_capital * 100 if self._initial_capital > 0 else None
        return BacktestResult(
            pair=pair,
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=win_rate,
            total_pnl_usd=final_capital - self._initial_capital,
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
            pnl_by_strategy=pnl_by_strategy,
            eod_exit_pnl_usd=eod_exit_pnl_usd,
            eod_exit_trades=eod_exit_trades_count,
            return_pct_excluding_eod=return_pct_excluding_eod,
        )

    @staticmethod
    def _max_drawdown(equity_curve: List[float]) -> float:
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
        periods_per_year: float = 52,
    ) -> float:
        if len(equity_curve) < 3:
            return 0.0
        arr = np.array(equity_curve, dtype=float)
        returns = np.diff(arr) / arr[:-1]
        if len(returns) == 0 or np.std(returns) == 0:
            return 0.0
        mean_return = np.mean(returns)
        std_return = np.std(returns, ddof=1)
        if std_return < 1e-8:
            return 0.0
        rf_per_period = risk_free_rate / periods_per_year
        sharpe = (mean_return - rf_per_period) / std_return
        annualized = float(sharpe * math.sqrt(periods_per_year))
        if mean_return > 0 and annualized < -10:
            return 0.0
        return annualized
