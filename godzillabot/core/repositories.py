"""Repository interfaces for the core domain."""

from abc import ABC, abstractmethod
from typing import Optional, List
from datetime import datetime

from .entities import Trade, Position, MarketData, TradeStatus
from .value_objects import TradeId, TradingPair
from .balance import Balance, Transaction, TradingLedger, TransactionId, TransactionType


class RepositoryError(Exception):
    """Base exception for repository errors."""
    pass


class TradeRepository(ABC):
    """Abstract repository interface for trades."""
    
    @abstractmethod
    async def save(self, trade: Trade) -> None:
        """Save a trade to the repository.
        
        Args:
            trade: The trade to save
        """
        pass
    
    @abstractmethod
    async def get(self, trade_id: TradeId) -> Optional[Trade]:
        """Get a trade by ID.
        
        Args:
            trade_id: The trade ID
            
        Returns:
            The trade if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def find_by_status(self, status: TradeStatus) -> List[Trade]:
        """Find trades by status.
        
        Args:
            status: The trade status to filter by
            
        Returns:
            List of trades with the given status
        """
        pass
    
    @abstractmethod
    async def find_by_pair(self, pair: TradingPair) -> List[Trade]:
        """Find trades by trading pair.
        
        Args:
            pair: The trading pair to filter by
            
        Returns:
            List of trades for the given pair
        """
        pass
    
    @abstractmethod
    async def find_recent(self, limit: int = 10) -> List[Trade]:
        """Find recent trades.
        
        Args:
            limit: Maximum number of trades to return
            
        Returns:
            List of recent trades, ordered by creation time descending
        """
        pass
    
    @abstractmethod
    async def get_all(self) -> List[Trade]:
        """Get all trades.
        
        Returns:
            List of all trades, ordered by creation time descending
        """
        pass
    
    @abstractmethod
    async def update(self, trade: Trade) -> None:
        """Update an existing trade.
        
        Args:
            trade: The trade to update
            
        Raises:
            RepositoryError: If the trade doesn't exist
        """
        pass
    
    @abstractmethod
    async def delete(self, trade_id: TradeId) -> None:
        """Delete a trade.
        
        Args:
            trade_id: The ID of the trade to delete
            
        Raises:
            RepositoryError: If the trade doesn't exist
        """
        pass


class PositionRepository(ABC):
    """Abstract repository interface for positions."""
    
    @abstractmethod
    async def save(self, position: Position) -> None:
        """Save a position to the repository.
        
        Args:
            position: The position to save
        """
        pass
    
    @abstractmethod
    async def get(self, position_id: str) -> Optional[Position]:
        """Get a position by ID.
        
        Args:
            position_id: The position ID
            
        Returns:
            The position if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def find_by_asset(self, asset: str) -> Optional[Position]:
        """Find a position by asset.
        
        Args:
            asset: The asset symbol
            
        Returns:
            The position if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def find_open_positions(self) -> List[Position]:
        """Find all open positions.
        
        Returns:
            List of open positions
        """
        pass
    
    @abstractmethod
    async def find_closed_positions(self, limit: int = 10) -> List[Position]:
        """Find closed positions.
        
        Args:
            limit: Maximum number of positions to return
            
        Returns:
            List of closed positions
        """
        pass
    
    @abstractmethod
    async def update(self, position: Position) -> None:
        """Update an existing position.
        
        Args:
            position: The position to update
            
        Raises:
            RepositoryError: If the position doesn't exist
        """
        pass
    
    @abstractmethod
    async def delete(self, position_id: str) -> None:
        """Delete a position.
        
        Args:
            position_id: The ID of the position to delete
            
        Raises:
            RepositoryError: If the position doesn't exist
        """
        pass


class MarketDataRepository(ABC):
    """Abstract repository interface for market data."""
    
    @abstractmethod
    async def save(self, market_data: MarketData) -> None:
        """Save market data to the repository.
        
        Args:
            market_data: The market data to save
        """
        pass
    
    @abstractmethod
    async def get_latest(self, pair: TradingPair) -> Optional[MarketData]:
        """Get the latest market data for a trading pair.
        
        Args:
            pair: The trading pair
            
        Returns:
            The latest market data if available, None otherwise
        """
        pass
    
    @abstractmethod
    async def get_history(
        self,
        pair: TradingPair,
        start: datetime,
        end: datetime,
        limit: Optional[int] = None
    ) -> List[MarketData]:
        """Get historical market data for a trading pair.
        
        Args:
            pair: The trading pair
            start: Start time (inclusive)
            end: End time (inclusive)
            limit: Maximum number of records to return
            
        Returns:
            List of market data ordered by timestamp ascending
        """
        pass
    
    @abstractmethod
    async def delete_old_data(self, before: datetime) -> int:
        """Delete market data older than a given timestamp.
        
        Args:
            before: Delete data before this timestamp
            
        Returns:
            Number of records deleted
        """
        pass
    
    @abstractmethod
    async def get_recent_ohlcv(
        self,
        pair: TradingPair,
        timeframe: str = "1h",
        limit: int = 200
    ) -> List[dict]:
        """Get recent OHLCV candlestick data for technical analysis.
        
        Args:
            pair: The trading pair
            timeframe: Timeframe/interval (e.g., '1m', '5m', '1h', '4h', '1d')
            limit: Maximum number of candles to return
            
        Returns:
            List of OHLCV dictionaries with keys: timestamp, open, high, low, close, volume
            Ordered by timestamp ascending (oldest first)
        """
        pass
    
    @abstractmethod
    async def save_ohlcv(
        self,
        pair: TradingPair,
        timeframe: str,
        ohlcv_data: List[dict]
    ) -> None:
        """Save OHLCV candlestick data to the repository.
        
        Args:
            pair: The trading pair
            timeframe: Timeframe/interval (e.g., '1m', '5m', '1h', '4h', '1d')
            ohlcv_data: List of OHLCV dictionaries with keys: timestamp, open, high, low, close, volume
        """
        pass


class BalanceRepository(ABC):
    """Abstract repository interface for balances."""
    
    @abstractmethod
    async def save(self, balance: Balance) -> None:
        """Save a balance to the repository.
        
        Args:
            balance: The balance to save
        """
        pass
    
    @abstractmethod
    async def get(self, currency: str) -> Optional[Balance]:
        """Get a balance by currency.
        
        Args:
            currency: The currency code
            
        Returns:
            The balance if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def get_all(self) -> List[Balance]:
        """Get all balances.
        
        Returns:
            List of all balances
        """
        pass
    
    @abstractmethod
    async def delete(self, currency: str) -> None:
        """Delete a balance.
        
        Args:
            currency: The currency code to delete
            
        Raises:
            RepositoryError: If the balance doesn't exist
        """
        pass


