"""Parametric backtester — hypotheses A, B, C.

Encodes three on-chain gating hypotheses on the same EMA regime loop:

  B — Regime-only (baseline): pure EMA stack, no on-chain override.
  A — Supply-gated: when supply_in_profit < 50% for 6+ consecutive bars,
      override cash_preservation → accumulation entry.
  C — MVRV-gated: when MVRV < 1 for 6+ consecutive bars,
      override cash_preservation → accumulation entry.

Usage (standalone or via run_backtest.py):
    from backtester_core import Backtester, BacktestResult
    bt = Backtester(hypothesis='A')
    result = bt.run(ohlcv_data, on_chain_series=supply_series)

Dependencies: technical_analysis, mean_reversion_strategy, strategy_engine
  — copy from godzillabot/services/ or set PYTHONPATH to include that dir.
  death_cross_truncate.py must be importable from the same directory.
"""

from __future__ import annotations

import logging
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Any

import numpy as np

# Try production package first; fall back to local copies in Research/ dir.
try:
    from godzillabot.services.technical_analysis import analyze_pair
    from godzillabot.services.mean_reversion_strategy import MeanReversionStrategy
    from godzillabot.services.strategy_engine import StrategyEngine
except ImportError:
    from technical_analysis import analyze_pair          # type: ignore
    from mean_reversion_strategy import MeanReversionStrategy  # type: ignore
    from strategy_engine import StrategyEngine           # type: ignore

logger = logging.getLogger(__name__)

TIMEFRAME = "1w"
MIN_LOOKBACK = 52          # 1 year of weekly bars for indicator warmup
ACCUMULATION_BARS_MIN = 6  # consecutive on-chain threshold bars before override fires
ACCUMULATION_CAP_PCT = 0.025  # max 2.5% of capital per accumulation entry

# Per-hypothesis on-chain thresholds
_THRESHOLDS = {
    "A": ("supply_in_profit_pct", 50.0, "lt"),  # supply < 50% → accumulate
    "C": ("mvrv", 1.0, "lt"),                    # MVRV   < 1   → accumulate
}


# ---------------------------------------------------------------------------
# Minimal inline config (avoids shared/config_stub.py dependency)
# ---------------------------------------------------------------------------

@dataclass
class RiskConfig:
    max_position_pct: float = 0.10
    stop_loss_atr_multiplier: float = 2.0
    risk_per_trade_pct: float = 0.02
    trailing_stop_atr_multiplier: float = 1.5


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class BacktestTrade:
    entry_bar: int
    exit_bar: int
    entry_price: float
    exit_price: float
    quantity: float
    strategy: str
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    reason: str = ""


@dataclass
class BacktestResult:
    hypothesis: str
    pair: str
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    total_pnl_pct: float = 0.0
    avg_win_pct: float = 0.0
    avg_loss_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: float = 0.0
    profit_factor: float = 0.0
    initial_capital: float = 0.0
    final_capital: float = 0.0
    bars_tested: int = 0
    strategy_distribution: Dict[str, int] = field(default_factory=dict)
    pnl_by_strategy: Dict[str, float] = field(default_factory=dict)
    eod_exit_pnl_usd: float = 0.0
    eod_exit_trades: int = 0

    def summary(self) -> str:
        label = {"A": "Supply-gated", "B": "Regime-only", "C": "MVRV-gated"}.get(
            self.hypothesis, self.hypothesis
        )
        lines = [
            "=" * 60,
            f"  {self.pair} | Hypothesis {self.hypothesis}: {label}",
            "=" * 60,
            f"  Capital: ${self.initial_capital:,.0f} → ${self.final_capital:,.0f} ({self.total_pnl_pct:+.1f}%)",
            f"  Trades: {self.total_trades}  Win rate: {self.win_rate:.0%}",
            f"  Profit factor: {self.profit_factor:.2f}  Sharpe: {self.sharpe_ratio:.2f}",
            f"  Max drawdown: {self.max_drawdown_pct:.1%}  Bars: {self.bars_tested}",
        ]
        if self.strategy_distribution:
            lines.append("  Strategy mix: " + ", ".join(
                f"{s}:{n}" for s, n in sorted(self.strategy_distribution.items())
            ))
        lines.append("=" * 60)
        return "\n".join(lines)

    def as_dict(self) -> dict:
        return {
            "hypothesis": self.hypothesis,
            "pair": self.pair,
            "total_return_pct": round(self.total_pnl_pct, 4),
            "sharpe_ratio": round(self.sharpe_ratio, 4),
            "max_drawdown_pct": round(self.max_drawdown_pct, 4),
            "win_rate": round(self.win_rate, 4),
            "profit_factor": round(self.profit_factor, 4),
            "total_trades": self.total_trades,
            "strategy_distribution": self.strategy_distribution,
            "pnl_by_strategy": {k: round(v, 4) for k, v in self.pnl_by_strategy.items()},
            "initial_capital": self.initial_capital,
            "final_capital": round(self.final_capital, 4),
            "bars_tested": self.bars_tested,
            "eod_exit_pnl_usd": round(self.eod_exit_pnl_usd, 4),
            "eod_exit_trades": self.eod_exit_trades,
        }


