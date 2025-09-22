"""SQLite implementation of trade repository."""

import json
from typing import Optional, List
from datetime import datetime

from godzillabot.core.repositories import TradeRepository, RepositoryError
from godzillabot.core.entities import Trade, TradeStatus, TradeSide, OrderType
from godzillabot.core.value_objects import TradeId, TradingPair, Price, Quantity
from .database import Database


class SQLiteTradeRepository(TradeRepository):
    """SQLite implementation of trade repository."""
    
    def __init__(self, database: Database):
        """Initialize repository.
        
        Args:
            database: Database connection manager
        """
        self._db = database
    
    async def save(self, trade: Trade) -> None:
        """Save a trade to the repository."""
        query = """
            INSERT OR REPLACE INTO trades (
                id, pair_base, pair_quote, side, order_type,
                quantity, price, status, created_at,
                executed_at, executed_price, stop_loss, take_profit, cancel_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        parameters = (
            str(trade.id),
            trade.pair.base,
            trade.pair.quote,
            trade.side.value,
            trade.order_type.value,
            float(trade.quantity.value),
            float(trade.price.value),
            trade.status.value,
            trade.created_at.isoformat(),
            trade.executed_at.isoformat() if trade.executed_at else None,
            float(trade.executed_price.value) if trade.executed_price else None,
            float(trade.stop_loss.value) if trade.stop_loss else None,
            float(trade.take_profit.value) if trade.take_profit else None,
            trade.cancel_reason
        )
        
        await self._db.execute(query, parameters)
        await self._db.commit()
    
    async def get(self, trade_id: TradeId) -> Optional[Trade]:
        """Get a trade by ID."""
        query = """
            SELECT * FROM trades WHERE id = ?
        """
        
        row = await self._db.fetchone(query, (str(trade_id),))
        
        if row is None:
            return None
        
        return self._row_to_trade(row)
    
    async def find_by_status(self, status: TradeStatus) -> List[Trade]:
        """Find trades by status."""
        query = """
            SELECT * FROM trades 
            WHERE status = ?
            ORDER BY created_at DESC
        """
        
        rows = await self._db.fetchall(query, (status.value,))
        return [self._row_to_trade(row) for row in rows]
    
    async def find_by_pair(self, pair: TradingPair) -> List[Trade]:
        """Find trades by trading pair."""
        query = """
            SELECT * FROM trades 
            WHERE pair_base = ? AND pair_quote = ?
            ORDER BY created_at DESC
        """
        
        rows = await self._db.fetchall(query, (pair.base, pair.quote))
        return [self._row_to_trade(row) for row in rows]
    
    async def find_recent(self, limit: int = 10) -> List[Trade]:
        """Find recent trades."""
        query = """
            SELECT * FROM trades 
            ORDER BY created_at DESC
            LIMIT ?
        """
        
        rows = await self._db.fetchall(query, (limit,))
        return [self._row_to_trade(row) for row in rows]
    
    async def get_all(self) -> List[Trade]:
        """Get all trades."""
        query = """
            SELECT * FROM trades 
            ORDER BY created_at DESC
        """
        
        rows = await self._db.fetchall(query)
        return [self._row_to_trade(row) for row in rows]
    
    async def update(self, trade: Trade) -> None:
        """Update an existing trade."""
        # Check if trade exists
        existing = await self.get(trade.id)
        if existing is None:
            raise RepositoryError(f"Trade {trade.id} not found")
        
        # Update the trade
        await self.save(trade)
    
    async def delete(self, trade_id: TradeId) -> None:
        """Delete a trade."""
        # Check if trade exists
        existing = await self.get(trade_id)
        if existing is None:
            raise RepositoryError(f"Trade {trade_id} not found")
        
        query = "DELETE FROM trades WHERE id = ?"
        await self._db.execute(query, (str(trade_id),))
        await self._db.commit()
    
    def _row_to_trade(self, row) -> Trade:
        """Convert a database row to a Trade object."""
        # Create the trade object
        trade = Trade(
            id=TradeId(row['id']),
            pair=TradingPair(row['pair_base'], row['pair_quote']),
            side=TradeSide(row['side']),
            quantity=Quantity(row['quantity']),
            price=Price(row['price']),
            order_type=OrderType(row['order_type']),
            status=TradeStatus(row['status']),
            created_at=datetime.fromisoformat(row['created_at']),
            executed_at=datetime.fromisoformat(row['executed_at']) if row['executed_at'] else None,
            executed_price=Price(row['executed_price']) if row['executed_price'] else None,
            stop_loss=Price(row['stop_loss']) if row['stop_loss'] else None,
            take_profit=Price(row['take_profit']) if row['take_profit'] else None,
            cancel_reason=row['cancel_reason']
        )
        
        return trade