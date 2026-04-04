"""SQLite database connection and schema management."""

import aiosqlite
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class Database:
    """SQLite database connection manager."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._connection: Optional[aiosqlite.Connection] = None
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    async def initialize(self) -> None:
        """Initialize connection and create tables."""
        self._connection = await aiosqlite.connect(self.db_path)
        self._connection.row_factory = aiosqlite.Row
        await self._connection.execute("PRAGMA foreign_keys = ON")
        await self._connection.execute("PRAGMA journal_mode = WAL")
        await self._create_tables()
        await self._apply_migrations()

    async def _create_tables(self) -> None:
        """Create database tables."""
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id TEXT PRIMARY KEY,
                pair_base TEXT NOT NULL, pair_quote TEXT NOT NULL,
                side TEXT NOT NULL, order_type TEXT NOT NULL,
                quantity REAL NOT NULL, price REAL NOT NULL,
                status TEXT NOT NULL, created_at TIMESTAMP NOT NULL,
                executed_at TIMESTAMP, executed_price REAL,
                stop_loss REAL, take_profit REAL, cancel_reason TEXT,
                fee_cost REAL NOT NULL DEFAULT 0
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_pair ON trades(pair_base, pair_quote)")
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_created_at ON trades(created_at DESC)")

        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL UNIQUE, quantity REAL NOT NULL,
                entry_price REAL NOT NULL, is_closed BOOLEAN NOT NULL DEFAULT 0,
                exit_price REAL, realized_pnl REAL,
                stop_loss REAL, take_profit REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, closed_at TIMESTAMP,
                quote_currency TEXT NOT NULL DEFAULT 'USD'
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_positions_asset ON positions(asset)")

        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS market_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair_base TEXT NOT NULL, pair_quote TEXT NOT NULL,
                bid REAL NOT NULL, ask REAL NOT NULL, last REAL NOT NULL,
                volume REAL NOT NULL, timestamp TIMESTAMP NOT NULL,
                high_24h REAL, low_24h REAL, vwap_24h REAL
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_market_data_pair "
            "ON market_data(pair_base, pair_quote, timestamp DESC)")

        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS ohlcv_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair_base TEXT NOT NULL, pair_quote TEXT NOT NULL,
                timeframe TEXT NOT NULL, timestamp TIMESTAMP NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                close REAL NOT NULL, volume REAL NOT NULL,
                UNIQUE(pair_base, pair_quote, timeframe, timestamp)
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_ohlcv_pair "
            "ON ohlcv_data(pair_base, pair_quote, timeframe, timestamp DESC)")

        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY, currency TEXT NOT NULL,
                amount REAL NOT NULL, transaction_type TEXT NOT NULL,
                timestamp TIMESTAMP NOT NULL, description TEXT,
                reference_id TEXT, metadata TEXT
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_tx_currency "
            "ON transactions(currency, timestamp DESC)")

        # Decision journal -- every AI decision recorded for learning
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS decision_journal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP NOT NULL,
                pair TEXT NOT NULL,
                action TEXT NOT NULL,
                confidence REAL NOT NULL,
                reasoning TEXT,
                indicators_json TEXT,
                price_at_decision REAL NOT NULL,
                portfolio_value REAL,
                outcome TEXT DEFAULT 'OPEN',
                outcome_pnl_usd REAL,
                outcome_pnl_pct REAL,
                outcome_hold_duration_hours REAL,
                closed_at TIMESTAMP,
                risk_assessment_json TEXT
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_journal_pair "
            "ON decision_journal(pair, timestamp DESC)")
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_journal_outcome "
            "ON decision_journal(outcome)")

        # Rolling performance metrics snapshot
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS performance_metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP NOT NULL,
                total_trades INTEGER,
                win_count INTEGER,
                loss_count INTEGER,
                win_rate REAL,
                avg_win_pct REAL,
                avg_loss_pct REAL,
                expectancy REAL,
                profit_factor REAL,
                max_drawdown_pct REAL,
                sharpe_estimate REAL,
                best_pair TEXT,
                worst_pair TEXT,
                metrics_json TEXT
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_perf_ts "
            "ON performance_metrics(timestamp DESC)")

        await self._connection.commit()

    async def _apply_migrations(self) -> None:
        """Apply column migrations for backward compatibility."""
        try:
            info = await self.fetchall("PRAGMA table_info(positions)")
            cols = [row['name'].lower() for row in info]
            for col in ('stop_loss', 'take_profit'):
                if col not in cols:
                    await self._connection.execute(
                        f"ALTER TABLE positions ADD COLUMN {col} REAL")
                    await self._connection.commit()
            if 'quote_currency' not in cols:
                await self._connection.execute(
                    "ALTER TABLE positions ADD COLUMN quote_currency TEXT NOT NULL DEFAULT 'USD'")
                await self._connection.commit()
        except Exception as e:
            logger.error(f"Migration error (positions): {e}")

        try:
            info = await self.fetchall("PRAGMA table_info(trades)")
            cols = [row['name'].lower() for row in info]
            if 'fee_cost' not in cols:
                await self._connection.execute(
                    "ALTER TABLE trades ADD COLUMN fee_cost REAL NOT NULL DEFAULT 0")
                await self._connection.commit()
        except Exception as e:
            logger.error(f"Migration error (trades): {e}")

        # decision_journal: risk_assessment_json added in later schema; older
        # DBs need an ALTER to avoid "no such column" on journal writes.
        try:
            info = await self.fetchall("PRAGMA table_info(decision_journal)")
            cols = [row['name'].lower() for row in info]
            if 'risk_assessment_json' not in cols:
                await self._connection.execute(
                    "ALTER TABLE decision_journal "
                    "ADD COLUMN risk_assessment_json TEXT"
                )
                await self._connection.commit()
        except Exception as e:
            logger.error(f"Migration error (decision_journal): {e}")

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            raise RuntimeError("Database not initialized.")
        return self._connection

    async def execute(self, query: str, parameters: tuple = ()) -> aiosqlite.Cursor:
        return await self.connection.execute(query, parameters)

    async def fetchone(self, query: str, parameters: tuple = ()):
        cursor = await self.execute(query, parameters)
        return await cursor.fetchone()

    async def fetchall(self, query: str, parameters: tuple = ()) -> list:
        cursor = await self.execute(query, parameters)
        return await cursor.fetchall()

    async def commit(self) -> None:
        await self.connection.commit()

    async def close(self) -> None:
        if self._connection:
            try:
                await self._connection.commit()
            except Exception as e:
                logger.warning(f"Database commit error during close: {e}")
            try:
                await self._connection.close()
            except Exception as e:
                logger.warning(f"Database close error: {e}")
            finally:
                self._connection = None
