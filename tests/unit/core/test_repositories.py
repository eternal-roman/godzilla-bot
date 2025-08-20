"""Unit tests for repository interfaces."""

import pytest
from abc import ABC
from typing import Optional, List
from datetime import datetime
from godzillabot.core.repositories import (
    TradeRepository,
    PositionRepository,
    MarketDataRepository,
    RepositoryError,
)
from godzillabot.core.entities import (
    Trade,
    TradeSide,
    TradeStatus,
    Position,
    MarketData,
)
from godzillabot.core.value_objects import (
    Price,
    Quantity,
    TradingPair,
    TradeId,
)


class TestRepositoryInterfaces:
    """Test that repository interfaces are properly defined."""
    
    def test_trade_repository_is_abstract(self):
        """Test that TradeRepository is abstract and cannot be instantiated."""
        with pytest.raises(TypeError):
            TradeRepository()
    
    def test_trade_repository_has_required_methods(self):
        """Test that TradeRepository defines all required methods."""
        # Check that abstract methods are defined
        assert hasattr(TradeRepository, 'save')
        assert hasattr(TradeRepository, 'get')
        assert hasattr(TradeRepository, 'find_by_status')
        assert hasattr(TradeRepository, 'find_by_pair')
        assert hasattr(TradeRepository, 'find_recent')
        assert hasattr(TradeRepository, 'update')
        assert hasattr(TradeRepository, 'delete')
    
    def test_position_repository_is_abstract(self):
        """Test that PositionRepository is abstract and cannot be instantiated."""
        with pytest.raises(TypeError):
            PositionRepository()
    
    def test_position_repository_has_required_methods(self):
        """Test that PositionRepository defines all required methods."""
        assert hasattr(PositionRepository, 'save')
        assert hasattr(PositionRepository, 'get')
        assert hasattr(PositionRepository, 'find_by_asset')
        assert hasattr(PositionRepository, 'find_open_positions')
        assert hasattr(PositionRepository, 'find_closed_positions')
        assert hasattr(PositionRepository, 'update')
        assert hasattr(PositionRepository, 'delete')
    
    def test_market_data_repository_is_abstract(self):
        """Test that MarketDataRepository is abstract and cannot be instantiated."""
        with pytest.raises(TypeError):
            MarketDataRepository()
    
    def test_market_data_repository_has_required_methods(self):
        """Test that MarketDataRepository defines all required methods."""
        assert hasattr(MarketDataRepository, 'save')
        assert hasattr(MarketDataRepository, 'get_latest')
        assert hasattr(MarketDataRepository, 'get_history')
        assert hasattr(MarketDataRepository, 'delete_old_data')


class MockTradeRepository(TradeRepository):
    """Mock implementation of TradeRepository for testing."""
    
    def __init__(self):
        self.trades = {}
    
    async def save(self, trade: Trade) -> None:
        self.trades[str(trade.id)] = trade
    
    async def get(self, trade_id: TradeId) -> Optional[Trade]:
        return self.trades.get(str(trade_id))
    
    async def find_by_status(self, status: TradeStatus) -> List[Trade]:
        return [t for t in self.trades.values() if t.status == status]
    
    async def find_by_pair(self, pair: TradingPair) -> List[Trade]:
        return [t for t in self.trades.values() if t.pair == pair]
    
    async def find_recent(self, limit: int = 10) -> List[Trade]:
        sorted_trades = sorted(
            self.trades.values(),
            key=lambda t: t.created_at,
            reverse=True
        )
        return sorted_trades[:limit]
    
    async def update(self, trade: Trade) -> None:
        if str(trade.id) not in self.trades:
            raise RepositoryError(f"Trade {trade.id} not found")
        self.trades[str(trade.id)] = trade
    
    async def delete(self, trade_id: TradeId) -> None:
        if str(trade_id) not in self.trades:
            raise RepositoryError(f"Trade {trade_id} not found")
        del self.trades[str(trade_id)]


class TestMockTradeRepository:
    """Test the mock trade repository implementation."""
    
    @pytest.fixture
    def repository(self):
        """Create a mock repository."""
        return MockTradeRepository()
    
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
        
        assert retrieved == sample_trade
    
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
        
        # Save trades
        await repository.save(pending_trade)
        await repository.save(executed_trade)
        
        # Find by status
        pending_trades = await repository.find_by_status(TradeStatus.PENDING)
        executed_trades = await repository.find_by_status(TradeStatus.EXECUTED)
        
        assert len(pending_trades) == 1
        assert pending_trades[0].id == pending_trade.id
        
        assert len(executed_trades) == 1
        assert executed_trades[0].id == executed_trade.id
    
    async def test_find_by_pair(self, repository):
        """Test finding trades by trading pair."""
        # Create trades for different pairs
        btc_trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000)
        )
        
        eth_trade = Trade.create_market_buy(
            TradingPair("ETH", "USD"),
            Quantity(1.0),
            Price(3500)
        )
        
        # Save trades
        await repository.save(btc_trade)
        await repository.save(eth_trade)
        
        # Find by pair
        btc_trades = await repository.find_by_pair(TradingPair("BTC", "USD"))
        eth_trades = await repository.find_by_pair(TradingPair("ETH", "USD"))
        
        assert len(btc_trades) == 1
        assert btc_trades[0].id == btc_trade.id
        
        assert len(eth_trades) == 1
        assert eth_trades[0].id == eth_trade.id
    
    async def test_find_recent(self, repository):
        """Test finding recent trades."""
        # Create multiple trades
        trades = []
        for i in range(5):
            trade = Trade.create_market_buy(
                TradingPair("BTC", "USD"),
                Quantity(0.1),
                Price(50000 + i * 100)
            )
            trades.append(trade)
            await repository.save(trade)
        
        # Find recent trades
        recent = await repository.find_recent(limit=3)
        
        assert len(recent) == 3
        # Should be ordered by most recent first
        assert recent[0].created_at >= recent[1].created_at
        assert recent[1].created_at >= recent[2].created_at
    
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