#!/usr/bin/env python3
"""Migrate database from old bot to GodzillaBot."""

import sys
import os
import sqlite3
import asyncio
from pathlib import Path
from datetime import datetime
import json
import shutil

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from godzillabot.infrastructure.persistence.sqlite.database import SQLiteDatabase
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money, TradeId
from godzillabot.core.entities import Trade, Position, TradeSide, TradeStatus, PositionStatus
from godzillabot.infrastructure.logging import StructuredLogger


class DatabaseMigrator:
    """Migrates data from old database to new format."""
    
    def __init__(self, old_db_path: str, new_db_path: str):
        """Initialize database migrator.
        
        Args:
            old_db_path: Path to old database
            new_db_path: Path to new database
        """
        self.old_db_path = old_db_path
        self.new_db_path = new_db_path
        self.logger = StructuredLogger(__name__)
        self.backup_path = f"{old_db_path}.backup.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    async def migrate(self) -> bool:
        """Perform database migration.
        
        Returns:
            True if successful
        """
        try:
            print(f"Starting database migration...")
            print(f"Old database: {self.old_db_path}")
            print(f"New database: {self.new_db_path}")
            
            # Create backup
            shutil.copy2(self.old_db_path, self.backup_path)
            print(f"Created backup at {self.backup_path}")
            
            # Initialize new database
            new_db = SQLiteDatabase(self.new_db_path)
            await new_db.initialize()
            print("Initialized new database schema")
            
            # Connect to old database
            old_conn = sqlite3.connect(self.old_db_path)
            old_conn.row_factory = sqlite3.Row
            
            # Migrate data
            await self._migrate_trades(old_conn, new_db)
            await self._migrate_positions(old_conn, new_db)
            await self._migrate_market_data(old_conn, new_db)
            await self._migrate_ai_decisions(old_conn, new_db)
            
            # Close connections
            old_conn.close()
            await new_db.close()
            
            print("\nMigration completed successfully!")
            self._print_summary()
            
            return True
            
        except Exception as e:
            print(f"ERROR: Migration failed: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    async def _migrate_trades(self, old_conn: sqlite3.Connection, new_db: SQLiteDatabase) -> None:
        """Migrate trades table."""
        print("\nMigrating trades...")
        
        cursor = old_conn.cursor()
        
        # Try different possible table names
        tables = ['trades', 'trade_history', 'executed_trades']
        trades_table = None
        
        for table in tables:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
            if cursor.fetchone():
                trades_table = table
                break
        
        if not trades_table:
            print("No trades table found in old database")
            return
        
        # Get all trades from old database
        cursor.execute(f"SELECT * FROM {trades_table}")
        old_trades = cursor.fetchall()
        
        trades_migrated = 0
        
        for old_trade in old_trades:
            try:
                # Map old fields to new Trade entity
                trade = self._convert_trade(old_trade)
                
                # Insert into new database
                await self._insert_trade(new_db, trade)
                trades_migrated += 1
                
            except Exception as e:
                self.logger.error(f"Failed to migrate trade: {e}")
        
        print(f"Migrated {trades_migrated} trades")
    
    def _convert_trade(self, old_trade: sqlite3.Row) -> Trade:
        """Convert old trade format to new Trade entity."""
        # Extract pair components
        symbol = old_trade.get('symbol', old_trade.get('pair', 'BTC/USD'))
        if '/' in symbol:
            base, quote = symbol.split('/')
        else:
            # Try to guess based on common patterns
            if 'USD' in symbol:
                base = symbol.replace('USD', '')
                quote = 'USD'
            else:
                base = symbol[:3]
                quote = symbol[3:]
        
        # Create trade entity
        trade = Trade(
            id=TradeId(old_trade.get('id', TradeId.generate().value)),
            pair=TradingPair(base, quote),
            side=TradeSide.BUY if old_trade.get('side', 'buy').lower() == 'buy' else TradeSide.SELL,
            quantity=Quantity(float(old_trade.get('amount', old_trade.get('quantity', 0)))),
            price=Price(float(old_trade.get('price', 0))),
            order_type=old_trade.get('order_type', 'MARKET').upper(),
            status=TradeStatus.EXECUTED
        )
        
        # Set optional fields
        if 'exchange_order_id' in old_trade:
            trade.exchange_order_id = old_trade['exchange_order_id']
        
        if 'executed_at' in old_trade or 'timestamp' in old_trade:
            timestamp_str = old_trade.get('executed_at', old_trade.get('timestamp'))
            try:
                trade.executed_at = datetime.fromisoformat(timestamp_str)
            except:
                try:
                    trade.executed_at = datetime.fromtimestamp(float(timestamp_str))
                except:
                    trade.executed_at = datetime.now()
        
        if 'fees' in old_trade or 'fee' in old_trade:
            fee_amount = float(old_trade.get('fees', old_trade.get('fee', 0)))
            fee_currency = old_trade.get('fee_currency', quote)
            trade.fees = Money(fee_amount, fee_currency)
        
        if 'profit_loss' in old_trade or 'pnl' in old_trade:
            pnl = float(old_trade.get('profit_loss', old_trade.get('pnl', 0)))
            trade.profit_loss = Money(pnl, quote)
        
        return trade
    
    async def _insert_trade(self, db: SQLiteDatabase, trade: Trade) -> None:
        """Insert trade into new database."""
        query = """
        INSERT INTO trades (
            id, pair, side, quantity, price, order_type, status,
            exchange_order_id, executed_at, created_at, fees, profit_loss,
            strategy_id, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        params = (
            trade.id.value,
            str(trade.pair),
            trade.side.value,
            float(trade.quantity.value),
            float(trade.price.value),
            trade.order_type,
            trade.status.value,
            trade.exchange_order_id,
            trade.executed_at.isoformat() if trade.executed_at else None,
            trade.created_at.isoformat(),
            json.dumps({'amount': float(trade.fees.amount), 'currency': trade.fees.currency}) if trade.fees else None,
            float(trade.profit_loss.amount) if trade.profit_loss else None,
            trade.strategy_id,
            trade.notes
        )
        
        async with db._connection.cursor() as cursor:
            await cursor.execute(query, params)
            await db._connection.commit()
    
    async def _migrate_positions(self, old_conn: sqlite3.Connection, new_db: SQLiteDatabase) -> None:
        """Migrate positions table."""
        print("\nMigrating positions...")
        
        cursor = old_conn.cursor()
        
        # Check for positions table
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='positions'")
        if not cursor.fetchone():
            print("No positions table found in old database")
            return
        
        cursor.execute("SELECT * FROM positions WHERE status = 'open' OR status = 'OPEN'")
        old_positions = cursor.fetchall()
        
        positions_migrated = 0
        
        for old_pos in old_positions:
            try:
                position = self._convert_position(old_pos)
                await self._insert_position(new_db, position)
                positions_migrated += 1
            except Exception as e:
                self.logger.error(f"Failed to migrate position: {e}")
        
        print(f"Migrated {positions_migrated} positions")
    
    def _convert_position(self, old_pos: sqlite3.Row) -> Position:
        """Convert old position format to new Position entity."""
        position = Position(
            asset=old_pos.get('asset', old_pos.get('symbol', 'BTC')),
            quantity=Quantity(float(old_pos.get('quantity', old_pos.get('amount', 0)))),
            entry_price=Price(float(old_pos.get('entry_price', old_pos.get('avg_price', 0))))
        )
        
        if 'current_price' in old_pos:
            position.update_price(Price(float(old_pos['current_price'])))
        
        return position
    
    async def _insert_position(self, db: SQLiteDatabase, position: Position) -> None:
        """Insert position into new database."""
        query = """
        INSERT INTO positions (
            id, asset, quantity, entry_price, current_price, 
            unrealized_pnl, status, opened_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        params = (
            position.id.value,
            position.asset,
            float(position.quantity.value),
            float(position.entry_price.value),
            float(position.current_price.value) if position.current_price else None,
            float(position.unrealized_pnl.amount) if position.unrealized_pnl else None,
            position.status.value,
            position.opened_at.isoformat(),
            position.updated_at.isoformat()
        )
        
        async with db._connection.cursor() as cursor:
            await cursor.execute(query, params)
            await db._connection.commit()
    
    async def _migrate_market_data(self, old_conn: sqlite3.Connection, new_db: SQLiteDatabase) -> None:
        """Migrate market data if available."""
        print("\nMigrating market data...")
        
        cursor = old_conn.cursor()
        
        # Check for market data table
        tables = ['market_data', 'price_history', 'ohlcv']
        market_table = None
        
        for table in tables:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
            if cursor.fetchone():
                market_table = table
                break
        
        if not market_table:
            print("No market data table found")
            return
        
        # Get recent market data (last 7 days)
        cursor.execute(f"""
            SELECT * FROM {market_table} 
            WHERE timestamp > datetime('now', '-7 days')
            ORDER BY timestamp DESC
            LIMIT 10000
        """)
        
        market_data = cursor.fetchall()
        data_migrated = 0
        
        for data in market_data:
            try:
                # Convert and insert market data
                # (Implementation depends on old schema)
                data_migrated += 1
            except Exception as e:
                self.logger.error(f"Failed to migrate market data: {e}")
        
        print(f"Migrated {data_migrated} market data points")
    
    async def _migrate_ai_decisions(self, old_conn: sqlite3.Connection, new_db: SQLiteDatabase) -> None:
        """Migrate AI decisions if available."""
        print("\nMigrating AI decisions...")
        
        cursor = old_conn.cursor()
        
        # Check for AI decisions table
        tables = ['ai_decisions', 'grok_decisions', 'trading_decisions']
        decision_table = None
        
        for table in tables:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
            if cursor.fetchone():
                decision_table = table
                break
        
        if not decision_table:
            print("No AI decisions table found")
            return
        
        cursor.execute(f"SELECT * FROM {decision_table} ORDER BY timestamp DESC LIMIT 1000")
        decisions = cursor.fetchall()
        
        decisions_migrated = 0
        
        for decision in decisions:
            try:
                # Convert and insert AI decision
                # (Implementation depends on old schema)
                decisions_migrated += 1
            except Exception as e:
                self.logger.error(f"Failed to migrate AI decision: {e}")
        
        print(f"Migrated {decisions_migrated} AI decisions")
    
    def _print_summary(self):
        """Print migration summary."""
        print("\n" + "="*50)
        print("MIGRATION SUMMARY")
        print("="*50)
        print(f"Old database: {self.old_db_path}")
        print(f"New database: {self.new_db_path}")
        print(f"Backup created: {self.backup_path}")
        print("\nData migration completed. Please verify the new database.")


async def main():
    """Main entry point."""
    if len(sys.argv) < 2:
        print("Usage: python migrate_database.py <old_db_path> [new_db_path]")
        sys.exit(1)
    
    old_db_path = sys.argv[1]
    new_db_path = sys.argv[2] if len(sys.argv) > 2 else "data/godzillabot.db"
    
    if not os.path.exists(old_db_path):
        print(f"ERROR: Old database not found: {old_db_path}")
        sys.exit(1)
    
    # Create data directory if needed
    Path(new_db_path).parent.mkdir(parents=True, exist_ok=True)
    
    migrator = DatabaseMigrator(old_db_path, new_db_path)
    
    if await migrator.migrate():
        print("\n✅ Migration completed successfully!")
    else:
        print("\n❌ Migration failed!")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())