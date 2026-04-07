"""Trade journal and learning system.

Records every AI decision, tracks outcomes, and computes rolling
performance metrics. This is the memory that drives iterative improvement.
"""

import json
import logging
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from persistence.database import Database
from constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class PerformanceSnapshot:
    """Rolling performance metrics."""
    total_trades: int = 0
    win_count: int = 0
    loss_count: int = 0
    win_rate: float = 0.0
    avg_win_pct: float = 0.0
    avg_loss_pct: float = 0.0
    expectancy: float = 0.0
    profit_factor: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_estimate: float = 0.0
    best_pair: str = ""
    worst_pair: str = ""
    per_pair: Dict[str, Dict[str, Any]] = field(default_factory=dict)


class TradeJournal:
    """Records decisions and computes learning metrics."""

    def __init__(self, db: Database):
        self._db = db

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    async def record_decision(
        self,
        pair: str,
        action: str,
        confidence: float,
        reasoning: str,
        indicators: Dict[str, Any],
        price: float,
        portfolio_value_usd: float,
        risk_assessment: Optional[Dict[str, Any]] = None,
        strategy: str = 'trend_following',
    ) -> int:
        """Record an AI decision and return the journal row id."""
        now = datetime.now(timezone.utc).isoformat()

        # Serialize indicators -- convert non-serializable objects
        indicators_safe = self._serialize_indicators(indicators)

        risk_safe = self._make_json_safe(risk_assessment) if risk_assessment else None
        risk_json = json.dumps(risk_safe) if risk_safe else None
        cursor = await self._db.execute(
            """INSERT INTO decision_journal
               (timestamp, pair, action, confidence, reasoning,
                indicators_json, price_at_decision, portfolio_value,
                outcome, risk_assessment_json, strategy)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (now, pair, action, confidence, reasoning,
             json.dumps(indicators_safe), price, portfolio_value_usd,
             'OPEN' if action in ('BUY', 'SELL') else 'SKIPPED',
             risk_json, strategy),
        )
        await self._db.commit()
        return cursor.lastrowid

    async def record_outcome(
        self,
        journal_id: int,
        pnl_usd: float,
        pnl_pct: float,
        hold_duration_hours: float,
        *,
        commit: bool = True,
    ) -> None:
        """Update a journal entry with the trade outcome."""
        outcome = 'WIN' if pnl_usd >= 0 else 'LOSS'
        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            """UPDATE decision_journal
               SET outcome = ?, outcome_pnl_usd = ?, outcome_pnl_pct = ?,
                   outcome_hold_duration_hours = ?, closed_at = ?
               WHERE id = ?""",
            (outcome, pnl_usd, pnl_pct, hold_duration_hours, now, journal_id),
        )
        if commit:
            await self._db.commit()

    async def link_open_buy_to_journal(self, pair: str) -> Optional[int]:
        """Find the most recent OPEN BUY journal entry for a pair."""
        row = await self._db.fetchone(
            """SELECT id FROM decision_journal
               WHERE pair = ? AND action = 'BUY' AND outcome = 'OPEN'
               ORDER BY timestamp DESC LIMIT 1""",
            (pair,),
        )
        return row['id'] if row else None

    async def get_today_realized_pnl(self) -> float:
        """Sum realized PnL from journal entries closed today (UTC).

        Uses SQLite's ``DATE()`` function on the stored ISO-8601 timestamp
        so the comparison is robust to timezone suffix drift (``Z`` vs
        ``+00:00``) instead of relying on lexicographic string ordering.
        """
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        row = await self._db.fetchone(
            """SELECT COALESCE(SUM(outcome_pnl_usd), 0) as total
               FROM decision_journal
               WHERE DATE(closed_at) = ? AND outcome IN ('WIN', 'LOSS')""",
            (today,),
        )
        return float(row['total']) if row else 0.0

    # ------------------------------------------------------------------
    # Performance queries
    # ------------------------------------------------------------------

    async def get_performance_summary(self, lookback: int = 50) -> str:
        """Return a human-readable performance summary for the AI prompt.

        Args:
            lookback: Number of recent closed trades to analyze.

        Returns:
            Formatted multi-line string.
        """
        snap = await self._compute_snapshot(lookback)
        if snap.total_trades == 0:
            return "  No completed trades yet -- no historical data."

        lines = [
            f"  Total Trades: {snap.total_trades}",
            f"  Win Rate: {snap.win_rate:.0%} ({snap.win_count}W / {snap.loss_count}L)",
            f"  Avg Win: {snap.avg_win_pct:+.2f}% | Avg Loss: {snap.avg_loss_pct:+.2f}%",
            f"  Expectancy: ${snap.expectancy:+,.2f} per trade",
            f"  Profit Factor: {snap.profit_factor:.2f}",
        ]
        if snap.best_pair:
            lines.append(f"  Best Pair: {snap.best_pair}")
        if snap.worst_pair:
            lines.append(f"  Worst Pair: {snap.worst_pair}")
        return "\n".join(lines)

    async def get_recent_decisions(
        self, pair: str, limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Return the last N decisions for a pair with outcomes."""
        rows = await self._db.fetchall(
            """SELECT timestamp, action, confidence, reasoning,
                      price_at_decision, outcome, outcome_pnl_pct
               FROM decision_journal
               WHERE pair = ? AND action IN ('BUY', 'SELL')
               ORDER BY timestamp DESC LIMIT ?""",
            (pair, limit),
        )
        results = []
        for r in rows:
            pnl_str = ""
            if r['outcome'] in ('WIN', 'LOSS') and r['outcome_pnl_pct'] is not None:
                pnl_str = f" -> {r['outcome']} {r['outcome_pnl_pct']:+.1f}%"
            results.append({
                'timestamp': r['timestamp'],
                'action': r['action'],
                'confidence': r['confidence'],
                'price': r['price_at_decision'],
                'outcome': r['outcome'],
                'pnl_pct': r['outcome_pnl_pct'],
                'summary': (
                    f"[{r['timestamp'][:10]}] {r['action']} "
                    f"@ ${r['price_at_decision']:,.4f}{pnl_str}"
                ),
            })
        return results

    async def get_pair_performance(self, pair: str) -> Dict[str, Any]:
        """Return per-pair performance stats."""
        rows = await self._db.fetchall(
            """SELECT outcome, outcome_pnl_pct, outcome_pnl_usd
               FROM decision_journal
               WHERE pair = ? AND outcome IN ('WIN', 'LOSS')
               ORDER BY timestamp DESC LIMIT 100""",
            (pair,),
        )
        if not rows:
            return {'trades': 0, 'win_rate': 0.0}

        wins = [r for r in rows if r['outcome'] == 'WIN']
        losses = [r for r in rows if r['outcome'] == 'LOSS']
        total = len(rows)
        win_rate = len(wins) / total if total > 0 else 0.0

        avg_win = 0.0
        if wins:
            avg_win = sum(r['outcome_pnl_pct'] or 0 for r in wins) / len(wins)
        avg_loss = 0.0
        if losses:
            avg_loss = sum(r['outcome_pnl_pct'] or 0 for r in losses) / len(losses)

        return {
            'trades': total,
            'win_count': len(wins),
            'loss_count': len(losses),
            'win_rate': win_rate,
            'avg_win_pct': avg_win,
            'avg_loss_pct': avg_loss,
        }

    async def get_lessons_learned(self, pair: str) -> List[str]:
        """Analyze past decisions and extract lessons for a pair.

        Returns a list of concise lesson strings.
        """
        lessons = []

        rows = await self._db.fetchall(
            """SELECT action, outcome, indicators_json, outcome_pnl_pct,
                      outcome_hold_duration_hours
               FROM decision_journal
               WHERE pair = ? AND outcome IN ('WIN', 'LOSS')
               ORDER BY timestamp DESC LIMIT 50""",
            (pair,),
        )
        if len(rows) < 5:
            return ["  Insufficient data for lessons (need 5+ completed trades)"]

        # Analyze RSI at decision time for false signals
        false_buy_rsi_ranges = defaultdict(int)
        win_buy_rsi_ranges = defaultdict(int)

        for r in rows:
            try:
                ind = json.loads(r['indicators_json']) if r['indicators_json'] else {}
            except (json.JSONDecodeError, TypeError):
                continue

            rsi_val = None
            rsi_data = ind.get('rsi')
            if isinstance(rsi_data, dict):
                rsi_val = rsi_data.get('value')
            elif isinstance(rsi_data, (int, float)):
                rsi_val = rsi_data

            if rsi_val is not None and r['action'] == 'BUY':
                rsi_val = min(rsi_val, 99)  # Clamp to avoid bucket overflow at 100
                bucket = f"{int(rsi_val // 10) * 10}-{int(rsi_val // 10) * 10 + 10}"
                if r['outcome'] == 'LOSS':
                    false_buy_rsi_ranges[bucket] += 1
                else:
                    win_buy_rsi_ranges[bucket] += 1

        # Find RSI ranges with high loss rate
        for bucket, loss_count in false_buy_rsi_ranges.items():
            win_count = win_buy_rsi_ranges.get(bucket, 0)
            total = loss_count + win_count
            if total >= 3 and loss_count / total > 0.6:
                lessons.append(
                    f"  - BUY signals when RSI is {bucket} lost "
                    f"{loss_count}/{total} times -- avoid buying in this range"
                )

        # Average hold duration for wins vs losses
        win_durations = [
            r['outcome_hold_duration_hours']
            for r in rows
            if r['outcome'] == 'WIN' and r['outcome_hold_duration_hours']
        ]
        loss_durations = [
            r['outcome_hold_duration_hours']
            for r in rows
            if r['outcome'] == 'LOSS' and r['outcome_hold_duration_hours']
        ]
        if win_durations:
            avg_win_hrs = sum(win_durations) / len(win_durations)
            lessons.append(f"  - Average winning hold time: {avg_win_hrs:.1f} hours")
        if loss_durations:
            avg_loss_hrs = sum(loss_durations) / len(loss_durations)
            lessons.append(f"  - Average losing hold time: {avg_loss_hrs:.1f} hours")

        if not lessons:
            lessons.append("  - No strong patterns detected yet")

        return lessons

    # ------------------------------------------------------------------
    # Metrics computation
    # ------------------------------------------------------------------

    async def compute_and_store_metrics(self) -> PerformanceSnapshot:
        """Compute rolling performance metrics and persist them."""
        snap = await self._compute_snapshot(lookback=200)
        if snap.total_trades == 0:
            return snap

        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            """INSERT INTO performance_metrics
               (timestamp, total_trades, win_count, loss_count, win_rate,
                avg_win_pct, avg_loss_pct, expectancy, profit_factor,
                max_drawdown_pct, sharpe_estimate, best_pair, worst_pair,
                metrics_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (now, snap.total_trades, snap.win_count, snap.loss_count,
             snap.win_rate, snap.avg_win_pct, snap.avg_loss_pct,
             snap.expectancy, snap.profit_factor, snap.max_drawdown_pct,
             snap.sharpe_estimate, snap.best_pair, snap.worst_pair,
             json.dumps(snap.per_pair)),
        )
        await self._db.commit()

        logger.info(
            f"{Colors.INFO}[Journal]{Colors.RESET} "
            f"Metrics updated: {snap.total_trades} trades | "
            f"Win rate: {snap.win_rate:.0%} | "
            f"Expectancy: ${snap.expectancy:+,.2f}"
        )
        return snap

    async def get_latest_metrics(self) -> Optional[PerformanceSnapshot]:
        """Return the most recent stored metrics snapshot."""
        row = await self._db.fetchone(
            "SELECT * FROM performance_metrics ORDER BY timestamp DESC LIMIT 1"
        )
        if not row:
            return None
        return PerformanceSnapshot(
            total_trades=row['total_trades'] or 0,
            win_count=row['win_count'] or 0,
            loss_count=row['loss_count'] or 0,
            win_rate=row['win_rate'] or 0.0,
            avg_win_pct=row['avg_win_pct'] or 0.0,
            avg_loss_pct=row['avg_loss_pct'] or 0.0,
            expectancy=row['expectancy'] or 0.0,
            profit_factor=row['profit_factor'] or 0.0,
            max_drawdown_pct=row['max_drawdown_pct'] or 0.0,
            sharpe_estimate=row['sharpe_estimate'] or 0.0,
            best_pair=row['best_pair'] or "",
            worst_pair=row['worst_pair'] or "",
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _compute_snapshot(self, lookback: int = 100) -> PerformanceSnapshot:
        """Compute performance snapshot from recent closed trades."""
        rows = await self._db.fetchall(
            """SELECT pair, outcome, outcome_pnl_usd, outcome_pnl_pct, closed_at
               FROM decision_journal
               WHERE outcome IN ('WIN', 'LOSS')
               ORDER BY closed_at DESC, id DESC LIMIT ?""",
            (lookback,),
        )
        if not rows:
            return PerformanceSnapshot()

        wins = [r for r in rows if r['outcome'] == 'WIN']
        losses = [r for r in rows if r['outcome'] == 'LOSS']

        total = len(rows)
        win_count = len(wins)
        loss_count = len(losses)
        win_rate = win_count / total if total > 0 else 0.0

        avg_win_pct = 0.0
        avg_win_usd = 0.0
        if wins:
            avg_win_pct = sum(r['outcome_pnl_pct'] or 0 for r in wins) / win_count
            avg_win_usd = sum(r['outcome_pnl_usd'] or 0 for r in wins) / win_count

        avg_loss_pct = 0.0
        avg_loss_usd = 0.0
        if losses:
            avg_loss_pct = sum(r['outcome_pnl_pct'] or 0 for r in losses) / loss_count
            avg_loss_usd = sum(r['outcome_pnl_usd'] or 0 for r in losses) / loss_count

        # Expectancy: (win_rate * avg_win) - (loss_rate * |avg_loss|)
        loss_rate = 1.0 - win_rate
        expectancy = (win_rate * avg_win_usd) - (loss_rate * abs(avg_loss_usd))

        # Profit factor: gross_profit / abs(gross_loss)
        gross_profit = sum(r['outcome_pnl_usd'] or 0 for r in wins)
        gross_loss = abs(sum(r['outcome_pnl_usd'] or 0 for r in losses))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')

        # Annualized Sharpe ratio from per-trade returns.
        # Estimate trades/year from the data span, then scale.
        all_pnl_pcts = [r['outcome_pnl_pct'] or 0 for r in rows]
        mean_ret = sum(all_pnl_pcts) / len(all_pnl_pcts)
        if len(all_pnl_pcts) > 1:
            variance = sum((x - mean_ret) ** 2 for x in all_pnl_pcts) / (len(all_pnl_pcts) - 1)
            std_ret = math.sqrt(variance) if variance > 0 else 0.001
        else:
            std_ret = 0.001
        per_trade_sharpe = mean_ret / std_ret if std_ret > 0 else 0.0
        # Annualize: estimate trades per year from timestamps
        trades_per_year = 365.0  # default fallback
        sorted_rows = sorted(rows, key=lambda r: r.get('closed_at') or '')
        if len(sorted_rows) >= 2:
            try:
                first_ts_raw = sorted_rows[0].get('closed_at')
                last_ts_raw = sorted_rows[-1].get('closed_at')
                if first_ts_raw and last_ts_raw:
                    from datetime import datetime as _dt
                    first_ts = _dt.fromisoformat(str(first_ts_raw))
                    last_ts = _dt.fromisoformat(str(last_ts_raw))
                    span_days = max((last_ts - first_ts).total_seconds() / 86400, 1.0)
                    trades_per_year = len(sorted_rows) / span_days * 365.0
            except (ValueError, TypeError):
                pass
        sharpe_estimate = per_trade_sharpe * math.sqrt(trades_per_year)

        # Max drawdown: peak-to-trough on cumulative equity percentage
        # Uses percentage-of-peak (consistent with backtester), not raw pp.
        cumulative = 100.0  # start at 100%
        peak = 100.0
        max_dd = 0.0
        for r in reversed(list(rows)):
            pct_change = (r['outcome_pnl_pct'] or 0) / 100.0
            cumulative *= (1.0 + pct_change)
            peak = max(peak, cumulative)
            dd = (peak - cumulative) / peak if peak > 0 else 0.0
            max_dd = max(max_dd, dd)
        max_dd *= 100.0  # back to percentage points for display

        # Per-pair breakdown
        per_pair: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {'wins': 0, 'losses': 0, 'total_pnl': 0.0}
        )
        for r in rows:
            p = r['pair']
            if r['outcome'] == 'WIN':
                per_pair[p]['wins'] += 1
            else:
                per_pair[p]['losses'] += 1
            per_pair[p]['total_pnl'] += (r['outcome_pnl_usd'] or 0)

        best_pair = ""
        worst_pair = ""
        best_wr = -1.0
        worst_wr = 2.0
        for p, data in per_pair.items():
            p_total = data['wins'] + data['losses']
            if p_total < 2:
                continue
            wr = data['wins'] / p_total
            if wr > best_wr:
                best_wr = wr
                best_pair = f"{p} ({wr:.0%} win rate)"
            if wr < worst_wr:
                worst_wr = wr
                worst_pair = f"{p} ({wr:.0%} win rate)"

        return PerformanceSnapshot(
            total_trades=total,
            win_count=win_count,
            loss_count=loss_count,
            win_rate=win_rate,
            avg_win_pct=avg_win_pct,
            avg_loss_pct=avg_loss_pct,
            expectancy=expectancy,
            profit_factor=min(profit_factor, 999.99),
            max_drawdown_pct=max_dd,
            sharpe_estimate=sharpe_estimate,
            best_pair=best_pair,
            worst_pair=worst_pair,
            per_pair=dict(per_pair),
        )

    @staticmethod
    def _make_json_safe(obj: Any) -> Any:
        """Recursively convert an object to JSON-serializable primitives.

        Handles numpy scalars, dataclass-like objects, nested dicts/lists.
        """
        import numpy as np

        if obj is None:
            return None
        if isinstance(obj, (np.bool_,)):
            return bool(obj)
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, (np.ndarray,)):
            return obj.tolist()
        if isinstance(obj, (int, float, str, bool)):
            return obj
        if isinstance(obj, dict):
            return {k: TradeJournal._make_json_safe(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [TradeJournal._make_json_safe(v) for v in obj]
        if hasattr(obj, '__dict__'):
            return {k: TradeJournal._make_json_safe(v)
                    for k, v in obj.__dict__.items()
                    if not k.startswith('_')}
        return str(obj)

    @staticmethod
    def _serialize_indicators(indicators: Dict[str, Any]) -> Dict[str, Any]:
        """Make indicators JSON-serializable."""
        safe = {}
        for key, val in indicators.items():
            if hasattr(val, '__dict__') and not isinstance(val, dict):
                # IndicatorResult dataclass
                safe[key] = {
                    'name': getattr(val, 'name', key),
                    'value': TradeJournal._make_json_safe(getattr(val, 'value', None)),
                    'signal': getattr(val, 'signal', None),
                    'details': TradeJournal._make_json_safe(getattr(val, 'details', {})),
                }
            else:
                safe[key] = TradeJournal._make_json_safe(val)
        return safe

    # ------------------------------------------------------------------
    # Per-strategy statistics (for Kelly sizing)
    # ------------------------------------------------------------------

    async def get_per_strategy_stats(
        self, lookback: int = 100,
    ) -> Dict[str, Dict[str, float]]:
        """Return per-strategy win rate, avg win/loss %, and sample size.

        Returns:
            Dict mapping strategy name to stats:
            {'trend_following': {'win_rate': 0.55, 'avg_win_pct': 3.2,
             'avg_loss_pct': 1.8, 'sample_size': 42}, ...}
        """
        rows = await self._db.fetchall(
            "SELECT strategy, outcome, outcome_pnl_pct "
            "FROM decision_journal "
            "WHERE outcome IN ('WIN', 'LOSS') "
            "AND strategy IS NOT NULL "
            "ORDER BY closed_at DESC LIMIT ?",
            (lookback,),
        )

        by_strategy: Dict[str, Dict[str, list]] = {}
        for r in rows:
            strat = r['strategy'] or 'trend_following'
            if strat not in by_strategy:
                by_strategy[strat] = {'wins': [], 'losses': []}
            pnl = r['outcome_pnl_pct'] or 0.0
            if r['outcome'] == 'WIN':
                by_strategy[strat]['wins'].append(abs(pnl))
            else:
                by_strategy[strat]['losses'].append(abs(pnl))

        result = {}
        for strat, data in by_strategy.items():
            wins = data['wins']
            losses = data['losses']
            total = len(wins) + len(losses)
            result[strat] = {
                'win_rate': len(wins) / total if total > 0 else 0.0,
                'avg_win_pct': sum(wins) / len(wins) if wins else 0.0,
                'avg_loss_pct': sum(losses) / len(losses) if losses else 0.0,
                'sample_size': total,
            }
        return result
