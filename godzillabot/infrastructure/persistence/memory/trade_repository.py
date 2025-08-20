"""In-memory implementation of trade repository."""

from typing import Optional, List, Dict
from datetime import datetime

from godzillabot.core.repositories import TradeRepository, RepositoryError
from godzillabot.core.entities import Trade, TradeStatus
from godzillabot.core.value_objects import TradeId, TradingPair


class InMemoryTradeRepository(TradeRepository):
    """In-memory implementation of trade repository for testing."""
    
    def __init__(self):
        """Initialize repository."""
        self._trades: Dict[str, Trade] = {}
    
    async def save(self, trade: Trade) -> None:
        """Save a trade to the repository."""
        self._trades[str(trade.id)] = trade
    
    async def get(self, trade_id: TradeId) -> Optional[Trade]:
        """Get a trade by ID."""
        return self._trades.get(str(trade_id))
    
    async def find_by_status(self, status: TradeStatus) -> List[Trade]:
        """Find trades by status."""
        trades = [
            trade for trade in self._trades.values()
            if trade.status == status
        ]
        # Sort by created_at descending
        return sorted(trades, key=lambda t: t.created_at, reverse=True)
    
    async def find_by_pair(self, pair: TradingPair) -> List[Trade]:
        """Find trades by trading pair."""
        trades = [
            trade for trade in self._trades.values()
            if trade.pair == pair
        ]
        # Sort by created_at descending
        return sorted(trades, key=lambda t: t.created_at, reverse=True)
    
    async def find_recent(self, limit: int = 10) -> List[Trade]:
        """Find recent trades."""
        # Sort all trades by created_at descending
        sorted_trades = sorted(
            self._trades.values(),
            key=lambda t: t.created_at,
            reverse=True
        )
        return sorted_trades[:limit]
    
    async def update(self, trade: Trade) -> None:
        """Update an existing trade."""
        if str(trade.id) not in self._trades:
            raise RepositoryError(f"Trade {trade.id} not found")
        self._trades[str(trade.id)] = trade
    
    async def delete(self, trade_id: TradeId) -> None:
        """Delete a trade."""
        if str(trade_id) not in self._trades:
            raise RepositoryError(f"Trade {trade_id} not found")
        del self._trades[str(trade_id)]
    
    def clear(self) -> None:
        """Clear all trades (useful for testing)."""
        self._trades.clear()