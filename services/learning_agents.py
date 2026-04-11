"""Learning agents that audit trade outcomes and propose parameter updates.

Four specialized agents analyze historical performance data and propose
changes to the ParameterStore. High-confidence proposals are auto-applied;
lower-confidence ones are queued for human review via the dashboard.

Agents:
  1. IndicatorLearningAgent -- signal weight and threshold adjustments
  2. StrategyAdaptationAgent -- per-strategy parameter tuning
  3. RegimeLearningAgent -- regime detection accuracy audit
  4. RiskFrameworkAgent -- risk gate effectiveness audit
"""

import json
import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from persistence.database import Database
from services.parameter_store import ParameterStore

logger = logging.getLogger(__name__)


@dataclass
class ParameterProposal:
    """A proposed parameter change from a learning agent."""
    agent_name: str
    parameter_key: str
    current_value: Any
    proposed_value: Any
    confidence: float
    reasoning: str
    evidence: Dict[str, Any] = field(default_factory=dict)
    status: str = 'pending'
    proposal_id: Optional[int] = None
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def auto_apply(self) -> bool:
        return self.confidence >= BaseLearningAgent.AUTO_APPLY_THRESHOLD


class BaseLearningAgent(ABC):
    """Base class for all learning agents."""

    AUTO_APPLY_THRESHOLD = 0.85
    MIN_SAMPLE_SIZE = 30

    def __init__(self, name: str, param_store: ParameterStore, db: Database):
        self.name = name
        self._params = param_store
        self._db = db

    @abstractmethod
    async def analyze(self) -> List[ParameterProposal]:
        """Analyze historical data and return parameter change proposals."""
        ...

    async def _save_proposal(self, proposal: ParameterProposal) -> int:
        """Persist a proposal to DB."""
        rowid = await self._db.execute_insert(
            "INSERT INTO learning_proposals "
            "(agent_name, parameter_key, current_value_json, proposed_value_json, "
            "confidence, reasoning, evidence_json, status, auto_apply, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                proposal.agent_name,
                proposal.parameter_key,
                json.dumps(proposal.current_value),
                json.dumps(proposal.proposed_value),
                proposal.confidence,
                proposal.reasoning,
                json.dumps(proposal.evidence),
                proposal.status,
                1 if proposal.auto_apply else 0,
                proposal.timestamp,
            ),
        )
        await self._db.commit()
        proposal.proposal_id = rowid
        return rowid

    async def _apply_proposal(self, proposal: ParameterProposal) -> None:
        """Apply a proposal to the ParameterStore."""
        await self._params.set(
            proposal.parameter_key,
            proposal.proposed_value,
            changed_by=f'learning_agent:{self.name}',
            reason=proposal.reasoning,
        )
        proposal.status = 'applied'


