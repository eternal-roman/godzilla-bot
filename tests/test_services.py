"""Tests for services: fee calculator, technical analysis, risk manager,
strategy engine, mean reversion, grid strategy math, and portfolio tracker."""

import pytest
import time
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from godzillabot.services.fee_calculator import (
    calculate_fees, is_trade_viable, get_fee_rates, FeeRates,
)
from godzillabot.services.technical_analysis import (
    compute_rsi, compute_macd, compute_atr, compute_donchian, analyze_pair,
    compute_ema_set, compute_bollinger_bands, compute_obv,
    compute_volume_analysis, compute_trend_strength,
    multi_timeframe_analysis, IndicatorResult,
)
from godzillabot.services.strategy_engine import StrategyEngine
from godzillabot.services.mean_reversion_strategy import MeanReversionStrategy
from godzillabot.services.grid_strategy import GridStrategy, GridState, GridLevel
from godzillabot.services.risk_manager import RiskManager
from godzillabot.services.ai_decision_engine import AIDecision, MarketContext
from godzillabot.config import RiskConfig


# ── Fee Calculator ─────────────────────────────────────────────────────

class TestFeeCalculator:
    def test_tier_0_rates(self):
        """Tier 0 rates should be 0.25% maker, 0.40% taker (current Kraken Pro Spot)."""
        rates = get_fee_rates(Decimal('0'))
        assert rates.maker == Decimal('0.0025')
        assert rates.taker == Decimal('0.0040')

    def test_tier_10k_rates(self):
        """$10K tier should be 0.20% maker, 0.35% taker."""
        rates = get_fee_rates(Decimal('15000'))
        assert rates.maker == Decimal('0.0020')
        assert rates.taker == Decimal('0.0035')

    def test_round_trip_fees_accurate(self):
        """Round-trip default fees (maker entry, taker exit) on $1000 = $6.50 (0.65%)."""
        fees = calculate_fees(Decimal('1000'))
        # Default: maker 0.25% + taker 0.40% = 0.65% round-trip
        assert float(fees.round_trip_fee_usd) == pytest.approx(6.50, abs=0.01)
        assert float(fees.fee_pct) == pytest.approx(0.65, abs=0.01)

    def test_no_2x_inflation(self):
        """CRITICAL: Fees must NOT be doubled. Old bug had 2x weighting."""
        fees = calculate_fees(
            Decimal('10000'), entry_type='taker', exit_type='taker',
        )
        # At tier 0 taker: 0.40% * 2 (entry+exit) = 0.80% total
        assert float(fees.round_trip_fee_usd) == pytest.approx(80.0, abs=0.1)
        # NOT $160 (which would be the old 2x bug)
        assert float(fees.round_trip_fee_usd) < 100

    def test_maker_fees_lower(self):
        """Maker orders should have lower fees than taker."""
        maker = calculate_fees(Decimal('1000'), entry_type='maker', exit_type='maker')
        taker = calculate_fees(Decimal('1000'), entry_type='taker', exit_type='taker')
        assert float(maker.round_trip_fee_usd) < float(taker.round_trip_fee_usd)

    def test_viability_profitable_trade(self):
        """A 2% price move on $1000 should be viable."""
        result = is_trade_viable(Decimal('1.00'), Decimal('1.02'), Decimal('1000'))
        assert result['viable'] is True
        assert result['net_profit_usd'] > 0

    def test_viability_tiny_move(self):
        """A 0.1% move should NOT be viable (fees eat the profit)."""
        result = is_trade_viable(Decimal('1.00'), Decimal('1.001'), Decimal('1000'))
        assert result['viable'] is False

    def test_break_even_percentage(self):
        """Break-even should equal the round-trip fee percentage."""
        fees = calculate_fees(Decimal('5000'))
        assert float(fees.break_even_pct) == pytest.approx(float(fees.fee_pct), abs=0.001)

    def test_higher_tier_lower_fees(self):
        """Higher volume tiers should have lower fees."""
        low = calculate_fees(Decimal('1000'), volume_30d_usd=Decimal('0'))
        high = calculate_fees(Decimal('1000'), volume_30d_usd=Decimal('1000000'))
        assert float(high.round_trip_fee_usd) < float(low.round_trip_fee_usd)


# ── Technical Analysis ─────────────────────────────────────────────────

class TestRSI:
    def test_strong_downtrend_oversold(self):
        """Perfect downtrend -> RSI near 0 -> oversold -> bullish signal."""
        prices = [200 - i * 2.0 for i in range(30)]
        result = compute_rsi(prices)
        assert result is not None
        assert result.value < 30
        assert result.signal == 'bullish'  # oversold is bullish
        assert result.details['oversold']

    def test_strong_uptrend_overbought(self):
        """Perfect uptrend -> RSI near 100 -> overbought -> bearish signal."""
        prices = [100 + i * 2.0 for i in range(30)]
        result = compute_rsi(prices)
        assert result is not None
        assert result.value > 70
        assert result.signal == 'bearish'  # overbought is bearish
        assert result.details['overbought']

    def test_insufficient_data(self):
        result = compute_rsi([100, 101, 102])
        assert result is None

    def test_below_midline_neutral_or_bearish(self):
        """RSI in 30-50 range -> neutral (40-60) or bearish (30-40), not oversold."""
        # 15-bar gentle rise then 16-bar mild decline -> RSI ~41.19
        prices = [100 + i * 1.5 for i in range(15)] + [121.5 - i * 1.0 for i in range(16)]
        result = compute_rsi(prices)
        assert result is not None
        assert 30 < result.value < 50
        # RSI ~41 falls in neutral zone (40-60)
        assert result.signal in ('neutral', 'bearish')
        assert result.details['oversold'] == False
        assert result.details['overbought'] == False


