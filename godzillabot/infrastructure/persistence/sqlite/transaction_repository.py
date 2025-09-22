"""SQLite implementation of transaction repository."""

import json
from typing import Optional, List
from datetime import datetime
from decimal import Decimal

from godzillabot.core.repositories import TransactionRepository, RepositoryError
from godzillabot.core.balance import Transaction, TransactionId, TransactionType
from godzillabot.core.value_objects import Money
from .database import Database


class SQLiteTransactionRepository(TransactionRepository):
    """SQLite implementation of transaction repository."""
    
    def __init__(self, database: Database):
        """Initialize repository.
        
        Args:
            database: Database connection manager
        """
        self._db = database
    
    async def save(self, transaction: Transaction) -> None:
        """Save a transaction to the repository."""
        query = """
            INSERT OR REPLACE INTO transactions (
                id, currency, amount, transaction_type, timestamp, 
                description, reference_id, metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        parameters = (
            str(transaction.id),
            transaction.currency,
            float(transaction.amount.amount),
            transaction.transaction_type.value,
            transaction.timestamp.isoformat(),
            transaction.description,
            transaction.reference_id,
            json.dumps(transaction.metadata) if transaction.metadata else None
        )
        
        await self._db.execute(query, parameters)
        await self._db.commit()
    
    async def get(self, transaction_id: TransactionId) -> Optional[Transaction]:
        """Get a transaction by ID."""
        query = """
            SELECT * FROM transactions WHERE id = ?
        """
        
        row = await self._db.fetchone(query, (str(transaction_id),))
        
        if row is None:
            return None
        
        return self._row_to_transaction(row)
    
    async def find_by_currency(self, currency: str, limit: Optional[int] = None) -> List[Transaction]:
        """Find transactions by currency."""
        query = """
            SELECT * FROM transactions 
            WHERE currency = ?
            ORDER BY timestamp DESC
        """
        
        if limit:
            query += f" LIMIT {limit}"
        
        rows = await self._db.fetchall(query, (currency,))
        return [self._row_to_transaction(row) for row in rows]
    
    async def find_by_type(self, transaction_type: TransactionType, limit: Optional[int] = None) -> List[Transaction]:
        """Find transactions by type."""
        query = """
            SELECT * FROM transactions 
            WHERE transaction_type = ?
            ORDER BY timestamp DESC
        """
        
        if limit:
            query += f" LIMIT {limit}"
        
        rows = await self._db.fetchall(query, (transaction_type.value,))
        return [self._row_to_transaction(row) for row in rows]
    
    async def find_by_reference(self, reference_id: str) -> List[Transaction]:
        """Find transactions by reference ID."""
        query = """
            SELECT * FROM transactions 
            WHERE reference_id = ?
            ORDER BY timestamp DESC
        """
        
        rows = await self._db.fetchall(query, (reference_id,))
        return [self._row_to_transaction(row) for row in rows]
    
    async def get_recent(self, limit: int = 10) -> List[Transaction]:
        """Get recent transactions."""
        query = """
            SELECT * FROM transactions 
            ORDER BY timestamp DESC
            LIMIT ?
        """
        
        rows = await self._db.fetchall(query, (limit,))
        return [self._row_to_transaction(row) for row in rows]
    
    def _row_to_transaction(self, row) -> Transaction:
        """Convert database row to Transaction entity."""
        metadata = json.loads(row['metadata']) if row['metadata'] else {}
        
        return Transaction(
            id=TransactionId(row['id']),
            currency=row['currency'],
            amount=Money(Decimal(str(row['amount'])), row['currency']),
            transaction_type=TransactionType(row['transaction_type']),
            timestamp=datetime.fromisoformat(row['timestamp']),
            description=row['description'],
            reference_id=row['reference_id'],
            metadata=metadata
        )
