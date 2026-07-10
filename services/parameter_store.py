"""Centralized parameter store with DB persistence and audit trail.

All trading parameters (indicator thresholds, strategy settings, risk gates)
are stored as JSON-serializable values keyed by dot-separated names
(e.g. 'technical.rsi.period'). Services read from the store at call time
instead of hardcoded class attributes or module-level constants.

This enables:
  - Learning agents to propose and apply parameter changes
  - Full audit trail of every change (who, when, why)
  - Rollback of any change by ID
  - DB persistence (learned params survive restarts)
  - Snapshot export for module-level functions (sync read path)
"""

import json
import logging
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from persistence.database import Database

logger = logging.getLogger(__name__)

# Sentinel for "no default supplied" -- distinguishes omission from ``None``.
_MISSING: Any = object()


@dataclass
class ParameterChange:
    """Record of a single parameter change."""
    parameter_key: str
    old_value: Any
    new_value: Any
    changed_by: str
    reason: str
    timestamp: str
    change_id: int = 0


# All default parameter values. Keys use dot-separated paths.
DEFAULTS: Dict[str, Any] = {
    # -- Technical Analysis --
    'technical.rsi.period': 14,
    'technical.rsi.oversold': 30,
    'technical.rsi.overbought': 70,
    'technical.macd.fast': 12,
    'technical.macd.slow': 26,
    'technical.macd.signal_period': 9,
    'technical.atr.period': 14,
    'technical.bb.period': 20,
    'technical.bb.num_std': 2.0,
    'technical.bb.pct_b_bullish': 0.2,
    'technical.bb.pct_b_bearish': 0.8,
    'technical.bb.squeeze_threshold': 0.04,
    'technical.donchian.period_20': 20,
    'technical.donchian.period_55': 55,
    'technical.ema.periods': [20, 50, 200],
    'technical.volume.bullish_ratio': 1.5,
    'technical.volume.neutral_ratio': 1.0,
    'technical.trend.bullish_threshold': 65,
    'technical.trend.bearish_threshold': 35,
    'technical.signal_weights': {
        'rsi': 1.0, 'macd': 1.5, 'ema': 2.0, 'bollinger': 1.0,
        'obv': 1.5, 'volume': 1.0, 'donchian_20': 0.5,
        'donchian_55': 0.5, 'trend_strength': 1.5,
    },
    # -- Mean Reversion Strategy --
    'strategy.mr.rsi_entry': 25.0,
    'strategy.mr.bb_pct_b_entry': 0.10,
    'strategy.mr.volume_ratio_entry': 1.2,
    'strategy.mr.stop_loss_pct': 0.02,
    'strategy.mr.position_size_mult': 0.5,
    # -- Grid Strategy --
    'strategy.grid.spacing_atr_mult': 0.5,
    'strategy.grid.min_levels': 5,
    'strategy.grid.max_levels': 20,
    'strategy.grid.recalibration_threshold': 0.20,
    'strategy.grid.volatility_switch': 8.0,
    'strategy.grid.allocation_pct': 0.30,  # portion of investable cash per grid deploy
    # -- Risk Manager --
    'risk.session_floor': 0.80,
    'risk.rr_min': 1.5,
    'risk.fee_viability_pct': 0.30,
    'risk.win_rate_halve_threshold': 0.40,
    'risk.profit_lock_floor_low': 1.05,
    'risk.profit_lock_floor_high': 1.10,
    'risk.boost_thresholds': [0.60, 0.55, 0.45],
    'risk.session_multipliers': {
        'weekend': 0.50, 'off_hours': 0.60,
        'asian_close': 0.75, 'asian': 0.80,
        'london_open': 0.90, 'default': 1.0,
    },
}