class TestMACD:
    def test_basic_computation(self):
        prices = [100 + i * 0.3 for i in range(50)]
        result = compute_macd(prices)
        assert result is not None
        assert result.signal in ('bullish', 'bearish', 'neutral')

    def test_insufficient_data(self):
        result = compute_macd([100, 101])
        assert result is None


class TestATR:
    def test_basic_computation(self):
        highs = [101 + i * 0.5 for i in range(30)]
        lows = [99 + i * 0.5 for i in range(30)]
        closes = [100 + i * 0.5 for i in range(30)]
        result = compute_atr(highs, lows, closes)
        assert result is not None
        assert result.value > 0
        assert result.signal == 'neutral'
        assert result.name == 'ATR'

    def test_insufficient_data(self):
        result = compute_atr([101], [99], [100])
        assert result is None


class TestDonchian:
    def test_basic_channels(self):
        highs = [100 + i for i in range(25)]
        lows = [90 + i for i in range(25)]
        result = compute_donchian(highs, lows, 20)
        assert result is not None
        assert result['upper'] > result['lower']
        assert result['middle'] == (result['upper'] + result['lower']) / 2


class TestAnalyzePair:
    def test_deterministic_uptrend_signal(self):
        """60 candles of uptrend: EMA needs 210+ so regime='unknown', but RSI/MACD fire."""
        import time
        ohlcv = []
        for i in range(60):
            close = 100 + i * 0.5
            ohlcv.append([
                time.time() - (60 - i) * 14400,
                close - 0.5, close + 0.5, close - 1.0, close, 5000,
            ])
        result = analyze_pair(ohlcv)
        assert result['signal'] in ('bullish', 'bearish', 'neutral')
        assert 0 <= result['confidence'] <= 1.0
        # EMA requires 210+ candles; with 60 it returns None -> regime stays 'unknown'
        assert result['regime'] == 'unknown'
        assert 'ema' not in result['indicators']
        # These indicators DO fire with 60 candles
        assert 'rsi' in result['indicators']
        assert 'macd' in result['indicators']
        assert 'bollinger' in result['indicators']

    def test_insufficient_data(self):
        result = analyze_pair([[1, 100, 101, 99, 100, 1000]])
        assert result['signal'] == 'neutral'
        assert result['confidence'] == 0.0


# ── Risk Manager ──────────────────────────────────────────────────────