class TransactionRepository(ABC):
    """Abstract repository interface for transactions."""
    
    @abstractmethod
    async def save(self, transaction: Transaction) -> None:
        """Save a transaction to the repository.
        
        Args:
            transaction: The transaction to save
        """
        pass
    
    @abstractmethod
    async def get(self, transaction_id: TransactionId) -> Optional[Transaction]:
        """Get a transaction by ID.
        
        Args:
            transaction_id: The transaction ID
            
        Returns:
            The transaction if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def find_by_currency(self, currency: str, limit: Optional[int] = None) -> List[Transaction]:
        """Find transactions by currency.
        
        Args:
            currency: The currency code
            limit: Maximum number of transactions to return
            
        Returns:
            List of transactions for the currency
        """
        pass
    
    @abstractmethod
    async def find_by_type(self, transaction_type: TransactionType, limit: Optional[int] = None) -> List[Transaction]:
        """Find transactions by type.
        
        Args:
            transaction_type: The transaction type
            limit: Maximum number of transactions to return
            
        Returns:
            List of transactions of the given type
        """
        pass
    
    @abstractmethod
    async def find_by_reference(self, reference_id: str) -> List[Transaction]:
        """Find transactions by reference ID.
        
        Args:
            reference_id: The reference ID to filter by
            
        Returns:
            List of transactions with the given reference ID
        """
        pass
    
    @abstractmethod
    async def get_recent(self, limit: int = 10) -> List[Transaction]:
        """Get recent transactions.
        
        Args:
            limit: Maximum number of transactions to return
            
        Returns:
            List of recent transactions, ordered by timestamp descending
        """
        pass


class TradingLedgerRepository(ABC):
    """Abstract repository interface for trading ledger."""
    
    @abstractmethod
    async def save(self, ledger: TradingLedger) -> None:
        """Save a trading ledger to the repository.
        
        Args:
            ledger: The trading ledger to save
        """
        pass
    
    @abstractmethod
    async def get(self) -> Optional[TradingLedger]:
        """Get the current trading ledger.
        
        Returns:
            The trading ledger if found, None otherwise
        """
        pass
    
    @abstractmethod
    async def initialize_new(self) -> TradingLedger:
        """Initialize a new trading ledger.
        
        Returns:
            New trading ledger instance
        """
        pass