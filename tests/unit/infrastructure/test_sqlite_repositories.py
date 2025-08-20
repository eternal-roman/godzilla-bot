"""Unit tests for SQLite repository implementations."""

import pytest
import tempfile
import os
import aiosqlite
from datetime import datetime, timedelta
from godzillabot.infrastructure.persistence.sqlite.trade_repository import SQLiteTradeRepository
from godzillabot.infrastructure.persistence.sqlite.position_repository import SQLitePositionRepository
from godzillabot.infrastructure.persistence.sqlite.market_data_repository import SQLiteMarketDataRepository
from godzillabot.infrastructure.persistence.sqlite.database import Database
from godzillabot.core.entities import (
    Trade,
    TradeStatus,
    TradeSide,
    Position,
    MarketData,
)
from godzillabot.core.value_objects import (
    Price,
    Quantity,
    TradingPair,
    TradeId,
)
from godzillabot.core.repositories import RepositoryError


class TestSQLiteTradeRepository:
    """Test SQLite trade repository implementation."""
    
    @pytest.fixture
    async def database(self):
        """Create a temporary database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as f:
            db_path = f.name
        
        db = Database(db_path)
        await db.initialize()
        yield db
        await db.close()
        os.unlink(db_path)
    
    @pytest.fixture
    async def repository(self, database):
        """Create a trade repository."""
        return SQLiteTradeRepository(database)
    
    @pytest.fixture
    def sample_trade(self):
        """Create a sample trade."""
        return Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000)
        )
    
    async def test_save_and_get_trade(self, repository, sample_trade):
        """Test saving and retrieving a trade."""
        # Save trade
        await repository.save(sample_trade)
        
        # Retrieve trade
        retrieved = await repository.get(sample_trade.id)
        
        assert retrieved is not None
        assert retrieved.id == sample_trade.id
        assert retrieved.pair == sample_trade.pair
        assert retrieved.quantity == sample_trade.quantity
        assert retrieved.price == sample_trade.price
        assert retrieved.status == sample_trade.status
    
    async def test_get_nonexistent_trade_returns_none(self, repository):
        """Test getting a non-existent trade returns None."""
        trade_id = TradeId.generate()
        result = await repository.get(trade_id)
        
        assert result is None
    
    async def test_find_by_status(self, repository):
        """Test finding trades by status."""
        # Create trades with different statuses
        pending_trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000)
        )
        
        executed_trade = Trade.create_market_sell(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(51000)
        )
        executed_trade.execute(Price(51000))
        
        cancelled_trade = Trade.create_limit_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.2),
            Price(49000)
        )
        cancelled_trade.cancel("Test cancellation")
        
        # Save trades
        await repository.save(pending_trade)
        await repository.save(executed_trade)
        await repository.save(cancelled_trade)
        
        # Find by status
        pending_trades = await repository.find_by_status(TradeStatus.PENDING)
        executed_trades = await repository.find_by_status(TradeStatus.EXECUTED)
        cancelled_trades = await repository.find_by_status(TradeStatus.CANCELLED)
        
        assert len(pending_trades) == 1
        assert pending_trades[0].id == pending_trade.id
        
        assert len(executed_trades) == 1
        assert executed_trades[0].id == executed_trade.id
        
        assert len(cancelled_trades) == 1
        assert cancelled_trades[0].id == cancelled_trade.id
    
    async def test_find_by_pair(self, repository):
        """Test finding trades by trading pair."""
        # Create trades for different pairs
        btc_trade1 = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000)
        )
        
        btc_trade2 = Trade.create_market_sell(
            TradingPair("BTC", "USD"),
            Quantity(0.05),
            Price(51000)
        )
        
        eth_trade = Trade.create_market_buy(
            TradingPair("ETH", "USD"),
            Quantity(1.0),
            Price(3500)
        )
        
        # Save trades
        await repository.save(btc_trade1)
        await repository.save(btc_trade2)
        await repository.save(eth_trade)
        
        # Find by pair
        btc_trades = await repository.find_by_pair(TradingPair("BTC", "USD"))
        eth_trades = await repository.find_by_pair(TradingPair("ETH", "USD"))
        ada_trades = await repository.find_by_pair(TradingPair("ADA", "USD"))
        
        assert len(btc_trades) == 2
        assert {t.id for t in btc_trades} == {btc_trade1.id, btc_trade2.id}
        
        assert len(eth_trades) == 1
        assert eth_trades[0].id == eth_trade.id
        
        assert len(ada_trades) == 0
    
    async def test_find_recent(self, repository):
        """Test finding recent trades."""
        # Create multiple trades with slight time differences
        trades = []
        for i in range(5):
            trade = Trade.create_market_buy(
                TradingPair("BTC", "USD"),
                Quantity(0.1),
                Price(50000 + i * 100)
            )
            # Manually set created_at for testing order
            trade.created_at = datetime.now() - timedelta(minutes=i)
            trades.append(trade)
            await repository.save(trade)
        
        # Find recent trades
        recent = await repository.find_recent(limit=3)
        
        assert len(recent) == 3
        # Should be ordered by most recent first
        assert recent[0].created_at > recent[1].created_at
        assert recent[1].created_at > recent[2].created_at
    
    async def test_update_trade(self, repository, sample_trade):
        """Test updating a trade."""
        # Save trade
        await repository.save(sample_trade)
        
        # Execute trade
        sample_trade.execute(Price(49950))
        
        # Update in repository
        await repository.update(sample_trade)
        
        # Retrieve and verify
        retrieved = await repository.get(sample_trade.id)
        assert retrieved.status == TradeStatus.EXECUTED
        assert retrieved.executed_price == Price(49950)
        assert retrieved.executed_at is not None
    
    async def test_update_nonexistent_trade_raises_error(self, repository, sample_trade):
        """Test updating a non-existent trade raises error."""
        with pytest.raises(RepositoryError, match="not found"):
            await repository.update(sample_trade)
    
    async def test_delete_trade(self, repository, sample_trade):
        """Test deleting a trade."""
        # Save trade
        await repository.save(sample_trade)
        
        # Delete trade
        await repository.delete(sample_trade.id)
        
        # Verify it's gone
        retrieved = await repository.get(sample_trade.id)
        assert retrieved is None
    
    async def test_delete_nonexistent_trade_raises_error(self, repository):
        """Test deleting a non-existent trade raises error."""
        trade_id = TradeId.generate()
        
        with pytest.raises(RepositoryError, match="not found"):
            await repository.delete(trade_id)


class TestSQLitePositionRepository:
    """Test SQLite position repository implementation."""
    
    @pytest.fixture
    async def database(self):
        """Create a temporary database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as f:
            db_path = f.name
        
        db = Database(db_path)
        await db.initialize()
        yield db
        await db.close()
        os.unlink(db_path)
    
    @pytest.fixture
    async def repository(self, database):
        """Create a position repository."""
        return SQLitePositionRepository(database)
    
    @pytest.fixture
    def sample_position(self):
        """Create a sample position."""
        return Position("BTC", Quantity(0.5), Price(45000))
    
    async def test_save_and_get_position(self, repository, sample_position):
        """Test saving and retrieving a position."""
        # Save position
        await repository.save(sample_position)
        
        # Generate position ID (would normally be done by repository)
        position_id = f"{sample_position.asset}_{id(sample_position)}"
        
        # Retrieve position by asset
        retrieved = await repository.find_by_asset(sample_position.asset)
        
        assert retrieved is not None
        assert retrieved.asset == sample_position.asset
        assert retrieved.quantity == sample_position.quantity
        assert retrieved.entry_price == sample_position.entry_price
    
    async def test_find_open_positions(self, repository):
        """Test finding open positions."""
        # Create positions
        btc_position = Position("BTC", Quantity(0.5), Price(45000))
        eth_position = Position("ETH", Quantity(10), Price(3000))
        
        # Save positions
        await repository.save(btc_position)
        await repository.save(eth_position)
        
        # Find open positions
        open_positions = await repository.find_open_positions()
        
        assert len(open_positions) == 2
        assets = {p.asset for p in open_positions}
        assert assets == {"BTC", "ETH"}
    
    async def test_find_closed_positions(self, repository):
        """Test finding closed positions."""
        # Create and close positions
        btc_position = Position("BTC", Quantity(0.5), Price(45000))
        btc_position.close(Price(50000))
        
        eth_position = Position("ETH", Quantity(10), Price(3000))
        eth_position.close(Price(3500))
        
        # Create an open position
        ada_position = Position("ADA", Quantity(1000), Price(0.8))
        
        # Save all positions
        await repository.save(btc_position)
        await repository.save(eth_position)
        await repository.save(ada_position)
        
        # Find closed positions
        closed_positions = await repository.find_closed_positions()
        
        assert len(closed_positions) == 2
        assets = {p.asset for p in closed_positions}
        assert assets == {"BTC", "ETH"}
        
        # All closed positions should have exit price and realized P&L
        for position in closed_positions:
            assert position.is_closed
            assert position.exit_price is not None
            assert position.realized_pnl is not None