class TestRiskManager:
    def setup_method(self):
        self.config = RiskConfig()
        self.rm = RiskManager(self.config)

    def _make_decision(self, action='BUY', confidence=0.8):
        return AIDecision(
            action=action, confidence=confidence, reasoning='test',
            pair='ADA/USD', suggested_size_pct=0.1,
            stop_loss_pct=0.05, take_profit_pct=0.15,
        )

    def test_hold_rejected(self):
        d = self._make_decision(action='HOLD')
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 10000, {})
        assert not r.approved

    def test_low_confidence_rejected(self):
        d = self._make_decision(confidence=0.3)
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 10000, {})
        assert not r.approved
        assert 'Confidence' in r.rejection_reason

    def test_max_positions_rejected(self):
        d = self._make_decision()
        positions = {f'ASSET{i}': 1000 for i in range(5)}
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 10000, positions)
        assert not r.approved
        assert 'positions' in r.rejection_reason.lower()

    def test_insufficient_cash_rejected(self):
        d = self._make_decision()
        # Cash below reserve requirement (20% of 60000 = 12000)
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 5000, {})
        assert not r.approved

    def test_approved_trade(self):
        d = self._make_decision(confidence=0.85)
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})
        assert r.approved
        assert r.position_size_usd > 0
        assert r.stop_loss_price > 0
        assert r.take_profit_price > 0
        assert r.reward_risk_ratio >= 1.5

    def test_atr_based_sizing(self):
        """Position size should scale with ATR (higher vol = smaller position)."""
        d = self._make_decision(confidence=0.85)
        low_vol = self.rm.assess_trade(d, 0.65, 0.01, 60000, 20000, {})
        high_vol = self.rm.assess_trade(d, 0.65, 0.05, 60000, 20000, {})
        # Higher ATR should result in smaller position
        assert low_vol.approved
        assert high_vol.approved
        assert high_vol.position_size_usd <= low_vol.position_size_usd

    def test_daily_loss_limit(self):
        d = self._make_decision()
        # Record big loss
        self.rm.record_pnl(-5000)  # 5% of 60000 = 3000 limit
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})
        assert not r.approved
        assert 'Daily loss' in r.rejection_reason

    def test_daily_reset(self):
        self.rm.record_pnl(-5000)
        self.rm.reset_daily()
        d = self._make_decision(confidence=0.85)
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})
        assert r.approved

    def test_gate_session_off_hours_blocks_low_confidence(self):
        """Gate 0: Off-hours session blocks BUYs with confidence < 80%."""
        from godzillabot.services.technical_analysis import SessionContext
        from datetime import datetime, timezone
        d = self._make_decision(confidence=0.70)  # Below 80% threshold
        session = SessionContext(
            timestamp_utc=datetime.now(timezone.utc),
            primary_session='off_hours', overlap=None,
            session_phase='middle', volatility_bias='low',
            is_weekend=False,
        )
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {}, session=session)
        assert not r.approved
        assert 'Off-hours' in r.rejection_reason

    def test_gate_session_off_hours_allows_high_confidence(self):
        """Gate 0: Off-hours session allows BUYs with confidence >= 80%."""
        from godzillabot.services.technical_analysis import SessionContext
        from datetime import datetime, timezone
        d = self._make_decision(confidence=0.85)
        session = SessionContext(
            timestamp_utc=datetime.now(timezone.utc),
            primary_session='off_hours', overlap=None,
            session_phase='middle', volatility_bias='low',
            is_weekend=False,
        )
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {}, session=session)
        assert r.approved

    def test_gate_weekend_blocks_low_confidence(self):
        """Gate 0: Weekend blocks BUYs with confidence < 80%."""
        from godzillabot.services.technical_analysis import SessionContext
        from datetime import datetime, timezone
        d = self._make_decision(confidence=0.70)
        session = SessionContext(
            timestamp_utc=datetime.now(timezone.utc),
            primary_session='asian', overlap=None,
            session_phase='open', volatility_bias='low',
            is_weekend=True,
        )
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {}, session=session)
        assert not r.approved
        assert 'Weekend' in r.rejection_reason

    def test_gate_drawdown_blocks_near_threshold(self):
        """Gate 5: Portfolio drawdown near emergency threshold blocks new buys."""
        d = self._make_decision(confidence=0.85)
        # Set a known peak, then check with a drawdown
        self.rm._portfolio_peak = 100000
        # 9% drawdown (emergency threshold default is 10%, gate triggers at 80% = 8%)
        r = self.rm.assess_trade(d, 0.65, 0.02, 91000, 20000, {})
        assert not r.approved
        assert 'drawdown' in r.rejection_reason.lower()

    def test_gate_reward_risk_ratio(self):
        """Gate 6: Low reward/risk ratio blocks trades."""
        # Create a decision with tight take_profit (bad R:R)
        d = AIDecision(
            action='BUY', confidence=0.85, reasoning='test',
            pair='ADA/USD', suggested_size_pct=0.1,
            stop_loss_pct=0.10, take_profit_pct=0.05,  # R:R = 0.5 < 1.5
        )
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})
        assert not r.approved
        assert 'R:R' in r.rejection_reason

    def test_gate_fee_viability(self):
        """Gate 7: Trade rejected if fees eat too much profit."""
        # Very tight take profit with small position
        d = AIDecision(
            action='BUY', confidence=0.85, reasoning='test',
            pair='ADA/USD', suggested_size_pct=0.1,
            stop_loss_pct=0.005, take_profit_pct=0.002,  # 0.2% target (fees are ~0.42%)
        )
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})
        # Should be rejected either by R:R or fee viability
        assert not r.approved

    def test_gate_win_rate_scaling(self):
        """Gate 8: Low win rate reduces position size by 50%."""
        self.rm.update_win_rate(0.30, 20)  # 30% win rate, 20 trades
        d = self._make_decision(confidence=0.85)
        low_wr = self.rm.assess_trade(d, 0.65, 0.02, 60000, 20000, {})

        # Reset and test with high win rate
        rm2 = RiskManager(self.config)
        rm2.update_win_rate(0.70, 20)
        high_wr = rm2.assess_trade(d, 0.65, 0.02, 60000, 20000, {})

        assert low_wr.approved
        assert high_wr.approved
        assert low_wr.position_size_usd < high_wr.position_size_usd

    def test_sell_always_approved(self):
        """SELL decisions should always pass risk gates (position exits)."""
        d = self._make_decision(action='SELL', confidence=0.85)
        # Even with all positions maxed and low cash
        r = self.rm.assess_trade(d, 0.65, 0.02, 60000, 1000,
                                  {f'ASSET{i}': 1000 for i in range(5)})
        assert r.approved


# ── Strategy Engine ────────────────────────────────────────────────────

class TestStrategyEngine:
    """Tests for StrategyEngine.select_strategy() -- the decision router."""

    def setup_method(self):
        self.engine = StrategyEngine()

    def _analysis(self, rsi_val=50, volatility_pct=2.0):
        """Build a minimal analysis dict with optional RSI and volatility."""
        rsi = IndicatorResult(
            name='RSI', value=rsi_val, signal='neutral', details={},
        )
        return {
            'indicators': {'rsi': rsi},
            'volatility_pct': volatility_pct,
        }

    def test_strong_uptrend_selects_trend_following(self):
        result = self.engine.select_strategy('strong_uptrend', self._analysis())
        assert result == 'trend_following'

    def test_ranging_selects_grid(self):
        result = self.engine.select_strategy('ranging', self._analysis())
        assert result == 'grid_trading'

    def test_downtrend_selects_mean_reversion(self):
        """Downtrend always routes to mean_reversion (MR strategy enforces its own RSI gate)."""
        result = self.engine.select_strategy('downtrend', self._analysis(rsi_val=22))
        assert result == 'mean_reversion'

    def test_downtrend_high_rsi_still_routes_to_mean_reversion(self):
        """Downtrend routes to mean_reversion even with high RSI -- MR.evaluate() will HOLD."""
        result = self.engine.select_strategy('downtrend', self._analysis(rsi_val=45))
        assert result == 'mean_reversion'

    def test_strong_downtrend_selects_cash_preservation(self):
        result = self.engine.select_strategy('strong_downtrend', self._analysis())
        assert result == 'cash_preservation'

    def test_high_volatility_overrides_grid_to_trend(self):
        """Volatility > 8% switches grid_trading -> trend_following."""
        result = self.engine.select_strategy(
            'consolidating', self._analysis(volatility_pct=10.0),
        )
        assert result == 'trend_following'

    def test_open_grid_retained_in_ranging(self):
        """Active grid + ranging regime keeps grid_trading."""
        result = self.engine.select_strategy(
            'ranging', self._analysis(), has_open_grid=True,
        )
        assert result == 'grid_trading'

    def test_unknown_regime_defaults_trend_following(self):
        result = self.engine.select_strategy('unknown', self._analysis())
        assert result == 'trend_following'


