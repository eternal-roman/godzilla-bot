"""Tests for ParameterStore, KellySizer, SignalEnsemble, and ContinuousRegimeDetector."""

import asyncio
import pytest
from persistence.database import Database
from services.parameter_store import ParameterStore, DEFAULTS
from services.kelly_sizer import KellySizer
from services.signal_ensemble import SignalEnsemble, SignalSourceResult
from services.strategy_engine import (
    ContinuousRegimeDetector, RegimeProbabilities, StrategyAllocation,
)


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


# -- KellySizer --

class TestKellySizer:
    def test_basic_kelly(self):
        sizer = KellySizer(min_sample_size=10)
        result = sizer.compute(
            strategy='trend_following',
            win_rate=0.55, avg_win_pct=3.0, avg_loss_pct=2.0,
            sample_size=50,
        )
        assert result.full_kelly_fraction > 0
        assert result.applied_fraction > 0
        assert result.applied_fraction <= 0.25  # max cap

    def test_losing_strategy(self):
        sizer = KellySizer()
        result = sizer.compute(
            strategy='bad', win_rate=0.30, avg_win_pct=1.0, avg_loss_pct=2.0,
            sample_size=50,
        )
        assert result.full_kelly_fraction < 0  # Kelly says don't trade
        assert result.applied_fraction == 0.0

    def test_sample_discount(self):
        sizer = KellySizer(min_sample_size=20)
        small = sizer.compute('test', 0.60, 3.0, 2.0, sample_size=5)
        large = sizer.compute('test', 0.60, 3.0, 2.0, sample_size=50)
        assert small.applied_fraction < large.applied_fraction

    def test_zero_loss(self):
        sizer = KellySizer()
        result = sizer.compute('test', 0.5, 1.0, 0.0, 10)
        assert result.applied_fraction == 0.02  # default

    def test_position_risk_pct_insufficient_data(self):
        sizer = KellySizer(min_sample_size=20)
        risk = sizer.get_position_risk_pct('test', 0.55, 3.0, 2.0, 5)
        assert risk == 0.02  # base default


# -- SignalEnsemble --

class TestSignalEnsemble:
    def test_blend_no_signals(self):
        ensemble = SignalEnsemble()
        result = ensemble.blend([])
        assert result.direction == 'neutral'

    def test_blend_single_bullish(self):
        ensemble = SignalEnsemble()
        signals = [
            SignalSourceResult('technical', 'bullish', 0.8),
        ]
        result = ensemble.blend(signals)
        assert result.direction == 'bullish'
        assert result.confidence > 0

    def test_blend_mixed(self):
        ensemble = SignalEnsemble()
        signals = [
            SignalSourceResult('technical', 'bullish', 0.8),
            SignalSourceResult('ai', 'bearish', 0.6),
            SignalSourceResult('sentiment', 'neutral', 0.3),
        ]
        result = ensemble.blend(signals)
        assert result.direction in ('bullish', 'bearish', 'neutral')

    def test_sharpe_weighting(self):
        ensemble = SignalEnsemble(min_observations=5)
        # Record good predictions for technical
        for _ in range(10):
            ensemble.record_outcome('technical', 'bullish', 2.0)
        # Record bad predictions for ai
        for _ in range(10):
            ensemble.record_outcome('ai', 'bullish', -1.5)

        weights = ensemble.get_weights()
        assert weights.get('technical', 0) > weights.get('ai', 0)

    def test_uniform_weights_no_history(self):
        ensemble = SignalEnsemble()
        weights = ensemble.get_weights()
        assert weights == {}  # no sources tracked


# -- ContinuousRegimeDetector --

class TestContinuousRegimeDetector:
    def _make_analysis(self, ema_signal='bullish', stacked_bullish=False,
                       stacked_bearish=False, squeeze=False,
                       trend_value=50, macd_histogram=0, vol_pct=2.0):
        from services.technical_analysis import IndicatorResult
        return {
            'indicators': {
                'ema': IndicatorResult(
                    name='EMA', value=0, signal=ema_signal,
                    details={
                        'stacked_bullish': stacked_bullish,
                        'stacked_bearish': stacked_bearish,
                    },
                ),
                'bollinger': IndicatorResult(
                    name='BB', value=0, signal='neutral',
                    details={'squeeze': squeeze},
                ),
                'trend_strength': IndicatorResult(
                    name='Trend', value=trend_value, signal='neutral',
                    details={},
                ),
                'macd': IndicatorResult(
                    name='MACD', value=0, signal='neutral',
                    details={'histogram': macd_histogram, 'previous_histogram': 0},
                ),
            },
            'volatility_pct': vol_pct,
        }

    def test_strong_uptrend(self):
        detector = ContinuousRegimeDetector()
        analysis = self._make_analysis(
            stacked_bullish=True, trend_value=80, macd_histogram=1.0,
        )
        probs = detector.detect(analysis)
        assert probs.dominant == 'strong_uptrend'
        assert probs.strong_uptrend > 0.4

    def test_consolidating(self):
        detector = ContinuousRegimeDetector()
        analysis = self._make_analysis(
            ema_signal='neutral', squeeze=True, trend_value=50,
        )
        probs = detector.detect(analysis)
        assert probs.consolidating > 0.3

    def test_probabilities_sum_to_one(self):
        detector = ContinuousRegimeDetector()
        analysis = self._make_analysis()
        probs = detector.detect(analysis)
        total = sum(probs.to_dict().values())
        assert abs(total - 1.0) < 0.01

    def test_strategy_allocation(self):
        detector = ContinuousRegimeDetector()
        probs = RegimeProbabilities(
            strong_uptrend=0.6, uptrend=0.2, ranging=0.1,
            consolidating=0.05, downtrend=0.05, strong_downtrend=0.0,
        )
        allocation = detector.allocate_strategies(probs)
        assert allocation.primary == 'trend_following'
        assert allocation.trend_following > 0.5

    def test_grid_hysteresis(self):
        detector = ContinuousRegimeDetector()
        probs = RegimeProbabilities(
            strong_uptrend=0.0, uptrend=0.3, ranging=0.4,
            consolidating=0.2, downtrend=0.1, strong_downtrend=0.0,
        )
        alloc_no_grid = detector.allocate_strategies(probs, has_open_grid=False)
        alloc_with_grid = detector.allocate_strategies(probs, has_open_grid=True)
        assert alloc_with_grid.grid_trading > alloc_no_grid.grid_trading