class ParameterStore:
    """Centralized parameter store with DB persistence and audit trail."""

    def __init__(self, db: Database):
        self._db = db
        self._cache: Dict[str, Any] = deepcopy(DEFAULTS)

    async def initialize(self) -> None:
        """Load overrides from DB into cache. Call once at startup."""
        try:
            rows = await self._db.fetchall(
                "SELECT key, value_json FROM parameter_store"
            )
            loaded = 0
            for row in rows:
                key = row['key']
                if key in DEFAULTS:
                    self._cache[key] = json.loads(row['value_json'])
                    loaded += 1
            if loaded:
                logger.info(
                    f"[ParameterStore] Loaded {loaded} learned parameters from DB"
                )
        except Exception as e:
            logger.warning(f"[ParameterStore] DB load failed: {e}. Using defaults.")

    # ------------------------------------------------------------------
    # Read (sync, hot path)
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = _MISSING) -> Any:
        """Read a parameter value from cache.

        If ``default`` is supplied, it is returned for unknown keys instead
        of raising. If omitted, unknown keys raise KeyError.
        """
        if key not in DEFAULTS:
            if default is _MISSING:
                raise KeyError(f"Unknown parameter key: '{key}'")
            return default
        # Return a deep copy for mutable container types so callers cannot
        # accidentally mutate the cache and bypass the audit trail.
        cached = self._cache.get(key, DEFAULTS[key])
        if isinstance(cached, (dict, list)):
            return deepcopy(cached)
        return cached

    def get_float(self, key: str, default: Any = _MISSING) -> float:
        try:
            return float(self.get(key))
        except KeyError:
            if default is _MISSING:
                raise
            return float(default)

    def get_int(self, key: str, default: Any = _MISSING) -> int:
        try:
            return int(self.get(key))
        except KeyError:
            if default is _MISSING:
                raise
            return int(default)

    def get_dict(self, key: str) -> Dict[str, Any]:
        val = self.get(key)
        if isinstance(val, dict):
            return val
        raise TypeError(f"Parameter '{key}' is {type(val).__name__}, not dict")

    def get_list(self, key: str) -> list:
        val = self.get(key)
        if isinstance(val, list):
            return val
        raise TypeError(f"Parameter '{key}' is {type(val).__name__}, not list")

    def snapshot(self) -> Dict[str, Any]:
        """Return a frozen copy of all current values (for module-level fns)."""
        return deepcopy(self._cache)

    # ------------------------------------------------------------------
    # Write (async, persists to DB)
    # ------------------------------------------------------------------

    async def _set_no_commit(
        self,
        key: str,
        value: Any,
        changed_by: str,
        reason: str,
    ) -> ParameterChange:
        """Stage a parameter write inside an open transaction.

        Does NOT commit and does NOT update the in-memory cache. The caller
        is responsible for committing the transaction and then applying the
        cache update only on success.
        """
        if key not in DEFAULTS:
            raise KeyError(f"Unknown parameter key: '{key}'")

        old_value = self._cache.get(key)
        now = datetime.now(timezone.utc).isoformat()

        # Persist to parameter_store table (upsert)
        await self._db.execute(
            "INSERT INTO parameter_store (key, value_json, updated_at) "
            "VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
            "updated_at = excluded.updated_at",
            (key, json.dumps(value), now),
        )

        # Record audit trail
        change_id = await self._db.execute_insert(
            "INSERT INTO parameter_audit "
            "(parameter_key, old_value_json, new_value_json, changed_by, reason, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (key, json.dumps(old_value), json.dumps(value), changed_by, reason, now),
        )
        if change_id <= 0:
            raise RuntimeError("parameter_audit insert did not produce a rowid")

        return ParameterChange(
            parameter_key=key,
            old_value=old_value,
            new_value=value,
            changed_by=changed_by,
            reason=reason,
            timestamp=now,
            change_id=change_id,
        )

    async def set(
        self,
        key: str,
        value: Any,
        changed_by: str = 'user',
        reason: str = '',
    ) -> ParameterChange:
        """Update a parameter. Persists to DB, updates cache, records audit.

        The DB upsert and audit insert share a single transaction. The cache
        update only happens after the commit succeeds, so a failed write
        leaves both the DB and the in-memory state untouched.
        """
        async with self._db.write_transaction():
            change = await self._set_no_commit(key, value, changed_by, reason)

        # Update cache only after successful commit
        self._cache[key] = value

        logger.info(
            f"[ParameterStore] {key}: {change.old_value} -> {value} "
            f"(by {changed_by}: {reason})"
        )
        return change

    async def bulk_set(
        self,
        updates: Dict[str, Any],
        changed_by: str = 'user',
        reason: str = '',
    ) -> List[ParameterChange]:
        """Update multiple parameters atomically in one transaction.

        Either every update persists and the cache is refreshed, or none do.
        Partial failure rolls back the entire batch.
        """
        changes: List[ParameterChange] = []
        async with self._db.write_transaction():
            for key, value in updates.items():
                change = await self._set_no_commit(key, value, changed_by, reason)
                changes.append(change)

        # Apply cache updates only after the whole batch commits
        for change in changes:
            self._cache[change.parameter_key] = change.new_value
            logger.info(
                f"[ParameterStore] {change.parameter_key}: "
                f"{change.old_value} -> {change.new_value} "
                f"(by {changed_by}: {reason})"
            )
        return changes

    async def rollback(self, change_id: int) -> ParameterChange:
        """Revert a specific change by restoring the old_value."""
        row = await self._db.fetchone(
            "SELECT * FROM parameter_audit WHERE id = ?", (change_id,)
        )
        if not row:
            raise ValueError(f"No audit entry with id={change_id}")

        key = row['parameter_key']
        old_value = json.loads(row['old_value_json']) if row['old_value_json'] else DEFAULTS.get(key)
        return await self.set(
            key, old_value,
            changed_by='rollback',
            reason=f"Rollback of change #{change_id}",
        )

    async def reset_to_default(self, key: str) -> ParameterChange:
        """Reset a parameter to its compiled default."""
        if key not in DEFAULTS:
            raise KeyError(f"Unknown parameter key: '{key}'")
        return await self.set(
            key, deepcopy(DEFAULTS[key]),
            changed_by='reset',
            reason='Reset to default',
        )

    # ------------------------------------------------------------------
    # History / introspection
    # ------------------------------------------------------------------

    async def get_history(
        self,
        key: Optional[str] = None,
        limit: int = 50,
    ) -> List[ParameterChange]:
        """Return audit trail, optionally filtered by key."""
        if key:
            rows = await self._db.fetchall(
                "SELECT * FROM parameter_audit WHERE parameter_key = ? "
                "ORDER BY id DESC LIMIT ?",
                (key, limit),
            )
        else:
            rows = await self._db.fetchall(
                "SELECT * FROM parameter_audit ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [
            ParameterChange(
                parameter_key=r['parameter_key'],
                old_value=json.loads(r['old_value_json']) if r['old_value_json'] else None,
                new_value=json.loads(r['new_value_json']),
                changed_by=r['changed_by'],
                reason=r['reason'] or '',
                timestamp=r['timestamp'],
                change_id=r['id'],
            )
            for r in rows
        ]

    async def get_all(self) -> Dict[str, Any]:
        """Return all current parameter values (defaults + overrides)."""
        return deepcopy(self._cache)

    @staticmethod
    def get_defaults() -> Dict[str, Any]:
        """Return compiled defaults (for reference/comparison)."""
        return deepcopy(DEFAULTS)
