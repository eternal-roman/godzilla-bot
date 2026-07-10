"""Schema migration: pre-v0.5 DBs must gain trade identity columns on startup."""

import os
import tempfile

import aiosqlite
import pytest

from persistence.database import Database


@pytest.mark.asyncio
async def test_legacy_trades_table_gains_venue_columns():
    """CREATE TABLE IF NOT EXISTS must not block ALTER for venue_trade_id."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        async with aiosqlite.connect(path) as conn:
            await conn.execute(
                """
                CREATE TABLE trades (
                    id TEXT PRIMARY KEY,
                    pair_base TEXT NOT NULL, pair_quote TEXT NOT NULL,
                    side TEXT NOT NULL, order_type TEXT NOT NULL,
                    quantity REAL NOT NULL, price REAL NOT NULL,
                    status TEXT NOT NULL, created_at TIMESTAMP NOT NULL,
                    executed_at TIMESTAMP, executed_price REAL,
                    stop_loss REAL, take_profit REAL, cancel_reason TEXT
                )
                """
            )
            await conn.execute(
                "INSERT INTO trades "
                "(id, pair_base, pair_quote, side, order_type, quantity, price, "
                "status, created_at) VALUES "
                "('t1','BTC','USD','BUY','MARKET',0.01,50000,'EXECUTED',"
                "'2026-01-01T00:00:00')"
            )
            await conn.commit()

        db = Database(path)
        await db.initialize()
        cols = {r["name"] for r in await db.fetchall("PRAGMA table_info(trades)")}
        assert "venue_trade_id" in cols
        assert "venue_order_id" in cols
        assert "client_order_id" in cols
        assert "fee_currency" in cols
        assert "fee_cost" in cols
        idx = {r["name"] for r in await db.fetchall("PRAGMA index_list(trades)")}
        assert "idx_trades_venue_trade_id" in idx
        row = await db.fetchone("SELECT id FROM trades WHERE id = 't1'")
        assert row is not None
        await db.close()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