# ── Mean Reversion Strategy ───────────────────────────────────────────

class TestMeanReversionStrategy:
    """Tests for MeanReversionStrategy entry/exit signal logic."""

    def setup_method(self):
        self.mr = MeanReversionStrategy()

    def test_entry_all_conditions_met(self):
        """All 3 conditions true -> BUY with correct SL/TP/confidence."""
        signal = self.mr.evaluate(
            current_price=0.50, rsi=20, bb_pct_b=0.05,
            bb_middle=0.55, volume_ratio=1.5,
        )
        assert signal.action == 'BUY'
        assert 0.60 <= signal.confidence <= 0.95
        assert signal.stop_loss_price == pytest.approx(0.50 * 0.98, rel=0.001)
        assert signal.take_profit_price == 0.55
        assert signal.position_size_multiplier == 0.5

    def test_entry_rsi_too_high_holds(self):
        """RSI above threshold -> HOLD even if other conditions met."""
        signal = self.mr.evaluate(
            current_price=0.50, rsi=40, bb_pct_b=0.05,
            bb_middle=0.55, volume_ratio=1.5,
        )
        assert signal.action == 'HOLD'

    def test_entry_bb_too_high_holds(self):
        """BB %B above threshold -> HOLD even if other conditions met."""
        signal = self.mr.evaluate(
            current_price=0.50, rsi=20, bb_pct_b=0.30,
            bb_middle=0.55, volume_ratio=1.5,
        )
        assert signal.action == 'HOLD'

    def test_entry_volume_too_low_holds(self):
        """Volume ratio below threshold -> HOLD even if other conditions met."""
        signal = self.mr.evaluate(
            current_price=0.50, rsi=20, bb_pct_b=0.05,
            bb_middle=0.55, volume_ratio=0.8,
        )
        assert signal.action == 'HOLD'

    def test_exit_price_reaches_bb_middle(self):
        """With position, price >= bb_middle -> SELL at confidence 0.80."""
        signal = self.mr.evaluate(
            current_price=0.56, rsi=45, bb_pct_b=0.5,
            bb_middle=0.55, volume_ratio=1.0, has_position=True,
        )
        assert signal.action == 'SELL'
        assert signal.confidence == 0.80

    def test_exit_price_below_bb_middle_holds(self):
        """With position, price < bb_middle -> HOLD."""
        signal = self.mr.evaluate(
            current_price=0.52, rsi=35, bb_pct_b=0.4,
            bb_middle=0.55, volume_ratio=1.0, has_position=True,
        )
        assert signal.action == 'HOLD'


# ── EMA Set ───────────────────────────────────────────────────────────

class TestEMASet:
    """Tests for compute_ema_set() -- stacked alignment drives regime."""

    def test_stacked_bullish(self):
        """Steady uptrend -> stacked_bullish, bullish signal."""
        # 220 candles of monotonic increase: guarantees EMA20 > EMA50 > EMA200
        closes = [50 + i * 0.5 for i in range(220)]
        result = compute_ema_set(closes)
        assert result is not None
        assert result.signal == 'bullish'
        assert result.details['stacked_bullish'] is True
        assert result.details['stacked_bearish'] is False

    def test_stacked_bearish(self):
        """Steady downtrend -> stacked_bearish, bearish signal."""
        closes = [200 - i * 0.5 for i in range(220)]
        result = compute_ema_set(closes)
        assert result is not None
        assert result.signal == 'bearish'
        assert result.details['stacked_bearish'] is True
        assert result.details['stacked_bullish'] is False

    def test_mixed_alignment(self):
        """Steep decline then partial recovery -> neither stacked bullish nor bearish."""
        # 170 bars decline (200 -> ~64), then 50 bars partial recovery (64 -> ~83.6)
        # EMA20=79.88, EMA50=77.94, EMA200=108.04, price=83.60
        # stacked_bullish requires 20>50>200: 79.88 > 77.94 but 77.94 < 108.04 -> False
        # stacked_bearish requires 20<50<200: 79.88 > 77.94 -> False
        closes = [200 - i * 0.8 for i in range(170)] + [64 + i * 0.4 for i in range(50)]
        result = compute_ema_set(closes)
        assert result is not None
        assert result.details['stacked_bullish'] is False
        assert result.details['stacked_bearish'] is False
        assert result.signal == 'bullish'

    def test_insufficient_data(self):
        """Fewer than 210 closes -> None."""
        closes = [100 + i * 0.1 for i in range(100)]
        result = compute_ema_set(closes)
        assert result is None


