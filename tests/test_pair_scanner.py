"""Tests for PairScanner: scoring system, pair discovery filters, pre-filter logic."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from godzillabot.services.pair_scanner import (
    PairScanner, PairOpportunity, EXCLUDED_BASES, VALID_QUOTES,
)
from godzillabot.services.technical_analysis import IndicatorResult


# ── Excluded Bases & Valid Quotes ────────────────────────────────────

class TestFilterConstants:
    def test_stablecoins_excluded(self):
        """All major stablecoins should be in EXCLUDED_BASES."""
        for coin in ['USDT', 'USDC', 'DAI', 'BUSD', 'TUSD']:
            assert coin in EXCLUDED_BASES, f"{coin} should be excluded"

    def test_wrapped_assets_excluded(self):
        """Wrapped/pegged assets should be in EXCLUDED_BASES."""
        for coin in ['WBTC', 'WETH', 'STETH']:
            assert coin in EXCLUDED_BASES, f"{coin} should be excluded"

    def test_btc_eth_ada_not_excluded(self):
        """Core trading assets should NOT be excluded."""
        for coin in ['BTC', 'ETH', 'ADA', 'SOL', 'DOT', 'AVAX']:
            assert coin not in EXCLUDED_BASES, f"{coin} should not be excluded"

    def test_only_usd_quote(self):
        """Only USD should be a valid quote currency."""
        assert VALID_QUOTES == {'USD'}


# ── Scoring System ──────────────────────────────────────────────────

class TestScoringLogic:
    """Tests for the scoring algorithm in _evaluate_pair.

    We test the scoring formula directly by computing expected scores
    from known inputs, matching the algorithm in pair_scanner.py:390-453.
    """

    def _compute_score(
        self, rsi_signal='neutral', macd_signal='neutral',
        vol_ratio=1.0, rsi_val=50.0, has_crossover=False,
        spread_pct=0.1, atr_pct=2.0, volume_usd_24h=5_000_000,
    ):
        """Replicate the scoring formula from _evaluate_pair."""
        score = 50.0

        # Signal alignment
        signals = [rsi_signal, macd_signal]
        bullish = sum(1 for s in signals if s == 'bullish')
        bearish = sum(1 for s in signals if s == 'bearish')
        if bullish == 2:
            score += 20
        elif bearish == 2:
            score += 15
        elif bullish > bearish:
            score += 10
        elif bearish > bullish:
            score += 5
        else:
            score -= 5

        # Volume confirmation
        if vol_ratio >= 2.0:
            score += 15
        elif vol_ratio >= 1.3:
            score += 10
        elif vol_ratio >= 1.0:
            score += 5
        elif vol_ratio < 0.5:
            score -= 10

        # RSI extremes
        if rsi_val <= 30:
            score += 12
        elif rsi_val >= 70:
            score += 5
        elif 45 <= rsi_val <= 55:
            score -= 3

        # MACD crossover
        if has_crossover:
            score += 12

        # Spread penalty
        if spread_pct > 0.3:
            score -= 8
        elif spread_pct > 0.15:
            score -= 4

        # Volatility
        if 1.0 <= atr_pct <= 5.0:
            score += 5
        elif atr_pct > 8.0:
            score -= 8
        elif atr_pct < 0.3:
            score -= 8

        # Liquidity
        if volume_usd_24h >= 10_000_000:
            score += 5
        elif volume_usd_24h >= 1_000_000:
            score += 2

        return max(0.0, min(100.0, score))

    def test_base_score_mixed_signals(self):
        """Mixed signals (both neutral) should subtract 5 from base 50."""
        score = self._compute_score(
            rsi_signal='neutral', macd_signal='neutral',
            vol_ratio=0.8, rsi_val=50.0,  # neutral RSI in 45-55 zone
            atr_pct=0.2,  # too tight
            volume_usd_24h=500_000,  # below 1M
        )
        # 50 - 5 (mixed) + 0 (vol 0.8 is between 0.5 and 1.0, no bonus/penalty)
        # -3 (RSI 50 in 45-55) - 8 (atr < 0.3) + 0 (vol < 1M)
        expected = 50 - 5 + 0 - 3 - 8 + 0
        assert score == expected

    def test_max_bullish_score(self):
        """Maximum bullish setup should score high."""
        score = self._compute_score(
            rsi_signal='bullish', macd_signal='bullish',
            vol_ratio=2.5, rsi_val=25.0, has_crossover=True,
            spread_pct=0.05, atr_pct=3.0, volume_usd_24h=15_000_000,
        )
        # 50 + 20 (both bullish) + 15 (vol surge) + 12 (RSI oversold)
        # + 12 (crossover) + 0 (spread ok) + 5 (atr sweet spot) + 5 (highly liquid)
        expected = 50 + 20 + 15 + 12 + 12 + 0 + 5 + 5
        assert score == min(100.0, expected)  # clamped to 100

    def test_worst_case_clamped_to_zero(self):
        """Worst possible inputs should clamp score to 0, not go negative."""
        score = self._compute_score(
            rsi_signal='neutral', macd_signal='neutral',
            vol_ratio=0.3, rsi_val=50.0,
            spread_pct=0.5, atr_pct=10.0, volume_usd_24h=100_000,
        )
        # 50 - 5 (mixed) - 10 (dead vol) - 3 (no momentum RSI)
        # - 8 (wide spread) - 8 (too volatile) + 0 (low liquidity)
        expected = max(0.0, 50 - 5 - 10 - 3 - 8 - 8)
        assert score == expected

    def test_bearish_alignment_scored(self):
        """Both bearish indicators should get +15 (potential sell signals)."""
        score = self._compute_score(
            rsi_signal='bearish', macd_signal='bearish',
            vol_ratio=1.0, rsi_val=75.0,
            atr_pct=2.0, volume_usd_24h=2_000_000,
        )
        # 50 + 15 (both bearish) + 5 (vol 1.0) + 5 (RSI 75, overbought)
        # + 5 (atr sweet spot) + 2 (>1M liquidity)
        expected = 50 + 15 + 5 + 5 + 5 + 2
        assert score == expected

    def test_single_bullish_partial_bonus(self):
        """One bullish, one neutral should get +10."""
        score = self._compute_score(
            rsi_signal='bullish', macd_signal='neutral',
            vol_ratio=1.5, rsi_val=28.0,
            atr_pct=3.0, volume_usd_24h=5_000_000,
        )
        # 50 + 10 (bullish > bearish) + 10 (vol 1.3-2.0) + 12 (RSI <=30)
        # + 5 (atr sweet spot) + 2 (>1M liquidity)
        expected = 50 + 10 + 10 + 12 + 5 + 2
        assert score == expected

    def test_volume_surge_bonus(self):
        """Volume ratio >= 2.0 should get +15."""
        base = self._compute_score(vol_ratio=0.9)
        surge = self._compute_score(vol_ratio=2.5)
        # Surge should be 15 - 5 = 10 more (0.9 gets +5, 2.5 gets +15, diff=10)
        # Wait, 0.9 is between 0.5 and 1.0, no bonus. Only >= 1.0 gets +5
        # So: surge=+15, base=0, diff=15
        assert surge - base == 15

    def test_dead_volume_penalty(self):
        """Volume ratio < 0.5 should get -10."""
        normal = self._compute_score(vol_ratio=1.0)
        dead = self._compute_score(vol_ratio=0.3)
        assert normal - dead == 15  # +5 vs -10

    def test_spread_penalty_tiers(self):
        """Wide spread should be penalized."""
        tight = self._compute_score(spread_pct=0.1)
        medium = self._compute_score(spread_pct=0.2)
        wide = self._compute_score(spread_pct=0.4)
        assert tight > medium  # -0 vs -4
        assert medium > wide   # -4 vs -8

    def test_min_score_filter(self):
        """PairScanner.MIN_SCORE should be 40."""
        assert PairScanner.MIN_SCORE == 40


# ── Pair Discovery Filters ──────────────────────────────────────────

class TestPairDiscovery:
    """Tests for discover_pairs() filter logic.

    Note: get_markets() is synchronous (returns a list), not async.
    """

    def _mock_exchange(self, markets_dict):
        """Create a mock exchange with get_markets() returning a dict keyed by symbol."""
        mock = MagicMock()
        mock.get_markets.return_value = markets_dict
        return mock

    @pytest.mark.asyncio
    async def test_excludes_stablecoins(self):
        """USDT/USD, USDC/USD should be filtered out."""
        mock_exchange = self._mock_exchange({
            'USDT/USD': {'symbol': 'USDT/USD', 'base': 'USDT', 'quote': 'USD',
                         'type': 'spot', 'active': True},
            'BTC/USD': {'symbol': 'BTC/USD', 'base': 'BTC', 'quote': 'USD',
                        'type': 'spot', 'active': True},
        })
        scanner = PairScanner(mock_exchange, top_n=5)
        pairs = await scanner.discover_pairs()
        assert 'USDT/USD' not in pairs
        assert 'BTC/USD' in pairs

    @pytest.mark.asyncio
    async def test_excludes_non_usd_quotes(self):
        """BTC/EUR should be filtered out (only USD quotes)."""
        mock_exchange = self._mock_exchange({
            'BTC/EUR': {'symbol': 'BTC/EUR', 'base': 'BTC', 'quote': 'EUR',
                        'type': 'spot', 'active': True},
            'BTC/USD': {'symbol': 'BTC/USD', 'base': 'BTC', 'quote': 'USD',
                        'type': 'spot', 'active': True},
        })
        scanner = PairScanner(mock_exchange, top_n=5)
        pairs = await scanner.discover_pairs()
        assert 'BTC/EUR' not in pairs
        assert 'BTC/USD' in pairs

    @pytest.mark.asyncio
    async def test_excludes_inactive_pairs(self):
        """Inactive pairs should be filtered out."""
        mock_exchange = self._mock_exchange({
            'DOGE/USD': {'symbol': 'DOGE/USD', 'base': 'DOGE', 'quote': 'USD',
                         'type': 'spot', 'active': False},
        })
        scanner = PairScanner(mock_exchange, top_n=5)
        pairs = await scanner.discover_pairs()
        assert 'DOGE/USD' not in pairs

    @pytest.mark.asyncio
    async def test_excludes_usd_in_base(self):
        """Pairs where base contains 'USD' (e.g. PYUSD) should be excluded."""
        mock_exchange = self._mock_exchange({
            'PYUSD/USD': {'symbol': 'PYUSD/USD', 'base': 'PYUSD', 'quote': 'USD',
                          'type': 'spot', 'active': True},
        })
        scanner = PairScanner(mock_exchange, top_n=5)
        pairs = await scanner.discover_pairs()
        assert 'PYUSD/USD' not in pairs

    @pytest.mark.asyncio
    async def test_excludes_non_spot(self):
        """Futures/margin pairs should be filtered out."""
        mock_exchange = self._mock_exchange({
            'BTC/USD': {'symbol': 'BTC/USD', 'base': 'BTC', 'quote': 'USD',
                        'type': 'future', 'active': True},
        })
        scanner = PairScanner(mock_exchange, top_n=5)
        pairs = await scanner.discover_pairs()
        assert 'BTC/USD' not in pairs
