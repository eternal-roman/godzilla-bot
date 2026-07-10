"""SentimentService: classification boundaries, cache fallback, API failure."""

import pytest
from unittest.mock import AsyncMock, MagicMock

from services.sentiment_service import SentimentService


class TestClassify:
    @pytest.mark.parametrize(
        "value,expected",
        [
            (0, "Extreme Fear"),
            (25, "Extreme Fear"),
            (25.01, "Fear"),
            (45, "Fear"),
            (45.01, "Greed"),
            (60, "Greed"),
            (75, "Greed"),
            (75.01, "Extreme Greed"),
            (100, "Extreme Greed"),
        ],
    )
    def test_boundaries(self, value, expected):
        assert SentimentService._classify(value) == expected


class TestSentimentFallback:
    def _make_failing_session(self):
        session = MagicMock()
        session.closed = False
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(side_effect=Exception("Connection failed"))
        ctx.__aexit__ = AsyncMock(return_value=False)
        session.get.return_value = ctx
        return session

    @pytest.mark.asyncio
    async def test_both_apis_fail_returns_neutral(self):
        service = SentimentService()
        service._session = self._make_failing_session()
        result = await service.get_fear_greed()
        assert result["available"] is False
        assert result["value"] == 50
        assert result["classification"] == "Neutral"

    @pytest.mark.asyncio
    async def test_cached_value_returned_on_failure(self):
        service = SentimentService()
        service._session = self._make_failing_session()
        service._cached_data = {
            "value": 20,
            "classification": "Extreme Fear",
            "available": True,
            "source": "cached",
        }
        result = await service.get_fear_greed()
        assert result["value"] == 20
        assert result["classification"] == "Extreme Fear"
