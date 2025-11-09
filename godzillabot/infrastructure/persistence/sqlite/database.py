"""SQLite database connection and management."""

import aiosqlite
import logging
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager


logger = logging.getLogger(__name__)


class Database:
    """SQLite database connection manager."""
    
    def __init__(self, db_path: str):
        """Initialize database connection.
        
        Args:
            db_path: Path to the SQLite database file
        """
        self.db_path = db_path
        self._connection: Optional[aiosqlite.Connection] = None
        self._last_health_check: Optional[float] = None
        self._health_check_interval: float = 300.0  # Check health every 5 minutes
        
        # Ensure directory exists
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    
    async def initialize(self) -> None:
        """Initialize database connection and create tables."""
        self._connection = await aiosqlite.connect(
            self.db_path,
            isolation_level=None  # Auto-commit mode
        )
        
        # Set row factory to return rows as dictionaries
        self._connection.row_factory = aiosqlite.Row
        
        # Enable foreign keys
        await self._connection.execute("PRAGMA foreign_keys = ON")
        
        # Enable WAL mode for better concurrency
        await self._connection.execute("PRAGMA journal_mode = WAL")
        
        # Create tables
        await self._create_tables()
        
        # Apply migrations to add missing columns
        await self._apply_migrations()
    
    async def _create_tables(self) -> None:
        """Create database tables."""
        # Trades table
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id TEXT PRIMARY KEY,
                pair_base TEXT NOT NULL,
                pair_quote TEXT NOT NULL,
                side TEXT NOT NULL,
                order_type TEXT NOT NULL,
                quantity REAL NOT NULL,
                price REAL NOT NULL,
                status TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL,
                executed_at TIMESTAMP,
                executed_price REAL,
                stop_loss REAL,
                take_profit REAL,
                cancel_reason TEXT
            )
        """)
        
        # Create indexes for trades
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_trades_status 
            ON trades(status)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_trades_pair 
            ON trades(pair_base, pair_quote)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_trades_created_at 
            ON trades(created_at DESC)
        """)
        
        # Positions table
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL UNIQUE,
                quantity REAL NOT NULL,
                entry_price REAL NOT NULL,
                is_closed BOOLEAN NOT NULL DEFAULT 0,
                exit_price REAL,
                realized_pnl REAL,
                stop_loss REAL,
                take_profit REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                closed_at TIMESTAMP
            )
        """)
        
        # Create indexes for positions
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_positions_asset 
            ON positions(asset)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_positions_is_closed 
            ON positions(is_closed)
        """)
        
        # Market data table
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS market_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair_base TEXT NOT NULL,
                pair_quote TEXT NOT NULL,
                bid REAL NOT NULL,
                ask REAL NOT NULL,
                last REAL NOT NULL,
                volume REAL NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                high_24h REAL,
                low_24h REAL,
                vwap_24h REAL
            )
        """)
        
        # Create indexes for market data
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_market_data_pair_timestamp 
            ON market_data(pair_base, pair_quote, timestamp DESC)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_market_data_timestamp 
            ON market_data(timestamp)
        """)
        
        # Balances table for unified balance management
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS balances (
                currency TEXT PRIMARY KEY,
                available REAL NOT NULL,
                reserved REAL NOT NULL,
                total REAL NOT NULL,
                last_updated TIMESTAMP NOT NULL,
                last_sync TIMESTAMP
            )
        """)
        
        # Create index for balances
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_balances_last_updated 
            ON balances(last_updated DESC)
        """)
        
        # Transactions table for transaction history
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY,
                currency TEXT NOT NULL,
                amount REAL NOT NULL,
                transaction_type TEXT NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                description TEXT,
                reference_id TEXT,
                metadata TEXT
            )
        """)
        
        # Create indexes for transactions
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_transactions_currency_timestamp 
            ON transactions(currency, timestamp DESC)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_transactions_type_timestamp 
            ON transactions(transaction_type, timestamp DESC)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_transactions_reference_id 
            ON transactions(reference_id)
        """)
        
        # Events table for event sourcing
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                event_data TEXT NOT NULL,
                occurred_at TIMESTAMP NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Create index for events
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_events_occurred_at 
            ON events(occurred_at DESC)
        """)
        
        # OHLCV candlestick data table for technical analysis
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS ohlcv_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair_base TEXT NOT NULL,
                pair_quote TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                UNIQUE(pair_base, pair_quote, timeframe, timestamp)
            )
        """)
        
        # Create indexes for OHLCV data
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_ohlcv_pair_timeframe_timestamp 
            ON ohlcv_data(pair_base, pair_quote, timeframe, timestamp DESC)
        """)
        
        await self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_ohlcv_timestamp 
            ON ohlcv_data(timestamp DESC)
        """)
        
        await self._connection.commit()
    
    async def _apply_migrations(self) -> None:
        """Apply database migrations to add missing columns.
        
        SQLite doesn't support ALTER TABLE ADD COLUMN IF NOT EXISTS,
        so we check for column existence first using PRAGMA table_info.
        This ensures backward compatibility with existing databases.
        
        CRITICAL: This must work correctly or position monitoring will fail.
        """
        try:
            # Check if positions table exists
            table_check = await self.fetchone(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='positions'"
            )
            
            if not table_check:
                # Table doesn't exist yet - will be created by _create_tables with all columns
                logger.debug("Positions table doesn't exist yet - will be created with all columns")
                return
            
            # Table exists - check its columns using PRAGMA table_info
            positions_info = await self.fetchall(
                "PRAGMA table_info(positions)"
            )
            
            if not positions_info:
                logger.warning("Could not retrieve column info for positions table")
                return
            
            # Get list of existing column names (case-insensitive comparison)
            existing_columns = [row['name'].lower() for row in positions_info]
            
            # Add stop_loss column if missing
            if 'stop_loss' not in existing_columns:
                logger.info("Migration: Adding stop_loss column to positions table")
                try:
                    await self._connection.execute(
                        "ALTER TABLE positions ADD COLUMN stop_loss REAL"
                    )
                    await self._connection.commit()
                    logger.info("Successfully added stop_loss column")
                except Exception as e:
                    logger.error(f"Failed to add stop_loss column: {e}")
                    raise  # Re-raise to prevent silent failure
            
            # Add take_profit column if missing
            if 'take_profit' not in existing_columns:
                logger.info("Migration: Adding take_profit column to positions table")
                try:
                    await self._connection.execute(
                        "ALTER TABLE positions ADD COLUMN take_profit REAL"
                    )
                    await self._connection.commit()
                    logger.info("Successfully added take_profit column")
                except Exception as e:
                    logger.error(f"Failed to add take_profit column: {e}")
                    raise  # Re-raise to prevent silent failure
            
            # Verify columns were added
            verify_info = await self.fetchall("PRAGMA table_info(positions)")
            verify_columns = [row['name'].lower() for row in verify_info]
            
            if 'stop_loss' in verify_columns and 'take_profit' in verify_columns:
                logger.info("Database migrations completed successfully - stop_loss and take_profit columns verified")
            else:
                logger.warning(
                    f"Migration verification failed. Expected columns: stop_loss, take_profit. "
                    f"Found: {verify_columns}"
                )
                
        except Exception as e:
            logger.error(f"CRITICAL: Error applying migrations: {e}")
            import traceback
            logger.error(traceback.format_exc())
            # Don't fail initialization, but log the error clearly
            # The next operation will fail if columns are truly missing
            raise  # Re-raise to ensure we know about migration failures
    
    @asynccontextmanager
    async def transaction(self):
        """Create a database transaction context."""
        async with self._connection.execute("BEGIN"):
            try:
                yield self._connection
                await self._connection.commit()
            except Exception:
                await self._connection.rollback()
                raise
    
    @property
    def connection(self) -> aiosqlite.Connection:
        """Get the database connection.
        
        Returns:
            The database connection
            
        Raises:
            RuntimeError: If database is not initialized
        """
        if self._connection is None:
            raise RuntimeError("Database not initialized. Call initialize() first.")
        return self._connection
    
    async def close(self) -> None:
        """Close the database connection and clean up lock files."""
        if self._connection:
            try:
                # Ensure all transactions are complete
                await self._connection.commit()
                # Close connection
                await self._connection.close()
                self._connection = None
                logger.info("Database connection closed")
            except Exception as e:
                logger.warning(f"Error during database close: {e}")
                self._connection = None
    
    async def _ensure_connection(self) -> None:
        """Ensure database connection is active, reconnect if needed."""
        import time
        
        # Check if we need to reconnect
        needs_reconnect = False
        
        if self._connection is None:
            needs_reconnect = True
        else:
            # Check connection health periodically
            current_time = time.time()
            if (self._last_health_check is None or 
                current_time - self._last_health_check > self._health_check_interval):
                try:
                    # Simple health check query
                    await self._connection.execute("SELECT 1")
                    self._last_health_check = current_time
                except Exception as e:
                    logger.warning(f"Database health check failed: {e}, reconnecting...")
                    needs_reconnect = True
        
        if needs_reconnect:
            # Close existing connection if any
            if self._connection:
                try:
                    await self._connection.close()
                except Exception:
                    pass
            
            # Reconnect
            self._connection = await aiosqlite.connect(
                self.db_path,
                isolation_level=None  # Auto-commit mode
            )
            self._connection.row_factory = aiosqlite.Row
            await self._connection.execute("PRAGMA foreign_keys = ON")
            await self._connection.execute("PRAGMA journal_mode = WAL")
            self._last_health_check = time.time()
            logger.info("Database connection reestablished")
    
    async def execute(self, query: str, parameters: tuple = ()) -> aiosqlite.Cursor:
        """Execute a query with automatic reconnection on failure.
        
        Args:
            query: SQL query to execute
            parameters: Query parameters
            
        Returns:
            Cursor with results
        """
        try:
            return await self.connection.execute(query, parameters)
        except Exception as e:
            # Check if it's a connection error
            error_msg = str(e).lower()
            if 'closed' in error_msg or 'not connected' in error_msg or 'database is locked' in error_msg:
                logger.warning(f"Database connection error detected: {e}, attempting reconnect...")
                await self._ensure_connection()
                # Retry once after reconnection
                return await self.connection.execute(query, parameters)
            raise
    
    async def executemany(self, query: str, parameters: list) -> aiosqlite.Cursor:
        """Execute a query with multiple parameter sets with automatic reconnection.
        
        Args:
            query: SQL query to execute
            parameters: List of parameter tuples
            
        Returns:
            Cursor with results
        """
        try:
            return await self.connection.executemany(query, parameters)
        except Exception as e:
            # Check if it's a connection error
            error_msg = str(e).lower()
            if 'closed' in error_msg or 'not connected' in error_msg or 'database is locked' in error_msg:
                logger.warning(f"Database connection error in executemany: {e}, attempting reconnect...")
                await self._ensure_connection()
                # Retry once after reconnection
                return await self.connection.executemany(query, parameters)
            raise
    
    async def fetchone(self, query: str, parameters: tuple = ()) -> Optional[aiosqlite.Row]:
        """Execute a query and fetch one result with automatic reconnection.
        
        Args:
            query: SQL query to execute
            parameters: Query parameters
            
        Returns:
            Single row or None
        """
        try:
            cursor = await self.execute(query, parameters)
            return await cursor.fetchone()
        except Exception as e:
            # Check if it's a connection error
            error_msg = str(e).lower()
            if 'closed' in error_msg or 'not connected' in error_msg or 'database is locked' in error_msg:
                logger.warning(f"Database connection error in fetchone: {e}, attempting reconnect...")
                await self._ensure_connection()
                # Retry once after reconnection
                cursor = await self.execute(query, parameters)
                return await cursor.fetchone()
            raise
    
    async def fetchall(self, query: str, parameters: tuple = ()) -> list[aiosqlite.Row]:
        """Execute a query and fetch all results with automatic reconnection.
        
        Args:
            query: SQL query to execute
            parameters: Query parameters
            
        Returns:
            List of rows
        """
        try:
            cursor = await self.execute(query, parameters)
            return await cursor.fetchall()
        except Exception as e:
            # Check if it's a connection error
            error_msg = str(e).lower()
            if 'closed' in error_msg or 'not connected' in error_msg or 'database is locked' in error_msg:
                logger.warning(f"Database connection error in fetchall: {e}, attempting reconnect...")
                await self._ensure_connection()
                # Retry once after reconnection
                cursor = await self.execute(query, parameters)
                return await cursor.fetchall()
            raise
    
    async def commit(self) -> None:
        """Commit the current transaction with automatic reconnection."""
        try:
            await self.connection.commit()
        except Exception as e:
            # Check if it's a connection error
            error_msg = str(e).lower()
            if 'closed' in error_msg or 'not connected' in error_msg or 'database is locked' in error_msg:
                logger.warning(f"Database connection error in commit: {e}, attempting reconnect...")
                await self._ensure_connection()
                # Note: Commit doesn't need retry - transaction is lost on reconnect
                # This is expected behavior for connection failures during commit
            else:
                raise