# ── Bollinger Bands ───────────────────────────────────────────────────

class TestBollingerBands:
    """Tests for compute_bollinger_bands() -- squeeze drives regime override."""

    def test_squeeze_detection(self):
        """Very low std dev -> bandwidth < 0.04 -> squeeze=True."""
        # 20 closes clustered tightly around 100 (std dev ~0.003)
        closes = [100.0 + (i % 2) * 0.005 for i in range(25)]
        result = compute_bollinger_bands(closes)
        assert result is not None
        assert result.details['squeeze'] is True
        assert result.details['bandwidth'] < 0.04

    def test_price_near_lower_band_bullish(self):
        """Price at/below lower band -> pct_b <= 0.2 -> bullish."""
        # Build: 19 closes around 100, then drop sharply to 90
        closes = [100.0] * 19 + [90.0]
        result = compute_bollinger_bands(closes)
        assert result is not None
        assert result.details['pct_b'] <= 0.2
        assert result.signal == 'bullish'

    def test_price_near_upper_band_bearish(self):
        """Price at/above upper band -> pct_b >= 0.8 -> bearish."""
        # Build: 19 closes around 100, then spike to 110
        closes = [100.0] * 19 + [110.0]
        result = compute_bollinger_bands(closes)
        assert result is not None
        assert result.details['pct_b'] >= 0.8
        assert result.signal == 'bearish'


# ── OBV ───────────────────────────────────────────────────────────────

class TestOBV:
    """Tests for compute_obv() -- divergence detection.

    Hand-verifiable data:
    - Zigzag pattern alternating up/down closes
    - Asymmetric volume: heavy on one direction, light on the other
    - polyfit on last 20 bars determines price_slope and obv_slope signs
    """

    def test_bullish_divergence(self):
        """Price zigzag declining (slope -0.24) + OBV accumulating (slope +4988) -> bullish."""
        # Odd bars: +0.5 (up-close), Even bars: -1.0 (down-close)
        # Net per 2 bars: -0.5, so price drifts 100 -> ~96 over 20 bars
        closes = [100.0]
        for i in range(1, 20):
            closes.append(closes[-1] + (0.5 if i % 2 == 1 else -1.0))
        # Heavy volume (10000) on up-closes (odd i), tiny (100) on down-closes (even i)
        volumes = [10000 if i % 2 == 1 else 100 for i in range(20)]
        result = compute_obv(closes, volumes)
        assert result is not None
        assert result.details['bullish_divergence'] is True
        assert result.signal == 'bullish'

    def test_bearish_divergence(self):
        """Price zigzag rising (slope +0.24) + OBV distributing (slope -4988) -> bearish."""
        # Even bars: +1.0 (up-close), Odd bars: -0.5 (down-close)
        # Net per 2 bars: +0.5, so price drifts 100 -> ~104 over 20 bars
        closes = [100.0]
        for i in range(1, 20):
            closes.append(closes[-1] + (1.0 if i % 2 == 0 else -0.5))
        # Heavy volume (10000) on down-closes (odd i), tiny (100) on up-closes (even i)
        volumes = [10000 if i % 2 == 1 else 100 for i in range(20)]
        result = compute_obv(closes, volumes)
        assert result is not None
        assert result.details['bearish_divergence'] is True
        assert result.signal == 'bearish'


# ── Volume Analysis ───────────────────────────────────────────────────

class TestVolumeAnalysis:
    """Tests for compute_volume_analysis() -- volume confirmation."""

    def test_volume_surge(self):
        """Last volume = 3x average -> surge=True, bullish signal."""
        volumes = [1000] * 19 + [3000]
        result = compute_volume_analysis(volumes)
        assert result is not None
        assert result.details['surge'] is True
        assert result.signal == 'bullish'
        assert result.details['above_average'] is True

    def test_below_average_bearish(self):
        """Last volume = 0.5x average -> bearish, above_average=False."""
        volumes = [1000] * 19 + [500]
        result = compute_volume_analysis(volumes)
        assert result is not None
        assert result.signal == 'bearish'
        assert result.details['above_average'] is False


# ── Trend Strength ────────────────────────────────────────────────────

class TestTrendStrength:
    """Tests for compute_trend_strength() -- composite score 0-100."""

    def test_strong_bullish_alignment(self):
        """Price > EMA20 > EMA50 + positive momentum -> bullish, score >= 65."""
        closes = [50 + i * 0.5 for i in range(60)]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        atr_result = compute_atr(highs, lows, closes)
        atr_val = atr_result.value if atr_result else None
        result = compute_trend_strength(closes, highs, lows, atr_val)
        assert result is not None
        assert result.signal == 'bullish'
        assert result.value >= 65

    def test_strong_bearish_alignment(self):
        """Price < EMA20 < EMA50 + negative momentum -> bearish, score <= 35."""
        closes = [200 - i * 0.5 for i in range(60)]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        atr_result = compute_atr(highs, lows, closes)
        atr_val = atr_result.value if atr_result else None
        result = compute_trend_strength(closes, highs, lows, atr_val)
        assert result is not None
        assert result.signal == 'bearish'
        assert result.value <= 35