# ---------------------------------------------------------------------------
# Backtester
# ---------------------------------------------------------------------------

class Backtester:
    """Single backtesting loop parameterised by hypothesis.

    Parameters
    ----------
    hypothesis : 'A' | 'B' | 'C'
        Which on-chain gating hypothesis to test.
    initial_capital : float
        Starting capital in USD.
    """

    def __init__(
        self,
        hypothesis: str = "B",
        initial_capital: float = 10_000.0,
        risk_config: Optional[RiskConfig] = None,
    ):
        if hypothesis not in ("A", "B", "C"):
            raise ValueError(f"hypothesis must be 'A', 'B', or 'C'; got '{hypothesis}'")
        self.hypothesis = hypothesis
        self._initial_capital = initial_capital
        self._rc = risk_config or RiskConfig()
        self._strategy_engine = StrategyEngine()
        self._mean_reversion = MeanReversionStrategy()

    # ------------------------------------------------------------------
    # On-chain gate helpers
    # ------------------------------------------------------------------

    def _apply_hypothesis_gate(
        self,
        strategy: str,
        on_chain_series: Optional[List[float]],
        bar_idx: int,
    ) -> str:
        """Return possibly-overridden strategy based on hypothesis gate."""
        if self.hypothesis == "B" or on_chain_series is None:
            return strategy
        if strategy != "cash_preservation":
            return strategy

        field_name, threshold, direction = _THRESHOLDS[self.hypothesis]
        # Require ACCUMULATION_BARS_MIN consecutive bars meeting the threshold
        if bar_idx < ACCUMULATION_BARS_MIN - 1:
            return strategy
        for k in range(ACCUMULATION_BARS_MIN):
            val = on_chain_series[bar_idx - k] if (bar_idx - k) < len(on_chain_series) else None
            if val is None or (val != val):  # None or NaN
                return strategy
            if direction == "lt" and val >= threshold:
                return strategy
        return "accumulation"

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    def run(
        self,
        ohlcv_data: List[List[float]],
        pair: str = "BTC/USD",
        on_chain_series: Optional[List[float]] = None,
        stop_loss_atr_mult: float = 2.0,
        take_profit_mult: float = 2.5,
        segment_mode: Optional[str] = None,
    ) -> BacktestResult:
        """Run backtest.

        Parameters
        ----------
        ohlcv_data : list of [ts, open, high, low, close, volume]
        on_chain_series : per-bar on-chain values aligned to ohlcv_data
            (supply_in_profit_pct for A, mvrv for C). Ignored for B.
        segment_mode : restrict to one strategy type for segment analysis.
        """
        if on_chain_series is not None and len(on_chain_series) != len(ohlcv_data):
            logger.warning("on_chain_series length mismatch — ignoring")
            on_chain_series = None

        if len(ohlcv_data) < MIN_LOOKBACK:
            return BacktestResult(
                hypothesis=self.hypothesis, pair=pair,
                initial_capital=self._initial_capital,
            )

        risk_per_trade = self._rc.risk_per_trade_pct
        capital = self._initial_capital
        position: Optional[Dict[str, Any]] = None
        grid_inventory: List[Dict[str, Any]] = []
        trades: List[BacktestTrade] = []
        equity_curve = [capital]
        strategy_counts: Dict[str, int] = {}

        for i in range(MIN_LOOKBACK, len(ohlcv_data)):
            window = ohlcv_data[: i + 1]
            bar = window[-1]
            price = bar[4]
            high = bar[2]
            low = bar[3]

            # ── Exit check ───────────────────────────────────────────
            if position is not None:
                exit_price = None
                reason = ""
                if low <= position["sl"]:
                    exit_price, reason = position["sl"], "SL"
                elif high >= position["tp"]:
                    exit_price, reason = position["tp"], "TP"
                elif position["strategy"] == "accumulation":
                    exit_price, reason = position["tp"], "TP"
                elif position["strategy"] == "mean_reversion":
                    analysis = analyze_pair(window, timeframe=TIMEFRAME)
                    bb = analysis.get("indicators", {}).get("bollinger")
                    mid = position["tp"]
                    if bb and getattr(bb, "details", None):
                        mid = bb.details.get("middle", mid)
                    if price >= mid:
                        exit_price, reason = price, "MR_TARGET"

                if exit_price is not None:
                    pnl = (exit_price - position["entry"]) * position["qty"]
                    pnl_pct = (exit_price - position["entry"]) / position["entry"] * 100
                    capital += pnl
                    trades.append(BacktestTrade(
                        entry_bar=position["bar"], exit_bar=i,
                        entry_price=position["entry"], exit_price=exit_price,
                        quantity=position["qty"], strategy=position["strategy"],
                        pnl_usd=pnl, pnl_pct=pnl_pct, reason=reason,
                    ))
                    position = None

            # ── Entry logic ──────────────────────────────────────────
            if position is None:
                analysis = analyze_pair(window, timeframe=TIMEFRAME)
                regime = analysis.get("regime", "unknown")
                raw_strategy = self._strategy_engine.select_strategy(regime, analysis)
                strategy = self._apply_hypothesis_gate(raw_strategy, on_chain_series, i)

                indicators = analysis.get("indicators", {})
                atr = indicators.get("atr")
                atr_val = atr if isinstance(atr, (int, float)) else 0.0

                # ─ Trend following ─
                if (strategy == "trend_following"
                        and atr_val > 0
                        and (segment_mode is None or segment_mode == "trend_following")):
                    if (analysis.get("signal") == "bullish"
                            and analysis.get("confidence", 0) >= 0.70
                            and regime not in ("consolidating", "ranging")):
                        sl_d = atr_val * stop_loss_atr_mult
                        qty = min(
                            (capital * risk_per_trade) / sl_d,
                            (capital * 0.10) / price,
                        ) * 0.999
                        if qty > 0 and qty * price <= capital * 0.10:
                            position = {"entry": price, "qty": qty,
                                        "sl": price - sl_d,
                                        "tp": price + sl_d * take_profit_mult,
                                        "strategy": "trend_following", "bar": i}
                            strategy_counts["trend_following"] = strategy_counts.get("trend_following", 0) + 1

                # ─ Accumulation (hypothesis A / C override) ─
                elif (strategy == "accumulation"
                        and atr_val > 0
                        and (segment_mode is None or segment_mode == "accumulation")):
                    sl_d = atr_val * stop_loss_atr_mult
                    qty = min(
                        (capital * risk_per_trade * 0.5) / sl_d,
                        (capital * ACCUMULATION_CAP_PCT) / price,
                    ) * 0.999
                    if qty > 0 and qty * price <= capital * ACCUMULATION_CAP_PCT:
                        position = {"entry": price, "qty": qty,
                                    "sl": price - sl_d,
                                    "tp": price + sl_d * take_profit_mult,
                                    "strategy": "accumulation", "bar": i}
                        strategy_counts["accumulation"] = strategy_counts.get("accumulation", 0) + 1

                # ─ Mean reversion ─
                elif (strategy == "mean_reversion"
                        and (segment_mode is None or segment_mode == "mean_reversion")):
                    params = self._strategy_engine.get_strategy_params(strategy, analysis)
                    sig = self._mean_reversion.evaluate(
                        current_price=price,
                        rsi=params.get("rsi", 50),
                        bb_pct_b=params.get("bb_pct_b", 0.5),
                        bb_middle=params.get("bb_middle") or price,
                        volume_ratio=params.get("volume_ratio", 1.0),
                    )
                    if sig.action == "BUY":
                        sl_d = price * 0.02
                        qty = min(
                            (capital * risk_per_trade * 0.5) / sl_d,
                            (capital * 0.10) / price,
                        ) * 0.999
                        tp = params.get("bb_middle") or (price * 1.02)
                        if qty > 0 and qty * price <= capital * 0.10:
                            position = {"entry": price, "qty": qty,
                                        "sl": price - sl_d, "tp": tp,
                                        "strategy": "mean_reversion", "bar": i}
                            strategy_counts["mean_reversion"] = strategy_counts.get("mean_reversion", 0) + 1

                # ─ Grid trading ─
                elif (strategy == "grid_trading"
                        and atr_val > 0
                        and (segment_mode is None or segment_mode == "grid_trading")):
                    spacing = atr_val * 0.5
                    min_profit = spacing * 0.3
                    grid_qty = min(capital * 0.02 / price, capital * 0.10 / price)
                    inv_val = sum(lot["entry"] * lot["qty"] for lot in grid_inventory)
                    if len(window) > 1 and grid_qty > 0:
                        prev_close = window[-2][4]
                        to_remove = []
                        for idx, lot in enumerate(grid_inventory):
                            if price >= lot["entry"] + min_profit:
                                pnl = (price - lot["entry"]) * lot["qty"]
                                pnl_pct = (price - lot["entry"]) / lot["entry"] * 100
                                capital += pnl
                                trades.append(BacktestTrade(
                                    entry_bar=lot.get("bar", i), exit_bar=i,
                                    entry_price=lot["entry"], exit_price=price,
                                    quantity=lot["qty"], strategy="grid_trading",
                                    pnl_usd=pnl, pnl_pct=pnl_pct, reason="GRID_FILL",
                                ))
                                strategy_counts["grid_trading"] = strategy_counts.get("grid_trading", 0) + 1
                                to_remove.append(idx)
                        for idx in reversed(to_remove):
                            grid_inventory.pop(idx)
                        inv_val = sum(lot["entry"] * lot["qty"] for lot in grid_inventory)
                        if (price < prev_close - spacing
                                and inv_val + grid_qty * price <= capital * 0.10
                                and capital >= grid_qty * price):
                            capital -= grid_qty * price
                            grid_inventory.append({"entry": price, "qty": grid_qty, "bar": i})

            # ── EOD flush (second-to-last bar) ───────────────────────
            if i == len(ohlcv_data) - 2:
                for item in ([position] if position else []) + grid_inventory:
                    pnl = (price - item["entry"]) * item["qty"]
                    pnl_pct = (price - item["entry"]) / item["entry"] * 100
                    capital += pnl
                    trades.append(BacktestTrade(
                        entry_bar=item.get("bar", i), exit_bar=i,
                        entry_price=item["entry"], exit_price=price,
                        quantity=item["qty"],
                        strategy=item.get("strategy", "grid_trading"),
                        pnl_usd=pnl, pnl_pct=pnl_pct,
                        reason="DEATH_CROSS_CIRCUIT_BREAKER",
                    ))
                    s = item.get("strategy", "grid_trading")
                    strategy_counts[s] = strategy_counts.get(s, 0) + 1
                position = None
                grid_inventory.clear()

            pos_val = (price - position["entry"]) * position["qty"] if position else 0
            pos_val += sum((price - lot["entry"]) * lot["qty"] for lot in grid_inventory)
            equity_curve.append(capital + pos_val)

        # Final EOD close
        last_price = ohlcv_data[-1][4]
        for item in ([position] if position else []) + grid_inventory:
            pnl = (last_price - item["entry"]) * item["qty"]
            pnl_pct = (last_price - item["entry"]) / item["entry"] * 100
            capital += pnl
            trades.append(BacktestTrade(
                entry_bar=item.get("bar", len(ohlcv_data) - 1),
                exit_bar=len(ohlcv_data) - 1,
                entry_price=item["entry"], exit_price=last_price,
                quantity=item["qty"],
                strategy=item.get("strategy", "grid_trading"),
                pnl_usd=pnl, pnl_pct=pnl_pct, reason="END_OF_DATA",
            ))

        return self._compute(pair, trades, equity_curve, strategy_counts)

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def _compute(
        self,
        pair: str,
        trades: List[BacktestTrade],
        equity: List[float],
        counts: Dict[str, int],
    ) -> BacktestResult:
        if not trades:
            return BacktestResult(
                hypothesis=self.hypothesis, pair=pair,
                initial_capital=self._initial_capital,
                final_capital=self._initial_capital,
                bars_tested=len(equity),
            )
        winners = [t for t in trades if t.pnl_usd > 0]
        losers = [t for t in trades if t.pnl_usd <= 0]
        total_wins = sum(t.pnl_usd for t in winners)
        total_losses = abs(sum(t.pnl_usd for t in losers))
        final = equity[-1] if equity else self._initial_capital
        eod_trades = [t for t in trades if "CIRCUIT_BREAKER" in t.reason or t.reason == "END_OF_DATA"]
        pnl_by_strat: Dict[str, float] = {}
        for t in trades:
            pnl_by_strat[t.strategy] = pnl_by_strat.get(t.strategy, 0.0) + t.pnl_usd
        return BacktestResult(
            hypothesis=self.hypothesis,
            pair=pair,
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=len(winners) / len(trades),
            total_pnl_pct=(final - self._initial_capital) / self._initial_capital * 100,
            avg_win_pct=(sum(t.pnl_pct for t in winners) / len(winners)) if winners else 0,
            avg_loss_pct=(sum(t.pnl_pct for t in losers) / len(losers)) if losers else 0,
            max_drawdown_pct=self._max_drawdown(equity),
            sharpe_ratio=self._sharpe(equity),
            profit_factor=(total_wins / total_losses) if total_losses > 0 else float("inf"),
            initial_capital=self._initial_capital,
            final_capital=final,
            bars_tested=len(equity),
            strategy_distribution=counts,
            pnl_by_strategy=pnl_by_strat,
            eod_exit_pnl_usd=sum(t.pnl_usd for t in eod_trades),
            eod_exit_trades=len(eod_trades),
        )

    @staticmethod
    def _max_drawdown(equity: List[float]) -> float:
        peak, max_dd = equity[0] if equity else 0, 0.0
        for v in equity:
            peak = max(peak, v)
            max_dd = max(max_dd, (peak - v) / peak if peak else 0)
        return max_dd

    @staticmethod
    def _sharpe(equity: List[float], rf: float = 0.05, periods: float = 52) -> float:
        if len(equity) < 3:
            return 0.0
        arr = np.array(equity, dtype=float)
        rets = np.diff(arr) / arr[:-1]
        std = np.std(rets, ddof=1)
        if std < 1e-8:
            return 0.0
        return float((np.mean(rets) - rf / periods) / std * math.sqrt(periods))