class TestSQLiteMarketDataRepository:
    """Test SQLite market data repository implementation."""
    
    @pytest.fixture
    async def database(self):
        """Create a temporary database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix='.db') as f:
            db_path = f.name
        
        db = Database(db_path)
        await db.initialize()
        yield db
        await db.close()
        os.unlink(db_path)
    
    @pytest.fixture
    async def repository(self, database):
        """Create a market data repository."""
        return SQLiteMarketDataRepository(database)
    
    @pytest.fixture
    def sample_market_data(self):
        """Create sample market data."""
        return MarketData(
            pair=TradingPair("BTC", "USD"),
            bid=Price(49900),
            ask=Price(50100),
            last=Price(50000),
            volume=Quantity(1000),
            timestamp=datetime.now()
        )
    
    async def test_save_and_get_latest(self, repository, sample_market_data):
        """Test saving and retrieving latest market data."""
        # Save market data
        await repository.save(sample_market_data)
        
        # Get latest
        latest = await repository.get_latest(sample_market_data.pair)
        
        assert latest is not None
        assert latest.pair == sample_market_data.pair
        assert latest.bid == sample_market_data.bid
        assert latest.ask == sample_market_data.ask
        assert latest.last == sample_market_data.last
    
    async def test_get_history(self, repository):
        """Test getting historical market data."""
        pair = TradingPair("BTC", "USD")
        
        # Create market data at different times
        now = datetime.now()
        for i in range(5):
            market_data = MarketData(
                pair=pair,
                bid=Price(49900 + i * 100),
                ask=Price(50100 + i * 100),
                last=Price(50000 + i * 100),
                volume=Quantity(1000 + i * 10),
                timestamp=now - timedelta(hours=i)
            )
            await repository.save(market_data)
        
        # Get history for last 3 hours
        start = now - timedelta(hours=3)
        end = now
        history = await repository.get_history(pair, start, end)
        
        assert len(history) == 4  # 0, 1, 2, 3 hours ago
        # Should be ordered by timestamp ascending
        for i in range(len(history) - 1):
            assert history[i].timestamp < history[i + 1].timestamp
    
    async def test_delete_old_data(self, repository):
        """Test deleting old market data."""
        pair = TradingPair("BTC", "USD")
        now = datetime.now()
        
        # Create old and new data
        for i in range(10):
            market_data = MarketData(
                pair=pair,
                bid=Price(50000),
                ask=Price(50100),
                last=Price(50050),
                volume=Quantity(100),
                timestamp=now - timedelta(days=i)
            )
            await repository.save(market_data)
        
        # Delete data older than 5 days
        cutoff = now - timedelta(days=5)
        deleted = await repository.delete_old_data(cutoff)
        
        assert deleted == 4  # Days 6-9 should be deleted (older than 5 days)
        
        # Verify remaining data
        history = await repository.get_history(
            pair,
            now - timedelta(days=10),
            now
        )
        assert len(history) == 6  # Days 0-5 should remain