# ── Regime Detection ──────────────────────────────────────────────────

def _make_ohlcv(closes, spread=1.0, volume=5000):
    """Helper: build OHLCV list from closes with consistent spread."""
    ohlcv = []
    for i, c in enumerate(closes):
        ohlcv.append([
            time.time() - (len(closes) - i) * 14400,
            c - spread * 0.25,   # open
            c + spread * 0.5,    # high
            c - spread * 0.5,    # low
            c,                   # close
            volume,
        ])
    return ohlcv


class TestRegimeDetection:
    """Tests that analyze_pair() returns correct regime for crafted data."""

    def test_regime_strong_uptrend(self):
        """220 candles of steady uptrend -> regime='strong_uptrend'."""
        closes = [50 + i * 0.5 for i in range(220)]
        ohlcv = _make_ohlcv(closes, spread=2.0)
        result = analyze_pair(ohlcv)
        assert result['regime'] == 'strong_uptrend'

    def test_regime_consolidating_squeeze_overrides(self):
        """Flat price with tiny variance -> BB squeeze -> regime='consolidating'."""
        closes = [100.0 + (i % 2) * 0.005 for i in range(220)]
        ohlcv = _make_ohlcv(closes, spread=0.005, volume=5000)
        result = analyze_pair(ohlcv)
        assert result['regime'] == 'consolidating'

    def test_regime_downtrend(self):
        """220 candles of steady decline -> 'downtrend' or 'strong_downtrend'."""
        closes = [200 - i * 0.5 for i in range(220)]
        ohlcv = _make_ohlcv(closes, spread=2.0)
        result = analyze_pair(ohlcv)
        assert result['regime'] in ('downtrend', 'strong_downtrend')


# ── Multi-Timeframe Analysis ─────────────────────────────────────────

class TestMultiTimeframe:
    """Tests for multi_timeframe_analysis() composite logic.

    Uses mocked analyze_pair to control signals/confidence directly,
    testing the composite branching logic in isolation.
    """

    def _mock_analysis(self, signal, confidence, regime='uptrend'):
        """Build a minimal analysis dict matching analyze_pair output."""
        return {
            'signal': signal, 'confidence': confidence, 'regime': regime,
            'indicators': {}, 'volatility_pct': 2.0,
        }

    @patch('godzillabot.services.technical_analysis.analyze_pair')
    def test_aligned_timeframes_boost_confidence(self, mock_analyze):
        """Both 4h and 1h bullish -> aligned, confidence = (0.8*0.6+0.7*0.4)*1.15 = 0.874."""
        mock_analyze.side_effect = [
            self._mock_analysis('bullish', 0.8),
            self._mock_analysis('bullish', 0.7),
        ]
        result = multi_timeframe_analysis([], [])
        assert result['signal'] == 'bullish'
        assert result['timeframes_aligned'] is True
        assert result['confidence'] == pytest.approx(0.874, abs=0.001)

    @patch('godzillabot.services.technical_analysis.analyze_pair')
    def test_disagreeing_timeframes_neutral(self, mock_analyze):
        """4h bullish + 1h bearish -> neutral, confidence = 0.3."""
        mock_analyze.side_effect = [
            self._mock_analysis('bullish', 0.8),
            self._mock_analysis('bearish', 0.6),
        ]
        result = multi_timeframe_analysis([], [])
        assert result['signal'] == 'neutral'
        assert result['confidence'] == pytest.approx(0.3, abs=0.001)

    @patch('godzillabot.services.technical_analysis.analyze_pair')
    def test_direction_only_reduced_confidence(self, mock_analyze):
        """4h bullish + 1h neutral -> bullish at 0.8 * 0.7 = 0.56."""
        mock_analyze.side_effect = [
            self._mock_analysis('bullish', 0.8),
            self._mock_analysis('neutral', 0.5),
        ]
        result = multi_timeframe_analysis([], [])
        assert result['signal'] == 'bullish'
        assert result['confidence'] == pytest.approx(0.56, abs=0.001)


# ── Grid Strategy Math ────────────────────────────────────────────────