class IndicatorLearningAgent(BaseLearningAgent):
    """Audits indicator accuracy and proposes signal weight adjustments.

    Reads decision_journal indicators_json + outcomes.
    Proposes changes to: technical.signal_weights
    """

    def __init__(self, param_store: ParameterStore, db: Database):
        super().__init__('indicator_learning', param_store, db)

    async def analyze(self) -> List[ParameterProposal]:
        proposals = []

        rows = await self._db.fetchall(
            "SELECT indicators_json, outcome, outcome_pnl_pct "
            "FROM decision_journal "
            "WHERE outcome IN ('WIN', 'LOSS') "
            "AND indicators_json IS NOT NULL "
            "ORDER BY closed_at DESC LIMIT 200",
        )

        if len(rows) < self.MIN_SAMPLE_SIZE:
            return proposals

        # Analyze correlation between each indicator's signal and outcome
        indicator_accuracy: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {'correct': 0, 'incorrect': 0, 'neutral': 0}
        )

        for r in rows:
            try:
                indicators = json.loads(r['indicators_json'])
            except (json.JSONDecodeError, TypeError):
                continue

            is_win = r['outcome'] == 'WIN'

            for ind_name, ind_data in indicators.items():
                if isinstance(ind_data, dict):
                    signal = ind_data.get('signal', 'neutral')
                elif hasattr(ind_data, 'signal'):
                    signal = ind_data.signal
                else:
                    continue

                if signal == 'neutral':
                    indicator_accuracy[ind_name]['neutral'] += 1
                elif signal == 'bullish':
                    # This is a LONG-ONLY bot -- bullish signals preceding
                    # a winning trade are correct; bullish preceding a loss
                    # is a false positive. Bearish signals on a long-only
                    # bot are never "correct" because we can't short, so
                    # they count as failures to help regardless of outcome.
                    if is_win:
                        indicator_accuracy[ind_name]['correct'] += 1
                    else:
                        indicator_accuracy[ind_name]['incorrect'] += 1
                elif signal == 'bearish':
                    # A bearish signal on a bot that only holds longs is
                    # anti-useful: it fired when no trade should have been
                    # taken. Count as incorrect regardless of outcome.
                    indicator_accuracy[ind_name]['incorrect'] += 1

        # Propose weight adjustments for indicators with poor accuracy
        current_weights = self._params.get_dict('technical.signal_weights')
        proposed_weights = dict(current_weights)
        changed = False

        for ind_name, accuracy in indicator_accuracy.items():
            # Only adjust weights for indicators already registered in the
            # weights dict; adding new keys via learning would create
            # phantom indicators the TA system never consumes.
            if ind_name not in current_weights:
                continue
            total = accuracy['correct'] + accuracy['incorrect']
            if total < 15:
                continue

            hit_rate = accuracy['correct'] / total
            current_weight = current_weights[ind_name]

            if hit_rate < 0.40 and current_weight > 0.3:
                # Anti-correlated -- reduce weight
                new_weight = round(current_weight * 0.7, 2)
                proposed_weights[ind_name] = new_weight
                changed = True
            elif hit_rate > 0.65 and current_weight < 3.0:
                # Highly accurate -- increase weight
                new_weight = round(current_weight * 1.2, 2)
                proposed_weights[ind_name] = new_weight
                changed = True

        if changed and proposed_weights != current_weights:
            # Confidence based on sample size
            total_observations = sum(
                a['correct'] + a['incorrect']
                for a in indicator_accuracy.values()
            )
            confidence = min(0.90, 0.60 + (total_observations / 1000))

            proposals.append(ParameterProposal(
                agent_name=self.name,
                parameter_key='technical.signal_weights',
                current_value=current_weights,
                proposed_value=proposed_weights,
                confidence=confidence,
                reasoning=(
                    f"Signal weight adjustment based on {total_observations} "
                    f"indicator observations across {len(rows)} trades"
                ),
                evidence={
                    'accuracy': {
                        k: {'hit_rate': v['correct'] / max(1, v['correct'] + v['incorrect']),
                            'total': v['correct'] + v['incorrect']}
                        for k, v in indicator_accuracy.items()
                        if v['correct'] + v['incorrect'] >= 15
                    }
                },
            ))

        return proposals


class StrategyAdaptationAgent(BaseLearningAgent):
    """Audits per-strategy performance and proposes parameter tweaks."""

    def __init__(self, param_store: ParameterStore, db: Database):
        super().__init__('strategy_adaptation', param_store, db)

    async def analyze(self) -> List[ParameterProposal]:
        proposals = []

        rows = await self._db.fetchall(
            "SELECT strategy, outcome, outcome_pnl_pct "
            "FROM decision_journal "
            "WHERE outcome IN ('WIN', 'LOSS') "
            "AND strategy IS NOT NULL "
            "ORDER BY closed_at DESC LIMIT 200",
        )

        if len(rows) < self.MIN_SAMPLE_SIZE:
            return proposals

        # Group by strategy
        by_strategy: Dict[str, List[float]] = defaultdict(list)
        for r in rows:
            strat = r['strategy'] or 'trend_following'
            pnl = r['outcome_pnl_pct'] or 0.0
            by_strategy[strat].append(pnl)

        # Check mean_reversion: if win rate is very low, tighten entry
        mr_trades = by_strategy.get('mean_reversion', [])
        if len(mr_trades) >= 15:
            mr_wins = sum(1 for p in mr_trades if p > 0)
            mr_wr = mr_wins / len(mr_trades)

            if mr_wr < 0.35:
                current_rsi = self._params.get_float('strategy.mr.rsi_entry')
                proposed_rsi = round(current_rsi - 2.0, 1)
                if proposed_rsi >= 15.0:
                    proposals.append(ParameterProposal(
                        agent_name=self.name,
                        parameter_key='strategy.mr.rsi_entry',
                        current_value=current_rsi,
                        proposed_value=proposed_rsi,
                        confidence=0.70,
                        reasoning=(
                            f"Mean reversion win rate {mr_wr:.0%} over {len(mr_trades)} trades "
                            f"is below 35%. Tightening RSI entry from {current_rsi} to {proposed_rsi} "
                            f"to filter weaker setups."
                        ),
                        evidence={'win_rate': mr_wr, 'trades': len(mr_trades)},
                    ))
            elif mr_wr > 0.70:
                current_rsi = self._params.get_float('strategy.mr.rsi_entry')
                proposed_rsi = round(current_rsi + 2.0, 1)
                if proposed_rsi <= 35.0:
                    proposals.append(ParameterProposal(
                        agent_name=self.name,
                        parameter_key='strategy.mr.rsi_entry',
                        current_value=current_rsi,
                        proposed_value=proposed_rsi,
                        confidence=0.65,
                        reasoning=(
                            f"Mean reversion win rate {mr_wr:.0%} over {len(mr_trades)} trades "
                            f"is above 70%. Loosening RSI entry from {current_rsi} to {proposed_rsi} "
                            f"to capture more opportunities."
                        ),
                        evidence={'win_rate': mr_wr, 'trades': len(mr_trades)},
                    ))

        return proposals


