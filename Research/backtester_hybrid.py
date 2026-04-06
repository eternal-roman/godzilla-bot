"""Hybrid backtester: Hybrid A, B, C decision trees. Same entry/exit as other camps. Uses weekly (1w) for full range 2014-now."""

import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

import numpy as np

SEGMENT_MODES = ("trend_following", "mean_reversion", "accumulation", "grid_trading")

try:
    from godzillabot.services.technical_analysis import analyze_pair
    from godzillabot.services.strategy_engine import StrategyEngine
    from godzillabot.services.mean_reversion_strategy import MeanReversionStrategy
except ImportError:
    from technical_analysis import analyze_pair           # type: ignore
    from strategy_engine import StrategyEngine            # type: ignore
    from mean_reversion_strategy import MeanReversionStrategy  # type: ignore

from dataclasses import dataclass as _dc

@_dc
class RiskConfig:
    stop_loss_atr_multiplier: float = 2.0
    risk_per_trade_pct: float = 0.02

logger = logging.getLogger(__name__)

TIMEFRAME = "1w"
SUPPLY_THRESHOLD = 50.0
MVRV_ACCUMULATION = 1.0
MVRV_REDUCE = 2.4
ACCUMULATION_CAP_PCT = 0.025
ACCUMULATION_SUPPLY_BARS_MIN = 6
MVRV_ACCUMULATION_BARS_MIN = 6
RSI_ACCUMULATION_FLOOR = 25  # hybrid_a: no accumulation when RSI <= 25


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

    def summary(self, label: str = "Hybrid") -> str:
        lines = [
            "=" * 60,
            f"  BACKTEST RESULTS: {self.pair} ({label})",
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


class BacktesterHybrid:
    MIN_LOOKBACK = 52  # 1 year of weekly bars for indicator warmup

    def __init__(
        self,
        strategy_engine: Optional[StrategyEngine] = None,
        risk_config: Optional[RiskConfig] = None,
        initial_capital: float = 10000.0,
    ):
        self._strategy_engine = strategy_engine or StrategyEngine()
        self._mean_reversion = MeanReversionStrategy()
        self._risk_config = risk_config or RiskConfig()
        self._initial_capital = initial_capital

    def _effective_strategy(
        self,
        strategy_mode: str,
        regime: str,
        strategy: str,
        supply_pct: Optional[float],
        mvrv: Optional[float],
        rsi: float,
        supply_accumulation_confirmed: bool = True,
        mvrv_accumulation_confirmed: bool = True,
    ) -> str:
        supply_ok = supply_pct is not None and supply_pct == supply_pct and supply_pct < SUPPLY_THRESHOLD
        mvrv_accum = mvrv is not None and mvrv == mvrv and mvrv < MVRV_ACCUMULATION
        mvrv_high = mvrv is not None and mvrv == mvrv and mvrv > MVRV_REDUCE

        if strategy_mode == "hybrid_a":
            if regime == "strong_downtrend":
                if supply_ok and supply_accumulation_confirmed and rsi > RSI_ACCUMULATION_FLOOR:
                    return "accumulation"
                return "cash_preservation"
            return strategy
        if strategy_mode == "hybrid_b":
            if mvrv_accum and mvrv_accumulation_confirmed and regime in ("strong_downtrend", "downtrend"):
                return "accumulation"
            return strategy
        if strategy_mode == "hybrid_c":
            if regime == "strong_downtrend":
                return "cash_preservation"
            if supply_ok and (rsi < 30 or regime == "downtrend"):
                return "accumulation"
            return strategy
        return strategy

    def run(
        self,
        ohlcv_data: List[List[float]],
        pair: str = "BTC/USD",
        risk_per_trade_pct: float = 0.02,
        stop_loss_atr_mult: float = 2.0,
        take_profit_mult: float = 2.5,
        strategy_mode: str = "hybrid_a",
        supply_series: Optional[List[float]] = None,
        mvrv_series: Optional[List[float]] = None,
        grid_only: bool = False,
        segment_mode: Optional[str] = None,
        grid_slippage_pct: float = 0.0,
    ) -> BacktestResult:
        if segment_mode and segment_mode not in SEGMENT_MODES:
            raise ValueError("segment_mode must be one of %s or None" % (SEGMENT_MODES,))
        if len(ohlcv_data) < self.MIN_LOOKBACK:
            logger.warning("Insufficient data: %d bars (need %d)", len(ohlcv_data), self.MIN_LOOKBACK)
            return BacktestResult(pair=pair, initial_capital=self._initial_capital)
        if supply_series is not None and len(supply_series) != len(ohlcv_data):
            supply_series = None
        if mvrv_series is not None and len(mvrv_series) != len(ohlcv_data):
            mvrv_series = None
        capital = self._initial_capital
        position = None
        grid_inventory: List[Dict[str, Any]] = []
        trades: List[BacktestTrade] = []
        equity_curve = [capital]
        strategy_counts: Dict[str, int] = {}

        for i in range(self.MIN_LOOKBACK, len(ohlcv_data)):
            window = ohlcv_data[: i + 1]
            current_bar = window[-1]
            current_price = current_bar[4]
            current_high = current_bar[2]
            current_low = current_bar[3]
            supply_pct = supply_series[i] if supply_series and i < len(supply_series) else None
            mvrv = mvrv_series[i] if mvrv_series and i < len(mvrv_series) else None

            if position is not None:
                exit_price = None
                exit_reason = ""
                if current_low <= position["sl"]:
                    exit_price = position["sl"]
                    exit_reason = "STOP_LOSS"
                elif current_high >= position["tp"]:
                    exit_price = position["tp"]
                    exit_reason = "TAKE_PROFIT"
                elif position["strategy"] == "mean_reversion":
                    analysis = analyze_pair(window, timeframe=TIMEFRAME)
                    bb = analysis.get("indicators", {}).get("bollinger")
                    bb_middle = position["tp"]
                    if bb and getattr(bb, "details", None):
                        bb_middle = bb.details.get("middle", bb_middle)
                    if current_price >= bb_middle:
                        exit_price = current_price
                        exit_reason = "MR_TARGET"

                if exit_price is not None:
                    pnl_usd = (exit_price - position["entry_price"]) * position["qty"]
                    pnl_pct = (exit_price - position["entry_price"]) / position["entry_price"] * 100
                    capital += pnl_usd
                    trades.append(
                        BacktestTrade(
                            entry_bar=position["bar"],
                            exit_bar=i,
                            entry_price=position["entry_price"],
                            exit_price=exit_price,
                            side="buy",
                            quantity=position["qty"],
                            strategy=position["strategy"],
                            pnl_usd=pnl_usd,
                            pnl_pct=pnl_pct,
                            reason=exit_reason,
                        )
                    )
                    position = None

            if position is None:
                analysis = analyze_pair(window, timeframe=TIMEFRAME)
                regime = analysis.get("regime", "unknown")
                strategy = self._strategy_engine.select_strategy(regime, analysis)
                indicators = analysis.get("indicators", {})
                rsi_val = indicators.get("rsi")
                rsi = rsi_val.value if rsi_val else 50
                supply_accumulation_confirmed = True
                if strategy_mode == "hybrid_a" and supply_series is not None and i >= ACCUMULATION_SUPPLY_BARS_MIN - 1:
                    all_low = True
                    for k in range(ACCUMULATION_SUPPLY_BARS_MIN):
                        s = supply_series[i - k] if i - k < len(supply_series) else None
                        if s is None or (s != s) or s >= SUPPLY_THRESHOLD:
                            all_low = False
                            break
                    supply_accumulation_confirmed = all_low or (len(window) > 1 and current_bar[4] > window[-2][4])
                mvrv_accumulation_confirmed = True
                if strategy_mode == "hybrid_b" and mvrv_series is not None and i >= MVRV_ACCUMULATION_BARS_MIN - 1:
                    all_low = True
                    for k in range(MVRV_ACCUMULATION_BARS_MIN):
                        m = mvrv_series[i - k] if i - k < len(mvrv_series) else None
                        if m is None or (m != m) or m >= MVRV_ACCUMULATION:
                            all_low = False
                            break
                    mvrv_accumulation_confirmed = all_low
                strategy = self._effective_strategy(
                    strategy_mode, regime, strategy, supply_pct, mvrv, rsi,
                    supply_accumulation_confirmed=supply_accumulation_confirmed,
                    mvrv_accumulation_confirmed=mvrv_accumulation_confirmed,
                )
                atr_result = indicators.get("atr")
                atr_val = atr_result if isinstance(atr_result, (int, float)) else 0

                if strategy == "accumulation" and not grid_only and (segment_mode is None or segment_mode == "accumulation"):
                    if atr_val > 0:
                        sl_distance = atr_val * stop_loss_atr_mult
                        sl_price = current_price - sl_distance
                        tp_price = current_price + (sl_distance * take_profit_mult)
                        risk_budget = capital * risk_per_trade_pct * 0.5
                        qty = risk_budget / sl_distance if sl_distance > 0 else 0
                        max_pos_value = capital * ACCUMULATION_CAP_PCT
                        if qty > 0 and qty * current_price > max_pos_value:
                            qty = (max_pos_value / current_price) * 0.999
                        if qty > 0 and qty * current_price <= max_pos_value:
                            position = {
                                "entry_price": current_price,
                                "qty": qty,
                                "sl": sl_price,
                                "tp": tp_price,
                                "strategy": "accumulation",
                                "bar": i,
                            }
                            strategy_counts["accumulation"] = strategy_counts.get("accumulation", 0) + 1

                elif strategy == "trend_following" and not grid_only and (segment_mode is None or segment_mode == "trend_following"):
                    signal = analysis.get("signal", "neutral")
                    confidence = analysis.get("confidence", 0)
                    if (
                        signal == "bullish"
                        and confidence >= 0.70
                        and regime not in ("consolidating", "ranging")
                        and atr_val > 0
                    ):
                        sl_distance = atr_val * stop_loss_atr_mult
                        sl_price = current_price - sl_distance
                        tp_price = current_price + (sl_distance * take_profit_mult)
                        risk_budget = capital * risk_per_trade_pct
                        qty = risk_budget / sl_distance if sl_distance > 0 else 0
                        max_pos_value = capital * 0.10
                        if qty > 0 and qty * current_price > max_pos_value:
                            qty = (max_pos_value / current_price) * 0.999
                        if qty > 0 and qty * current_price <= max_pos_value:
                            position = {
                                "entry_price": current_price,
                                "qty": qty,
                                "sl": sl_price,
                                "tp": tp_price,
                                "strategy": "trend_following",
                                "bar": i,
                            }
                            strategy_counts["trend_following"] = strategy_counts.get("trend_following", 0) + 1

                elif strategy == "mean_reversion" and not grid_only and (segment_mode is None or segment_mode == "mean_reversion"):
                    params = self._strategy_engine.get_strategy_params(strategy, analysis)
                    sig = self._mean_reversion.evaluate(
                        current_price=current_price,
                        rsi=params.get("rsi", 50),
                        bb_pct_b=params.get("bb_pct_b", 0.5),
                        bb_middle=params.get("bb_middle") or current_price,
                        volume_ratio=params.get("volume_ratio", 1.0),
                    )
                    if sig.action == "BUY" and atr_val > 0:
                        sl_price = current_price * (1 - 0.02)
                        tp_price = params.get("bb_middle") or (current_price * 1.02)
                        risk_budget = capital * risk_per_trade_pct * 0.5
                        sl_dist = current_price - sl_price
                        qty = risk_budget / sl_dist if sl_dist > 0 else 0
                        max_mr_value = capital * 0.10
                        if qty > 0 and qty * current_price > max_mr_value:
                            qty = (max_mr_value / current_price) * 0.999
                        if qty > 0 and qty * current_price <= capital * 0.10:
                            position = {
                                "entry_price": current_price,
                                "qty": qty,
                                "sl": sl_price,
                                "tp": tp_price,
                                "strategy": "mean_reversion",
                                "bar": i,
                            }
                            strategy_counts["mean_reversion"] = strategy_counts.get("mean_reversion", 0) + 1

                elif strategy == "grid_trading" and (segment_mode is None or segment_mode == "grid_trading"):
                    donchian = indicators.get("donchian_20") or indicators.get("donchian") or {}
                    if donchian and atr_val > 0:
                        spacing = atr_val * 0.5
                        min_profit_per_unit = spacing * 0.3 * (1.0 - grid_slippage_pct)
                        grid_qty = (capital * 0.02) / current_price if current_price > 0 else 0
                        max_inv_value = capital * 0.10
                        if len(window) > 1 and grid_qty > 0:
                            prev_close = window[-2][4]
                            current_inv_value = sum(lot["entry_price"] * lot["qty"] for lot in grid_inventory)
                            to_remove: List[int] = []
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
                                    to_remove.append(idx)
                            for idx in reversed(to_remove):
                                grid_inventory.pop(idx)
                            if current_price < prev_close - spacing and (current_inv_value + grid_qty * current_price) <= max_inv_value and capital >= grid_qty * current_price:
                                capital -= grid_qty * current_price
                                grid_inventory.append({"entry_price": current_price, "qty": grid_qty, "bar": i})

            pos_value = (current_price - position["entry_price"]) * position["qty"] if position else 0
            pos_value += sum((current_price - lot["entry_price"]) * lot["qty"] for lot in grid_inventory)
            equity_curve.append(capital + pos_value)

            if i == len(ohlcv_data) - 2 and len(ohlcv_data) >= self.MIN_LOOKBACK + 2:
                if position is not None:
                    strat = position["strategy"]
                    pnl_usd = (current_price - position["entry_price"]) * position["qty"]
                    pnl_pct = (current_price - position["entry_price"]) / position["entry_price"] * 100
                    capital += pnl_usd
                    trades.append(
                        BacktestTrade(
                            entry_bar=position["bar"],
                            exit_bar=i,
                            entry_price=position["entry_price"],
                            exit_price=current_price,
                            side="buy",
                            quantity=position["qty"],
                            strategy=strat,
                            pnl_usd=pnl_usd,
                            pnl_pct=pnl_pct,
                            reason="DEATH_CROSS_CIRCUIT_BREAKER",
                        )
                    )
                    strategy_counts[strat] = strategy_counts.get(strat, 0) + 1
                    position = None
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
        if position is not None:
            pnl_usd = (last_price - position["entry_price"]) * position["qty"]
            pnl_pct = (last_price - position["entry_price"]) / position["entry_price"] * 100
            capital += pnl_usd
            trades.append(
                BacktestTrade(
                    entry_bar=position["bar"],
                    exit_bar=len(ohlcv_data) - 1,
                    entry_price=position["entry_price"],
                    exit_price=last_price,
                    side="buy",
                    quantity=position["qty"],
                    strategy=position["strategy"],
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
