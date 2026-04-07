"""Tests for KrakenWebSocketFeed: book updates, imbalance, spread calculations."""

import pytest
from unittest.mock import MagicMock
from services.websocket_feed import KrakenWebSocketFeed


@pytest.fixture
def feed():
    """Create a WebSocket feed instance for testing (never connects)."""
    f = KrakenWebSocketFeed()
    f._book_depth = 25
    return f


# ── Bid/Ask Imbalance ────────────────────────────────────────────────

class TestBidAskImbalance:
    async def test_no_book_returns_neutral(self, feed):
        """No cached book data should return 1.0 (neutral)."""
        assert await feed.get_bid_ask_imbalance('BTC/USD') == 1.0

    async def test_equal_volume_returns_one(self, feed):
        """Equal bid and ask volume should return 1.0."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100, 'qty': 10}] * 5,
            'asks': [{'price': 101, 'qty': 10}] * 5,
        }
        assert await feed.get_bid_ask_imbalance('BTC/USD', depth=5) == pytest.approx(1.0)

    async def test_heavy_bid_pressure(self, feed):
        """More bid volume than ask should return > 1.0."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100, 'qty': 100}],
            'asks': [{'price': 101, 'qty': 10}],
        }
        result = await feed.get_bid_ask_imbalance('BTC/USD', depth=5)
        assert result == pytest.approx(10.0)

    async def test_heavy_ask_pressure(self, feed):
        """More ask volume than bid should return < 1.0."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100, 'qty': 10}],
            'asks': [{'price': 101, 'qty': 100}],
        }
        result = await feed.get_bid_ask_imbalance('BTC/USD', depth=5)
        assert result == pytest.approx(0.1)

    async def test_zero_ask_volume_returns_neutral(self, feed):
        """Zero ask volume should return 1.0 (not division by zero)."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100, 'qty': 50}],
            'asks': [{'price': 101, 'qty': 0}],
        }
        assert await feed.get_bid_ask_imbalance('BTC/USD') == 1.0

    async def test_empty_book_returns_neutral(self, feed):
        """Empty bids/asks lists should return 1.0."""
        feed._book_cache['BTC/USD'] = {'bids': [], 'asks': []}
        assert await feed.get_bid_ask_imbalance('BTC/USD') == 1.0

    async def test_depth_limit_respected(self, feed):
        """Only 'depth' levels should be summed, not the entire book."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100 - i, 'qty': 10} for i in range(20)],
            'asks': [{'price': 101 + i, 'qty': 10} for i in range(20)],
        }
        # depth=3 -> 30 bid vol / 30 ask vol = 1.0
        assert await feed.get_bid_ask_imbalance('BTC/USD', depth=3) == pytest.approx(1.0)

    async def test_missing_qty_field_treated_as_zero(self, feed):
        """Levels without 'qty' key should contribute 0 volume."""
        feed._book_cache['BTC/USD'] = {
            'bids': [{'price': 100}],  # no qty
            'asks': [{'price': 101, 'qty': 10}],
        }
        # bid_vol=0, ask_vol=10 -> but bid_vol/ask_vol would be 0/10=0, not 1.0
        # Actually: bid_vol = sum(float(lvl.get('qty', 0))) = 0, ask_vol = 10
        # 0 / 10 = 0.0
        assert await feed.get_bid_ask_imbalance('BTC/USD') == pytest.approx(0.0)


# ── Spread Calculation ───────────────────────────────────────────────

class TestSpread:
    async def test_no_ticker_returns_none(self, feed):
        """No cached ticker data should return None."""
        assert await feed.get_spread('BTC/USD') is None

    async def test_normal_spread(self, feed):
        """Standard bid/ask spread calculation."""
        feed._price_cache['BTC/USD'] = {'bid': 100000, 'ask': 100100}
        result = await feed.get_spread('BTC/USD')
        assert result is not None
        assert result['bid'] == 100000.0
        assert result['ask'] == 100100.0
        assert result['spread'] == pytest.approx(100.0)
        mid = (100000 + 100100) / 2
        assert result['spread_pct'] == pytest.approx(100 / mid * 100)

    async def test_zero_bid_returns_none(self, feed):
        """Bid = 0 should return None (prevents bad calculations)."""
        feed._price_cache['BTC/USD'] = {'bid': 0, 'ask': 100}
        assert await feed.get_spread('BTC/USD') is None

    async def test_zero_ask_returns_none(self, feed):
        """Ask = 0 should return None."""
        feed._price_cache['BTC/USD'] = {'bid': 100, 'ask': 0}
        assert await feed.get_spread('BTC/USD') is None

    async def test_tight_spread(self, feed):
        """Very tight spread (0.01%) should calculate correctly."""
        feed._price_cache['BTC/USD'] = {'bid': 99999, 'ask': 100001}
        result = await feed.get_spread('BTC/USD')
        assert result is not None
        assert result['spread'] == pytest.approx(2.0)
        assert result['spread_pct'] < 0.01  # less than 0.01%


# ── Book Update Logic ────────────────────────────────────────────────

class TestBookUpdate:
    def test_insert_new_levels(self, feed):
        """New levels should be added to the book."""
        existing = {'bids': [], 'asks': []}
        update = {
            'bids': [{'price': 100, 'qty': 5}, {'price': 99, 'qty': 3}],
            'asks': [{'price': 101, 'qty': 4}],
        }
        feed._apply_book_update(existing, update)
        assert len(existing['bids']) == 2
        assert len(existing['asks']) == 1
        # Bids sorted descending
        assert existing['bids'][0]['price'] == 100
        assert existing['bids'][1]['price'] == 99

    def test_remove_level_on_zero_qty(self, feed):
        """A level with qty=0 should be removed from the book."""
        existing = {
            'bids': [{'price': 100, 'qty': 5}, {'price': 99, 'qty': 3}],
            'asks': [],
        }
        update = {'bids': [{'price': 100, 'qty': 0}]}
        feed._apply_book_update(existing, update)
        assert len(existing['bids']) == 1
        assert existing['bids'][0]['price'] == 99

    def test_update_existing_level(self, feed):
        """Updating a level's qty should overwrite the old value."""
        existing = {
            'bids': [{'price': 100, 'qty': 5}],
            'asks': [],
        }
        update = {'bids': [{'price': 100, 'qty': 20}]}
        feed._apply_book_update(existing, update)
        assert len(existing['bids']) == 1
        assert existing['bids'][0]['qty'] == 20

    def test_bids_sorted_descending(self, feed):
        """Bids should always be sorted highest-price first."""
        existing = {'bids': [], 'asks': []}
        update = {
            'bids': [
                {'price': 98, 'qty': 1},
                {'price': 100, 'qty': 1},
                {'price': 99, 'qty': 1},
            ],
        }
        feed._apply_book_update(existing, update)
        prices = [lvl['price'] for lvl in existing['bids']]
        assert prices == [100, 99, 98]

    def test_asks_sorted_ascending(self, feed):
        """Asks should always be sorted lowest-price first."""
        existing = {'bids': [], 'asks': []}
        update = {
            'asks': [
                {'price': 103, 'qty': 1},
                {'price': 101, 'qty': 1},
                {'price': 102, 'qty': 1},
            ],
        }
        feed._apply_book_update(existing, update)
        prices = [lvl['price'] for lvl in existing['asks']]
        assert prices == [101, 102, 103]

    def test_depth_truncation(self, feed):
        """Book should be truncated to _book_depth levels."""
        feed._book_depth = 3
        existing = {'bids': [], 'asks': []}
        update = {
            'bids': [{'price': 100 - i, 'qty': 1} for i in range(10)],
        }
        feed._apply_book_update(existing, update)
        assert len(existing['bids']) == 3
        # Top 3 prices (descending): 100, 99, 98
        assert existing['bids'][0]['price'] == 100
        assert existing['bids'][2]['price'] == 98

    def test_empty_update_no_change(self, feed):
        """An update with no bids/asks should leave book unchanged."""
        existing = {
            'bids': [{'price': 100, 'qty': 5}],
            'asks': [{'price': 101, 'qty': 3}],
        }
        feed._apply_book_update(existing, {})
        assert len(existing['bids']) == 1
        assert len(existing['asks']) == 1
