"""SQLite implementation of position repository."""

from typing import Optional, List
from datetime import datetime

from godzillabot.core.repositories import PositionRepository, RepositoryError
from godzillabot.core.entities import Position
from godzillabot.core.value_objects import Price, Quantity, Money
from .database import Database


class SQLitePositionRepository(PositionRepository):
    """SQLite implementation of position repository."""
    
    def __init__(self, database: Database):
        """Initialize repository.
        
        Args:
            database: Database connection manager
        """
        self._db = database
    
    async def save(self, position: Position) -> None:
        """Save a position to the repository."""
        # For positions, we use upsert based on asset
        query = """
            INSERT OR REPLACE INTO positions (
                asset, quantity, entry_price, is_closed,
                exit_price, realized_pnl, stop_loss, take_profit, closed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        parameters = (
            position.asset,
            float(position.quantity.value),
            float(position.entry_price.value),
            position.is_closed,
            float(position.exit_price.value) if position.exit_price else None,
            float(position.realized_pnl.amount) if position.realized_pnl else None,
            float(position.stop_loss.value) if position.stop_loss else None,
            float(position.take_profit.value) if position.take_profit else None,
            datetime.now().isoformat() if position.is_closed else None
        )
        
        await self._db.execute(query, parameters)
        await self._db.commit()
    
    async def get(self, position_id: str) -> Optional[Position]:
        """Get a position by ID.
        
        Note: In this implementation, we use the database ID as position_id.
        """
        query = """
            SELECT * FROM positions WHERE id = ?
        """
        
        row = await self._db.fetchone(query, (int(position_id),))
        
        if row is None:
            return None
        
        return self._row_to_position(row)
    
    async def find_by_asset(self, asset: str) -> Optional[Position]:
        """Find a position by asset."""
        query = """
            SELECT * FROM positions 
            WHERE asset = ? AND is_closed = 0
            ORDER BY created_at DESC
            LIMIT 1
        """
        
        row = await self._db.fetchone(query, (asset,))
        
        if row is None:
            return None
        
        return self._row_to_position(row)
    
    async def find_open_positions(self) -> List[Position]:
        """Find all open positions."""
        query = """
            SELECT * FROM positions 
            WHERE is_closed = 0
            ORDER BY asset
        """
        
        rows = await self._db.fetchall(query)
        return [self._row_to_position(row) for row in rows]
    
    async def find_closed_positions(self, limit: int = 10) -> List[Position]:
        """Find closed positions."""
        query = """
            SELECT * FROM positions 
            WHERE is_closed = 1
            ORDER BY closed_at DESC
            LIMIT ?
        """
        
        rows = await self._db.fetchall(query, (limit,))
        return [self._row_to_position(row) for row in rows]
    
    async def update(self, position: Position) -> None:
        """Update an existing position."""
        # Check if position exists
        existing = await self.find_by_asset(position.asset)
        if existing is None:
            raise RepositoryError(f"Position for {position.asset} not found")
        
        # Update the position
        await self.save(position)
    
    async def delete(self, position_id: str) -> None:
        """Delete a position."""
        query = "DELETE FROM positions WHERE id = ?"
        
        result = await self._db.execute(query, (int(position_id),))
        if result.rowcount == 0:
            raise RepositoryError(f"Position {position_id} not found")
        
        await self._db.commit()
    
    def _row_to_position(self, row) -> Position:
        """Convert a database row to a Position object."""
        position = Position(
            asset=row['asset'],
            quantity=Quantity(row['quantity']),
            entry_price=Price(row['entry_price'])
        )
        
        # Set stop loss and take profit if available
        if 'stop_loss' in row.keys() and row['stop_loss'] is not None:
            position.stop_loss = Price(row['stop_loss'])
        if 'take_profit' in row.keys() and row['take_profit'] is not None:
            position.take_profit = Price(row['take_profit'])
        
        # Set closed state if applicable
        if row['is_closed']:
            position.is_closed = True
            position.exit_price = Price(row['exit_price']) if row['exit_price'] else None
            position.realized_pnl = Money(row['realized_pnl'], "USD") if row['realized_pnl'] else None
        
        return position