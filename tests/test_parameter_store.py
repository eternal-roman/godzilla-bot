"""Tests for ParameterStore."""

import asyncio
import pytest
from persistence.database import Database
from services.parameter_store import ParameterStore, DEFAULTS


# -- ParameterStore --

@pytest.fixture
async def param_store(tmp_path):
    db_path = str(tmp_path / "test.db")
    db = Database(db_path)
    await db.initialize()
    store = ParameterStore(db)
    await store.initialize()
    yield store
    await db.close()


@pytest.mark.asyncio
async def test_get_default(param_store):
    """Get returns compiled default when no override exists."""
    assert param_store.get('technical.rsi.period') == 14
    assert param_store.get_float('technical.rsi.oversold') == 30.0
    assert param_store.get_int('technical.macd.fast') == 12


@pytest.mark.asyncio
async def test_get_unknown_key_raises(param_store):
    with pytest.raises(KeyError):
        param_store.get('nonexistent.key')


@pytest.mark.asyncio
async def test_set_and_get(param_store):
    """Set updates cache and DB."""
    change = await param_store.set(
        'technical.rsi.period', 21,
        changed_by='test', reason='test change',
    )
    assert change.new_value == 21
    assert change.old_value == 14
    assert param_store.get('technical.rsi.period') == 21


@pytest.mark.asyncio
async def test_set_persists_to_db(param_store):
    """Set persists to DB and survives reload."""
    await param_store.set('technical.rsi.period', 21, changed_by='test')

    # Create a new store from the same DB
    store2 = ParameterStore(param_store._db)
    await store2.initialize()
    assert store2.get('technical.rsi.period') == 21


@pytest.mark.asyncio
async def test_rollback(param_store):
    """Rollback restores the old value."""
    change = await param_store.set('technical.rsi.period', 21, changed_by='test')
    assert param_store.get('technical.rsi.period') == 21

    rollback = await param_store.rollback(change.change_id)
    assert param_store.get('technical.rsi.period') == 14
    assert rollback.new_value == 14


@pytest.mark.asyncio
async def test_history(param_store):
    """History returns audit trail."""
    await param_store.set('technical.rsi.period', 21, changed_by='agent')
    await param_store.set('technical.rsi.period', 18, changed_by='human')

    history = await param_store.get_history('technical.rsi.period')
    assert len(history) == 2
    assert history[0].new_value == 18  # most recent first
    assert history[1].new_value == 21


@pytest.mark.asyncio
async def test_snapshot(param_store):
    """Snapshot returns a frozen copy."""
    snap = param_store.snapshot()
    assert isinstance(snap, dict)
    assert snap['technical.rsi.period'] == 14

    # Mutating snapshot should not affect store
    snap['technical.rsi.period'] = 999
    assert param_store.get('technical.rsi.period') == 14


@pytest.mark.asyncio
async def test_get_dict(param_store):
    """get_dict returns dict-valued parameters."""
    weights = param_store.get_dict('technical.signal_weights')
    assert isinstance(weights, dict)
    assert 'rsi' in weights


@pytest.mark.asyncio
async def test_get_list(param_store):
    """get_list returns list-valued parameters."""
    periods = param_store.get_list('technical.ema.periods')
    assert periods == [20, 50, 200]


@pytest.mark.asyncio
async def test_bulk_set(param_store):
    """Bulk set updates multiple parameters."""
    changes = await param_store.bulk_set(
        {'technical.rsi.period': 21, 'technical.macd.fast': 10},
        changed_by='test',
    )
    assert len(changes) == 2
    assert param_store.get('technical.rsi.period') == 21
    assert param_store.get('technical.macd.fast') == 10


@pytest.mark.asyncio
async def test_defaults_complete():
    """All defaults are registered."""
    assert len(DEFAULTS) >= 35


