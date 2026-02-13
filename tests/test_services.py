"""Tests for services: fee calculator, technical analysis, risk manager, portfolio tracker."""

import pytest
import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from godzillabot.services.fee_calculator import (
    calculate_fees, is_trade_viable, get_fee_rates, FeeRates,
)
from godzillabot.services.technical_analysis import (
    compute_rsi, compute_macd, compute_atr, compute_donchian, analyze_pair,
)
from godzillabot.services.risk_manager import RiskManager
from godzillabot.services.ai_decision_engine import AIDecision, MarketContext
from godzillabot.config import RiskConfig


# ── Fee Calculator ─────────────────────────────────────────────────────

class TestFeeCalculator:
    def test_tier_0_rates(self):
        """Tier 0 rates should be 0.16% maker, 0.26% taker."""
        rates = get_fee_rates(Decimal('0'))
        assert rates.maker == Decimal('0.0016')
        assert rates.taker == Decimal('0.0026')

    def test_round_trip_fees_accurate(self):
        """Round-trip taker fees on $1000 should be $5.20 (0.52%)."""
        fees = calculate_fees(Decimal('1000'))
        assert float(fees.round_trip_fee_usd) == pytest.approx(5.20, abs=0.01)
        assert float(fees.fee_pct) == pytest.approx(0.52, abs=0.01)

    def test_no_2x_inflation(self):
        """CRITICAL: Fees must NOT be doubled. Old bug had 2x weighting."""
        fees = calculate_fees(Decimal('10000'))
        # At tier 0 taker: 0.26% * 2 (entry+exit) = 0.52% total
        assert float(fees.round_trip_fee_usd) == pytest.approx(52.0, abs=0.1)
        # NOT $104 (which would be the old 2x bug)
        assert float(fees.round_trip_fee_usd) < 60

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
    def test_basic_computation(self):
        # Moderate uptrend with some noise should give RSI in reasonable range
        import random
        random.seed(99)
        prices = [100]
        for _ in range(29):
            prices.append(prices[-1] + random.uniform(-0.3, 0.8))
        result = compute_rsi(prices)
        assert result is not None
        assert 0 <= result.value <= 100
        assert result.signal in ('bullish', 'bearish', 'neutral')

    def test_strong_uptrend_overbought(self):
        # Perfect uptrend -> RSI near 100 -> overbought -> bearish signal
        prices = [100 + i * 2.0 for i in range(30)]
        result = compute_rsi(prices)
        assert result is not None
        assert result.value > 70
        assert result.signal == 'bearish'  # overbought is bearish
        assert result.details['overbought']

    def test_insufficient_data(self):
        result = compute_rsi([100, 101, 102])
        assert result is None

    def test_overbought(self):
        # Strong uptrend
        prices = [100 + i * 2 for i in range(30)]
        result = compute_rsi(prices)
        assert result is not None
        assert result.details['overbought'] or result.value > 60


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
        assert result > 0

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
    def test_full_analysis(self):
        import time, random
        random.seed(123)
        ohlcv = []
        price = 100
        for i in range(60):
            price *= (1 + random.uniform(-0.02, 0.025))
            ohlcv.append([
                time.time() - (60 - i) * 14400,
                price * 0.99, price * 1.01, price * 0.98, price, 5000,
            ])
        result = analyze_pair(ohlcv)
        assert result['signal'] in ('bullish', 'bearish', 'neutral')
        assert 0 <= result['confidence'] <= 1.0
        assert 'rsi' in result['indicators'] or 'macd' in result['indicators']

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
        if low_vol.approved and high_vol.approved:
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