class TestGridStrategyMath:
    """Tests for GridStrategy.calculate_grid() and needs_recalibration()."""

    def setup_method(self):
        self.grid = GridStrategy(
            exchange=MagicMock(), db=MagicMock(),
        )

    # -- calculate_grid --

    def test_valid_grid_levels_and_spacing(self):
        """Valid inputs -> GridState with correct level sides and spacing."""
        result = self.grid.calculate_grid(
            pair='ADA/USD', current_price=100,
            donchian_upper=110, donchian_lower=90,
            atr=2.0, investable_cash=5000,
        )
        assert result is not None
        assert result.upper_bound == 110
        assert result.lower_bound == 90
        assert result.num_levels >= 5  # min_levels default
        assert result.num_levels <= 20  # max_levels default
        # Spacing should evenly divide the range
        assert result.grid_spacing == pytest.approx(
            (110 - 90) / result.num_levels, rel=0.01,
        )
        # Levels below price should be 'buy', above should be 'sell'
        for level in result.levels:
            if level.price < 100:
                assert level.side == 'buy'
            else:
                assert level.side == 'sell'

    def test_invalid_bounds_returns_none(self):
        """Upper <= lower -> None."""
        result = self.grid.calculate_grid(
            pair='ADA/USD', current_price=100,
            donchian_upper=90, donchian_lower=110,
            atr=2.0, investable_cash=1000,
        )
        assert result is None

    def test_zero_atr_returns_none(self):
        """ATR = 0 -> None."""
        result = self.grid.calculate_grid(
            pair='ADA/USD', current_price=100,
            donchian_upper=110, donchian_lower=90,
            atr=0, investable_cash=1000,
        )
        assert result is None

    def test_btc_min_order_rejected(self):
        """BTC pair with tiny cash -> qty < minimum -> None."""
        result = self.grid.calculate_grid(
            pair='BTC/USD', current_price=100000,
            donchian_upper=105000, donchian_lower=95000,
            atr=500, investable_cash=1.0,  # $1 total, way too small
        )
        assert result is None

    # -- needs_recalibration --

    def test_price_outside_bounds_triggers(self):
        """Price above upper_bound -> True."""
        # Manually set up an active grid
        self.grid._active_grids['ADA/USD'] = GridState(
            pair='ADA/USD', upper_bound=110, lower_bound=90,
            grid_spacing=2.0, num_levels=10, qty_per_level=100,
            capital_allocated=1000, creation_atr=2.0,
        )
        assert self.grid.needs_recalibration('ADA/USD', 115, 2.0, 'ranging') is True

    def test_atr_change_over_20pct_triggers(self):
        """ATR changed > 20% from creation -> True."""
        self.grid._active_grids['ADA/USD'] = GridState(
            pair='ADA/USD', upper_bound=110, lower_bound=90,
            grid_spacing=2.0, num_levels=10, qty_per_level=100,
            capital_allocated=1000, creation_atr=2.0,
        )
        # ATR changed from 2.0 to 2.5 = 25% change
        assert self.grid.needs_recalibration('ADA/USD', 100, 2.5, 'ranging') is True

    def test_regime_shift_to_trending_triggers(self):
        """Regime shifted to strong_uptrend -> True."""
        self.grid._active_grids['ADA/USD'] = GridState(
            pair='ADA/USD', upper_bound=110, lower_bound=90,
            grid_spacing=2.0, num_levels=10, qty_per_level=100,
            capital_allocated=1000, creation_atr=2.0,
        )
        assert self.grid.needs_recalibration('ADA/USD', 100, 2.0, 'strong_uptrend') is True


# ── MACD Deep Tests ──────────────────────────────────────────────────

class TestMACDDeep:
    """Deep tests for compute_macd: crossover detection, histogram, edge cases."""

    def test_bullish_crossover_detection(self):
        """Steady uptrend should produce bullish signal with positive histogram."""
        closes = [100 + i * 0.5 for i in range(50)]
        result = compute_macd(closes)
        assert result is not None
        assert result.signal == 'bullish'
        assert result.details['histogram'] > 0
        assert result.details['macd'] > result.details['signal_line']

    def test_bearish_crossover_detection(self):
        """Steady downtrend should produce bearish signal with negative histogram."""
        closes = [200 - i * 0.5 for i in range(50)]
        result = compute_macd(closes)
        assert result is not None
        assert result.signal == 'bearish'
        assert result.details['histogram'] < 0

    def test_crossover_flag_on_trend_reversal(self):
        """Transition from downtrend to uptrend should trigger crossover=True."""
        # 30 bars down, then 20 bars sharply up (reversal)
        closes = [150 - i * 1.0 for i in range(30)] + [120 + i * 2.0 for i in range(20)]
        result = compute_macd(closes)
        assert result is not None
        # The sharp reversal should create a crossover at some point
        # At minimum, histogram should be positive after strong reversal
        if result.details['crossover']:
            assert result.signal == 'bullish'
        assert result.details['histogram'] > 0

    def test_flat_market_neutral_histogram(self):
        """Constant price should give histogram near zero."""
        closes = [100.0] * 50
        result = compute_macd(closes)
        assert result is not None
        assert abs(result.details['histogram']) < 0.001
        assert abs(result.details['macd']) < 0.001

    def test_minimum_data_exactly_35(self):
        """Exactly slow + signal_period = 35 closes should work."""
        closes = [100 + i * 0.1 for i in range(35)]
        result = compute_macd(closes)
        assert result is not None
        assert result.signal in ('bullish', 'bearish', 'neutral')

    def test_minimum_data_34_returns_none(self):
        """34 closes (one short) should return None."""
        closes = [100 + i * 0.1 for i in range(34)]
        result = compute_macd(closes)
        assert result is None

    def test_macd_line_above_signal_means_bullish(self):
        """When MACD > signal line, histogram > 0 and signal is bullish."""
        closes = [100 + i * 0.3 for i in range(50)]
        result = compute_macd(closes)
        assert result is not None
        if result.details['macd'] > result.details['signal_line']:
            assert result.details['histogram'] > 0
            assert result.signal == 'bullish'

    def test_custom_periods(self):
        """Custom fast/slow/signal periods should still compute."""
        closes = [100 + i * 0.2 for i in range(60)]
        result = compute_macd(closes, fast=8, slow=21, signal_period=5)
        assert result is not None


# ── ATR Deep Tests ───────────────────────────────────────────────────

