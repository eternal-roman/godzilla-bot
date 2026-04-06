"""Tests for SentimentService: classification boundaries, cache fallback, API failure."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from godzillabot.services.sentiment_service import SentimentService


class TestClassify:
    """Tests for SentimentService._classify() — pure function, deterministic boundaries."""

    def test_extreme_fear_zero(self):
        assert SentimentService._classify(0) == 'Extreme Fear'

    def test_extreme_fear_boundary_25(self):
        """Exactly 25 should be Extreme Fear (<=25)."""
        assert SentimentService._classify(25) == 'Extreme Fear'

    def test_fear_just_above_25(self):
        assert SentimentService._classify(25.01) == 'Fear'

    def test_fear_boundary_45(self):
        """Exactly 45 should be Fear (<=45)."""
        assert SentimentService._classify(45) == 'Fear'

    def test_greed_just_above_45(self):
        assert SentimentService._classify(45.01) == 'Greed'

    def test_greed_mid_range(self):
        assert SentimentService._classify(60) == 'Greed'

    def test_greed_boundary_75(self):
        """Exactly 75 should be Greed (<=75)."""
        assert SentimentService._classify(75) == 'Greed'

    def test_extreme_greed_just_above_75(self):
        assert SentimentService._classify(75.01) == 'Extreme Greed'

    def test_extreme_greed_100(self):
        assert SentimentService._classify(100) == 'Extreme Greed'


class TestSentimentFallback:
    """Tests for get_fear_greed() fallback chain and caching."""

    def _make_failing_session(self):
        """Create a mock aiohttp session where all requests raise."""
        session = MagicMock()
        session.closed = False  # pass the _get_session guard
        # session.get(url) used as `async with session.get(url) as resp:`
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(side_effect=Exception("Connection failed"))
        ctx.__aexit__ = AsyncMock(return_value=False)
        session.get.return_value = ctx
        return session

    @pytest.mark.asyncio
    async def test_both_apis_fail_returns_neutral(self):
        """When both APIs fail and no cache, return neutral (50, available=False)."""
        service = SentimentService()
        service._session = self._make_failing_session()

        result = await service.get_fear_greed()

        assert result['available'] is False
        assert result['value'] == 50
        assert result['classification'] == 'Neutral'  # explicit neutral, not _classify(50)

    @pytest.mark.asyncio
    async def test_cached_value_returned_on_failure(self):
        """When APIs fail but cache exists, return cached value."""
        service = SentimentService()
        service._session = self._make_failing_session()
        # Seed the cache
        service._cached_data = {
            'value': 20, 'classification': 'Extreme Fear',
            'available': True, 'source': 'cached',
        }

        result = await service.get_fear_greed()

        assert result['value'] == 20
        assert result['classification'] == 'Extreme Fear'
