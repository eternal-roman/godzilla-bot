"""SQLite implementation of balance repository."""

import json
from typing import Optional, List
from datetime import datetime
from decimal import Decimal

from godzillabot.core.repositories import BalanceRepository, RepositoryError
from godzillabot.core.balance import Balance
from godzillabot.core.value_objects import Money
from .database import Database


class SQLiteBalanceRepository(BalanceRepository):
    """SQLite implementation of balance repository."""
    
    def __init__(self, database: Database):
        """Initialize repository.
        
        Args:
            database: Database connection manager
        """
        self._db = database
    
    async def save(self, balance: Balance) -> None:
        """Save a balance to the repository."""
        query = """
            INSERT OR REPLACE INTO balances (
                currency, available, reserved, total, last_updated, last_sync
            ) VALUES (?, ?, ?, ?, ?, ?)
        """
        
        parameters = (
            balance.currency,
            float(balance.available.amount),
            float(balance.reserved.amount),
            float(balance.total.amount),
            balance.last_updated.isoformat(),
            balance.last_sync.isoformat() if balance.last_sync else None
        )
        
        await self._db.execute(query, parameters)
        await self._db.commit()
    
    async def get(self, currency: str) -> Optional[Balance]:
        """Get a balance by currency."""
        query = """
            SELECT * FROM balances WHERE currency = ?
        """
        
        row = await self._db.fetchone(query, (currency,))
        
        if row is None:
            return None
        
        return self._row_to_balance(row)
    
    async def get_all(self) -> List[Balance]:
        """Get all balances."""
        query = """
            SELECT * FROM balances 
            ORDER BY currency
        """
        
        rows = await self._db.fetchall(query)
        return [self._row_to_balance(row) for row in rows]
    
    async def delete(self, currency: str) -> None:
        """Delete a balance."""
        # Check if balance exists
        existing = await self.get(currency)
        if existing is None:
            raise RepositoryError(f"Balance for currency {currency} not found")
        
        query = """
            DELETE FROM balances WHERE currency = ?
        """
        
        await self._db.execute(query, (currency,))
        await self._db.commit()
    
    def _row_to_balance(self, row) -> Balance:
        """Convert database row to Balance entity."""
        return Balance(
            currency=row['currency'],
            available=Money(Decimal(str(row['available'])), row['currency']),
            reserved=Money(Decimal(str(row['reserved'])), row['currency']),
            total=Money(Decimal(str(row['total'])), row['currency']),
            last_updated=datetime.fromisoformat(row['last_updated']),
            last_sync=datetime.fromisoformat(row['last_sync']) if row['last_sync'] else None
        )