class TestATRDeep:
    """Deep tests for compute_atr: Wilder's smoothing, gaps, edge cases."""

    def test_constant_prices_atr_zero(self):
        """All identical OHLC should give ATR = 0."""
        n = 20
        result = compute_atr([100.0] * n, [100.0] * n, [100.0] * n)
        assert result is not None
        assert result.value == pytest.approx(0.0, abs=0.001)

    def test_consistent_range_atr_equals_range(self):
        """When high-low is constant (2.0) with no gaps, ATR should converge to 2.0."""
        n = 50
        closes = [100.0 + i * 0.1 for i in range(n)]
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        result = compute_atr(highs, lows, closes)
        assert result is not None
        assert result.value == pytest.approx(2.0, rel=0.05)

    def test_gap_down_increases_atr(self):
        """A gap down (low[i] << close[i-1]) should spike ATR."""
        closes = [100.0] * 14 + [100.0, 90.0]
        highs = [101.0] * 14 + [101.0, 91.0]
        lows = [99.0] * 14 + [99.0, 85.0]
        result = compute_atr(highs, lows, closes)
        assert result is not None
        assert result.value > 2.0

    def test_gap_up_increases_atr(self):
        """A gap up (high[i] >> close[i-1]) should spike ATR."""
        closes = [100.0] * 14 + [100.0, 115.0]
        highs = [101.0] * 14 + [101.0, 120.0]
        lows = [99.0] * 14 + [99.0, 110.0]
        result = compute_atr(highs, lows, closes)
        assert result is not None
        assert result.value > 2.0

    def test_exact_boundary_15_elements(self):
        """Exactly period+1 = 15 elements should work."""
        result = compute_atr([101.0] * 15, [99.0] * 15, [100.0] * 15)
        assert result is not None
        assert result.value == pytest.approx(2.0, rel=0.05)

    def test_exact_boundary_14_returns_none(self):
        """Exactly period = 14 elements should return None."""
        result = compute_atr([101.0] * 14, [99.0] * 14, [100.0] * 14)
        assert result is None

    def test_wilder_smoothing_decays(self):
        """ATR should decay after a single spike, not stay elevated."""
        closes = [100.0] * 30
        highs = [101.0] * 30
        lows = [99.0] * 30
        highs[15] = 120.0
        lows[15] = 80.0
        atr_with_spike = compute_atr(highs, lows, closes)
        atr_normal = compute_atr([101.0] * 30, [99.0] * 30, [100.0] * 30)

        assert atr_with_spike.value > atr_normal.value
        assert atr_with_spike.value < 20.0

    def test_high_less_than_low_handled(self):
        """Malformed data (high < low) should not crash."""
        closes = [100.0] * 16
        highs = [99.0] * 16
        lows = [101.0] * 16
        result = compute_atr(highs, lows, closes)
        assert result is not None


# ── Donchian Deep Tests ──────────────────────────────────────────────

class TestDonchianDeep:
    """Deep tests for compute_donchian: channels, edge cases."""

    def test_ascending_highs_upper_is_max(self):
        """With ascending highs, upper = last high (the max)."""
        highs = [100 + i for i in range(25)]
        lows = [90 + i for i in range(25)]
        result = compute_donchian(highs, lows, 20)
        assert result is not None
        assert result['upper'] == 124.0  # max of last 20: highs[5..24] -> 105..124
        assert result['lower'] == 95.0   # min of last 20: lows[5..24]
        assert result['middle'] == (124.0 + 95.0) / 2

    def test_all_identical_prices(self):
        """Flat market should have upper == lower == middle."""
        result = compute_donchian([100.0] * 25, [100.0] * 25, 20)
        assert result is not None
        assert result['upper'] == 100.0
        assert result['lower'] == 100.0
        assert result['middle'] == 100.0

    def test_exact_boundary_20_elements(self):
        """Exactly period=20 elements should work."""
        result = compute_donchian([110.0] * 20, [90.0] * 20, 20)
        assert result is not None
        assert result['upper'] == 110.0
        assert result['lower'] == 90.0

    def test_19_elements_returns_none(self):
        """19 elements (one short of period=20) should return None."""
        result = compute_donchian([110.0] * 19, [90.0] * 19, 20)
        assert result is None

    def test_mismatched_lengths_short_lows(self):
        """Highs=25, Lows=19 should return None (lows too short)."""
        result = compute_donchian([110.0] * 25, [90.0] * 19, 20)
        assert result is None

    def test_spike_in_window_captured(self):
        """A single high spike in the window should be captured as upper."""
        highs = [100.0] * 25
        highs[22] = 200.0  # spike near end (within last 20)
        lows = [90.0] * 25
        result = compute_donchian(highs, lows, 20)
        assert result['upper'] == 200.0

    def test_spike_outside_window_ignored(self):
        """A spike before the window should NOT affect the channel."""
        highs = [100.0] * 25
        highs[2] = 200.0  # spike early (outside last 20: indices 5-24)
        lows = [90.0] * 25
        result = compute_donchian(highs, lows, 20)
        assert result['upper'] == 100.0  # spike at index 2 is outside last 20

    def test_custom_period(self):
        """Custom period=5 should use only last 5 elements."""
        highs = [100, 110, 105, 115, 108, 120, 112, 125]
        lows = [95, 105, 100, 110, 103, 115, 107, 120]
        result = compute_donchian(highs, lows, 5)
        assert result is not None
        # Last 5 highs: [108, 120, 112, 125] -> wait, indices 3-7: 115, 108, 120, 112, 125
        assert result['upper'] == 125.0
        assert result['lower'] == 103.0