class RegimeLearningAgent(BaseLearningAgent):
    """Audits regime detection accuracy."""

    def __init__(self, param_store: ParameterStore, db: Database):
        super().__init__('regime_learning', param_store, db)

    async def analyze(self) -> List[ParameterProposal]:
        proposals = []

        rows = await self._db.fetchall(
            "SELECT indicators_json, outcome, strategy "
            "FROM decision_journal "
            "WHERE outcome IN ('WIN', 'LOSS') "
            "AND indicators_json IS NOT NULL "
            "ORDER BY closed_at DESC LIMIT 200",
        )

        if len(rows) < self.MIN_SAMPLE_SIZE:
            return proposals

        # Extract regime from indicators and check win rate per regime
        regime_results: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {'wins': 0, 'losses': 0}
        )

        for r in rows:
            try:
                indicators = json.loads(r['indicators_json'])
            except (json.JSONDecodeError, TypeError):
                continue

            # Regime might be stored at top level or in analysis.
            # Guard against non-string values (a dict here would become
            # an unhashable key).
            regime = 'unknown'
            for key in ('regime', 'market_regime'):
                if key in indicators:
                    candidate = indicators[key]
                    if isinstance(candidate, str):
                        regime = candidate
                    break

            if r['outcome'] == 'WIN':
                regime_results[regime]['wins'] += 1
            else:
                regime_results[regime]['losses'] += 1

        # Flag regimes with very low win rates
        for regime, results in regime_results.items():
            total = results['wins'] + results['losses']
            if total < 10:
                continue

            win_rate = results['wins'] / total
            if win_rate < 0.30:
                # Regime observability finding: the proposal is informational
                # only (there is no ``regime.*.needs_review`` parameter in
                # DEFAULTS to actually apply against). Mark ``auto_apply``
                # False so ``run_all_agents`` never calls ``_apply_proposal``
                # on it and prompts a human review instead.
                proposals.append(ParameterProposal(
                    agent_name=self.name,
                    parameter_key=f'regime.{regime}.needs_review',
                    current_value=None,
                    proposed_value={'win_rate': win_rate, 'trades': total},
                    confidence=0.60,
                    reasoning=(
                        f"Regime '{regime}' has {win_rate:.0%} win rate over {total} trades. "
                        f"Strategy routing for this regime may need adjustment."
                    ),
                    evidence={'regime': regime, 'win_rate': win_rate, 'total': total},
                    status='pending',
                ))

        return proposals


class RiskFrameworkAgent(BaseLearningAgent):
    """Audits risk gate effectiveness."""

    def __init__(self, param_store: ParameterStore, db: Database):
        super().__init__('risk_framework', param_store, db)

    async def analyze(self) -> List[ParameterProposal]:
        proposals = []

        rows = await self._db.fetchall(
            "SELECT risk_assessment_json, outcome, outcome_pnl_pct "
            "FROM decision_journal "
            "WHERE risk_assessment_json IS NOT NULL "
            "ORDER BY closed_at DESC LIMIT 200",
        )

        if len(rows) < self.MIN_SAMPLE_SIZE:
            return proposals

        # Analyze approved vs rejected trades
        approved_trades = []
        rejected_reasons: Dict[str, int] = defaultdict(int)

        for r in rows:
            try:
                risk = json.loads(r['risk_assessment_json'])
            except (json.JSONDecodeError, TypeError):
                continue

            if risk.get('approved'):
                if r['outcome'] in ('WIN', 'LOSS'):
                    approved_trades.append({
                        'outcome': r['outcome'],
                        'pnl_pct': r['outcome_pnl_pct'] or 0.0,
                        'rr_ratio': risk.get('reward_risk_ratio', 0),
                    })
            else:
                reason = risk.get('rejection_reason', 'unknown')
                rejected_reasons[reason] += 1

        # Check if R:R threshold is too aggressive
        if approved_trades:
            rr_trades = [t for t in approved_trades if t['rr_ratio'] and t['rr_ratio'] > 0]
            if len(rr_trades) >= 20:
                low_rr_wins = sum(
                    1 for t in rr_trades
                    if t['rr_ratio'] < 2.0 and t['outcome'] == 'WIN'
                )
                low_rr_total = sum(1 for t in rr_trades if t['rr_ratio'] < 2.0)

                if low_rr_total >= 10:
                    low_rr_wr = low_rr_wins / low_rr_total
                    if low_rr_wr > 0.60:
                        current_rr = self._params.get_float('risk.rr_min')
                        if current_rr > 1.2:
                            proposed_rr = round(current_rr - 0.2, 1)
                            proposals.append(ParameterProposal(
                                agent_name=self.name,
                                parameter_key='risk.rr_min',
                                current_value=current_rr,
                                proposed_value=proposed_rr,
                                confidence=0.65,
                                reasoning=(
                                    f"Low-R:R trades (<2.0) have {low_rr_wr:.0%} win rate "
                                    f"over {low_rr_total} trades. Current R:R minimum "
                                    f"{current_rr} may be filtering profitable setups. "
                                    f"Proposing reduction to {proposed_rr}."
                                ),
                                evidence={
                                    'low_rr_win_rate': low_rr_wr,
                                    'low_rr_trades': low_rr_total,
                                },
                            ))

        return proposals


