"""SQLite database connection and schema management."""

import aiosqlite
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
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
        await self._connection.execute("PRAGMA busy_timeout = 30000")  # 30s wait under contention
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
                fee_cost REAL NOT NULL DEFAULT 0,
                fee_currency TEXT,
                venue_trade_id TEXT,
                venue_order_id TEXT,
                client_order_id TEXT
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_pair ON trades(pair_base, pair_quote)")
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_trades_created_at ON trades(created_at DESC)")
        # idx_trades_venue_trade_id is created in _apply_migrations after
        # venue_trade_id is ensured on existing DBs (CREATE TABLE IF NOT EXISTS
        # does not add columns to pre-v0.5 trades tables).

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

        # Parameter store -- centralized learnable parameter values
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS parameter_store (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
        """)

        # Parameter audit -- full change history for rollback and observability
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS parameter_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parameter_key TEXT NOT NULL,
                old_value_json TEXT,
                new_value_json TEXT NOT NULL,
                changed_by TEXT NOT NULL,
                reason TEXT,
                timestamp TIMESTAMP NOT NULL
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_param_audit_key "
            "ON parameter_audit(parameter_key, timestamp DESC)")
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_param_audit_ts "
            "ON parameter_audit(timestamp DESC)")

        # Learning proposals -- agent-proposed parameter changes
        await self._connection.execute("""
            CREATE TABLE IF NOT EXISTS learning_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_name TEXT NOT NULL,
                parameter_key TEXT NOT NULL,
                current_value_json TEXT NOT NULL,
                proposed_value_json TEXT NOT NULL,
                confidence REAL NOT NULL,
                reasoning TEXT NOT NULL,
                evidence_json TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                auto_apply BOOLEAN NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                resolved_at TIMESTAMP,
                resolved_by TEXT
            )
        """)
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_proposals_status "
            "ON learning_proposals(status, created_at DESC)")
        await self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_proposals_agent "
            "ON learning_proposals(agent_name, created_at DESC)")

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
                await self._connection.rollback()
            except Exception:
                pass

        try:
            info = await self.fetchall("PRAGMA table_info(trades)")
            cols = [row['name'].lower() for row in info]
            if 'fee_cost' not in cols:
                await self._connection.execute(
                    "ALTER TABLE trades ADD COLUMN fee_cost REAL NOT NULL DEFAULT 0")
                await self._connection.commit()
            for col, decl in (
                ('fee_currency', 'TEXT'),
                ('venue_trade_id', 'TEXT'),
                ('venue_order_id', 'TEXT'),
                ('client_order_id', 'TEXT'),
            ):
                if col not in cols:
                    await self._connection.execute(
                        f"ALTER TABLE trades ADD COLUMN {col} {decl}"
                    )
                    await self._connection.commit()
                    logger.info(f"[DB] Migrated trades: added {col}")
            # Unique index for venue trade dedupe (NULL venue_trade_id allowed multiple)
            await self._connection.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_trades_venue_trade_id "
                "ON trades(venue_trade_id) WHERE venue_trade_id IS NOT NULL"
            )
            await self._connection.commit()
        except Exception as e:
            logger.error(f"Migration error (trades): {e}")
            try:
                await self._connection.rollback()
            except Exception:
                pass

        # decision_journal: risk_assessment_json added in later schema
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
            try:
                await self._connection.rollback()
            except Exception:
                pass

        # decision_journal: strategy column for per-strategy Kelly sizing
        try:
            info = await self.fetchall("PRAGMA table_info(decision_journal)")
            cols = [row['name'].lower() for row in info]
            if 'strategy' not in cols:
                await self._connection.execute(
                    "ALTER TABLE decision_journal "
                    "ADD COLUMN strategy TEXT DEFAULT 'trend_following'"
                )
                await self._connection.commit()
                logger.info("[DB] Migrated decision_journal: added strategy column")
        except Exception as e:
            logger.error(f"Migration error (decision_journal strategy): {e}")
            try:
                await self._connection.rollback()
            except Exception:
                pass

        # grid_orders: paired_buy_price tracks the entry price for
        # counter-sell profit calculation; lost on restart without this.
        try:
            info = await self.fetchall("PRAGMA table_info(grid_orders)")
            if info:  # table exists
                cols = [row['name'].lower() for row in info]
                if 'paired_buy_price' not in cols:
                    await self._connection.execute(
                        "ALTER TABLE grid_orders ADD COLUMN paired_buy_price REAL"
                    )
                    await self._connection.commit()
                    logger.info("[DB] Migrated grid_orders: added paired_buy_price")
        except Exception as e:
            logger.error(f"Migration error (grid_orders): {e}")
            try:
                await self._connection.rollback()
            except Exception:
                pass

    async def validate_on_startup(self) -> None:
        """Run data consistency checks on startup.

        Closes orphaned journal entries, cleans stale data, and logs
        any inconsistencies for manual review.
        """
        now_utc = datetime.now(timezone.utc)

        # 1. Close orphaned OPEN journal entries older than 48 hours.
        #    These are decisions where the outcome was never recorded
        #    (e.g., crash between trade execution and outcome linkage).
        try:
            cutoff_48h = (now_utc - timedelta(hours=48)).isoformat()
            async with self._connection.execute(
                "UPDATE decision_journal SET outcome = 'SKIPPED' "
                "WHERE outcome = 'OPEN' "
                "AND timestamp < ?",
                (cutoff_48h,),
            ) as cursor:
                rowcount = cursor.rowcount if cursor.rowcount is not None else 0
            await self._connection.commit()
            if rowcount > 0:
                logger.warning(
                    f"[DB] Closed {rowcount} orphaned journal entries "
                    f"(OPEN > 48h, marked SKIPPED)"
                )
        except Exception as e:
            logger.error(f"[DB] Orphaned journal cleanup failed: {e}")

        # 2. Purge old market_data ticks (keep last 7 days).
        try:
            cutoff_7d = (now_utc - timedelta(days=7)).isoformat()
            async with self._connection.execute(
                "DELETE FROM market_data WHERE timestamp < ?",
                (cutoff_7d,),
            ) as cursor:
                rowcount = cursor.rowcount if cursor.rowcount is not None else 0
            await self._connection.commit()
            if rowcount > 0:
                logger.info(f"[DB] Purged {rowcount} old market_data rows")
        except Exception as e:
            logger.error(f"[DB] Market data cleanup failed: {e}")

        # 3. Purge old OHLCV data (keep last 90 days).
        try:
            cutoff_90d = (now_utc - timedelta(days=90)).isoformat()
            async with self._connection.execute(
                "DELETE FROM ohlcv_data WHERE timestamp < ?",
                (cutoff_90d,),
            ) as cursor:
                rowcount = cursor.rowcount if cursor.rowcount is not None else 0
            await self._connection.commit()
            if rowcount > 0:
                logger.info(f"[DB] Purged {rowcount} old OHLCV rows")
        except Exception as e:
            logger.error(f"[DB] OHLCV cleanup failed: {e}")

        # 4. Log open position count for operator awareness.
        try:
            row = await self.fetchone(
                "SELECT COUNT(*) as cnt FROM positions WHERE is_closed = 0"
            )
            open_count = row['cnt'] if row else 0
            if open_count > 0:
                logger.info(f"[DB] {open_count} open position(s) restored from previous session")
        except Exception:
            pass

        await self._connection.commit()

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            raise RuntimeError("Database not initialized.")
        return self._connection

    async def execute(self, query: str, parameters: tuple = ()) -> aiosqlite.Cursor:
        """Execute a statement.

        Returns a live cursor so callers can read ``lastrowid``/``rowcount``.
        Callers should not hold the cursor long; use :meth:`fetchone`/
        :meth:`fetchall` for reads (they close the cursor automatically).

        Note: the returned cursor is not automatically closed. For INSERT
        statements where only ``lastrowid`` is needed, prefer
        :meth:`execute_insert` which properly scopes the cursor lifetime.
        """
        return await self.connection.execute(query, parameters)

    async def execute_insert(self, query: str, parameters: tuple = ()) -> int:
        """Execute an INSERT and return the new rowid.

        Scopes the cursor lifetime within a context manager so it is
        reliably closed after ``lastrowid`` is read.
        """
        async with self.connection.execute(query, parameters) as cursor:
            rowid = cursor.lastrowid
        return rowid or 0

    async def fetchone(self, query: str, parameters: tuple = ()):
        async with self.connection.execute(query, parameters) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def fetchall(self, query: str, parameters: tuple = ()) -> list:
        async with self.connection.execute(query, parameters) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def commit(self) -> None:
        await self.connection.commit()

    @asynccontextmanager
    async def write_transaction(self):
        """Serialize trade + position writes with rollback on failure."""
        async with self.connection.execute("BEGIN IMMEDIATE") as cursor:
            pass
        try:
            yield self
            await self.connection.commit()
        except BaseException:
            try:
                await self.connection.rollback()
            except Exception:
                pass
            raise

    async def close(self) -> None:
        if self._connection:
            try:
                await self._connection.commit()
            except Exception as e:
                logger.warning(f"Database commit error during close: {e}")
            try:
                await self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass  # non-critical; WAL will be cleaned on next open
            try:
                await self._connection.close()
            except Exception as e:
                logger.warning(f"Database close error: {e}")
            finally:
                self._connection = None