class LearningAgentOrchestrator:
    """Coordinates all learning agents and manages the proposal lifecycle."""

    def __init__(self, param_store: ParameterStore, db: Database):
        self._param_store = param_store
        self._db = db
        self._agents: List[BaseLearningAgent] = [
            IndicatorLearningAgent(param_store, db),
            StrategyAdaptationAgent(param_store, db),
            RegimeLearningAgent(param_store, db),
            RiskFrameworkAgent(param_store, db),
        ]

    async def run_all_agents(self) -> List[ParameterProposal]:
        """Run all agents and return combined proposals."""
        all_proposals = []
        for agent in self._agents:
            try:
                proposals = await agent.analyze()
                for p in proposals:
                    # Always save the proposal BEFORE attempting to apply it
                    # so the audit trail survives apply failures. A failed
                    # apply leaves the proposal recorded with its original
                    # status so operators can review manually.
                    try:
                        await agent._save_proposal(p)
                    except Exception as save_exc:
                        logger.error(
                            f"[Learning] Agent {agent.name} failed to save "
                            f"proposal {p.parameter_key}: {save_exc}"
                        )
                        continue
                    if p.auto_apply:
                        try:
                            await agent._apply_proposal(p)
                            logger.info(
                                f"[Learning] Auto-applied: {p.parameter_key} "
                                f"({p.current_value} -> {p.proposed_value}) "
                                f"confidence={p.confidence:.0%}"
                            )
                        except Exception as apply_exc:
                            logger.error(
                                f"[Learning] Auto-apply failed for "
                                f"{p.parameter_key}: {apply_exc}"
                            )
                    all_proposals.append(p)
            except Exception as e:
                logger.error(f"[Learning] Agent {agent.name} failed: {e}")
        return all_proposals

    async def get_pending_proposals(self) -> List[ParameterProposal]:
        """Return proposals awaiting human review."""
        rows = await self._db.fetchall(
            "SELECT * FROM learning_proposals WHERE status = 'pending' "
            "ORDER BY created_at DESC LIMIT 50",
        )
        return [
            ParameterProposal(
                agent_name=r['agent_name'],
                parameter_key=r['parameter_key'],
                current_value=json.loads(r['current_value_json']),
                proposed_value=json.loads(r['proposed_value_json']),
                confidence=r['confidence'],
                reasoning=r['reasoning'],
                evidence=json.loads(r['evidence_json']) if r['evidence_json'] else {},
                status=r['status'],
                proposal_id=r['id'],
                timestamp=r['created_at'],
            )
            for r in rows
        ]

    async def approve_proposal(self, proposal_id: int) -> None:
        """Human approves a pending proposal."""
        row = await self._db.fetchone(
            "SELECT * FROM learning_proposals WHERE id = ?", (proposal_id,)
        )
        if not row or row['status'] != 'pending':
            raise ValueError(f"Proposal {proposal_id} not found or not pending")

        key = row['parameter_key']
        value = json.loads(row['proposed_value_json'])

        await self._param_store.set(
            key, value,
            changed_by=f'human_approved:{row["agent_name"]}',
            reason=row['reasoning'],
        )

        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "UPDATE learning_proposals SET status = 'approved', "
            "resolved_at = ?, resolved_by = 'human' WHERE id = ?",
            (now, proposal_id),
        )
        await self._db.commit()

    async def reject_proposal(self, proposal_id: int) -> None:
        """Human rejects a pending proposal."""
        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "UPDATE learning_proposals SET status = 'rejected', "
            "resolved_at = ?, resolved_by = 'human' WHERE id = ?",
            (now, proposal_id),
        )
        await self._db.commit()
