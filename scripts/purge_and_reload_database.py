#!/usr/bin/env python3
"""
Database Purge and Reload Script

This script safely purges all data from the SQL database and reloads
trade history with accurate FIFO cost basis calculations.
"""

import asyncio
import sys
import os
import sqlite3
from pathlib import Path
from typing import List, Dict, Any
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors

class DatabasePurgeReloader:
    """Safely purge and reload database with accurate trade history."""
    
    def __init__(self):
        self.logger = StructuredLogger(__name__)
        self.db_path = "data/godzillabot.db"
        
    def purge_database_tables(self):
        """Safely purge all data from database tables while preserving schema."""
        print(f"{Colors.WARNING}🗑️  Purging database tables...{Colors.RESET}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # Get all tables except sqlite_sequence
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence';")
            tables = cursor.fetchall()
            
            # Disable foreign key constraints temporarily
            cursor.execute("PRAGMA foreign_keys = OFF;")
            
            # Delete all data from each table
            for table_name in tables:
                table = table_name[0]
                cursor.execute(f"DELETE FROM {table};")
                print(f"  ✅ Cleared table: {table}")
            
            # Reset auto-increment sequences
            cursor.execute("DELETE FROM sqlite_sequence;")
            
            # Re-enable foreign key constraints
            cursor.execute("PRAGMA foreign_keys = ON;")
            
            conn.commit()
            print(f"{Colors.SUCCESS}✅ Database tables purged successfully{Colors.RESET}")
            
        except Exception as e:
            conn.rollback()
            print(f"{Colors.ERROR}❌ Failed to purge database: {e}{Colors.RESET}")
            raise
        finally:
            conn.close()
    
    def verify_purge(self):
        """Verify that all tables are empty."""
        print(f"{Colors.INFO}🔍 Verifying database purge...{Colors.RESET}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence';")
            tables = cursor.fetchall()
            
            total_rows = 0
            for table_name in tables:
                table = table_name[0]
                cursor.execute(f"SELECT COUNT(*) FROM {table};")
                count = cursor.fetchone()[0]
                total_rows += count
                print(f"  📊 {table}: {count} rows")
            
            if total_rows == 0:
                print(f"{Colors.SUCCESS}✅ Database successfully purged - all tables empty{Colors.RESET}")
                return True
            else:
                print(f"{Colors.ERROR}❌ Database purge incomplete - {total_rows} rows remaining{Colors.RESET}")
                return False
                
        except Exception as e:
            print(f"{Colors.ERROR}❌ Failed to verify purge: {e}{Colors.RESET}")
            return False
        finally:
            conn.close()
    
    async def reload_trade_history(self):
        """Reload trade history using the import script."""
        print(f"{Colors.INFO}📊 Reloading trade history with FIFO cost basis...{Colors.RESET}")
        
        # Import the trade history importer
        from scripts.import_trade_history import TradeHistoryImporter
        
        # Load environment variables
        from dotenv import load_dotenv
        load_dotenv()
        
        api_key = os.getenv('KRAKEN_API_KEY')
        secret = os.getenv('KRAKEN_SECRET_KEY')
        
        if not api_key or not secret:
            print(f"{Colors.ERROR}❌ Kraken API credentials not found in environment{Colors.RESET}")
            print("Please set KRAKEN_API_KEY and KRAKEN_SECRET_KEY in your .env file")
            return False
        
        importer = TradeHistoryImporter()
        
        try:
            # Initialize importer
            await importer.initialize()
            
            # Fetch trades from Kraken
            print(f"{Colors.INFO}📈 Fetching trade history from Kraken...{Colors.RESET}")
            trades = await importer.fetch_kraken_trades(api_key, secret)
            
            if not trades:
                print(f"{Colors.WARNING}⚠️  No trades found{Colors.RESET}")
                return False
            
            print(f"{Colors.INFO}📋 Found {len(trades)} trades to import{Colors.RESET}")
            
            # Import trades
            print(f"{Colors.INFO}💾 Importing trades with accurate pricing...{Colors.RESET}")
            await importer.import_trades(trades)
            
            # Create positions with FIFO cost basis
            print(f"{Colors.INFO}📍 Creating positions with FIFO cost basis...{Colors.RESET}")
            await importer.create_positions_from_trades()
            
            print(f"{Colors.SUCCESS}✅ Trade history reloaded successfully!{Colors.RESET}")
            return True
            
        except Exception as e:
            print(f"{Colors.ERROR}❌ Failed to reload trade history: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            await importer.cleanup()
    
    def display_final_status(self):
        """Display final database status after reload."""
        print(f"\n{Colors.INFO}📊 Final Database Status:{Colors.RESET}")
        print("=" * 60)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # Get table counts
            tables_of_interest = ['trades', 'positions', 'transactions', 'balances']
            
            for table in tables_of_interest:
                try:
                    cursor.execute(f"SELECT COUNT(*) FROM {table};")
                    count = cursor.fetchone()[0]
                    print(f"  📋 {table}: {count} records")
                except sqlite3.OperationalError:
                    print(f"  ❌ {table}: table not found")
            
            # Show sample position data if exists
            try:
                cursor.execute("SELECT asset, quantity, entry_price FROM positions LIMIT 5;")
                positions = cursor.fetchall()
                
                if positions:
                    print(f"\n  📍 Sample Positions:")
                    for asset, qty, price in positions:
                        print(f"    • {asset}: {qty:.6f} @ ${price:.6f}")
            except:
                pass
                
        except Exception as e:
            print(f"  ❌ Failed to get status: {e}")
        finally:
            conn.close()

async def main():
    """Main purge and reload process."""
    print(f"{Colors.INFO}🔄 GodzillaBot Database Purge & Reload{Colors.RESET}")
    print("=" * 60)
    print(f"{Colors.WARNING}⚠️  This will DELETE ALL DATA and reload from Kraken{Colors.RESET}")
    
    # Confirm with user
    response = input("Continue? (yes/no): ").lower().strip()
    if response != 'yes':
        print("Operation cancelled.")
        return
    
    reloader = DatabasePurgeReloader()
    
    try:
        # Step 1: Purge database
        reloader.purge_database_tables()
        
        # Step 2: Verify purge
        if not reloader.verify_purge():
            print(f"{Colors.ERROR}❌ Purge verification failed - stopping{Colors.RESET}")
            return
        
        # Step 3: Reload trade history
        success = await reloader.reload_trade_history()
        
        if success:
            # Step 4: Display final status
            reloader.display_final_status()
            
            print(f"\n{Colors.SUCCESS}🎉 Database purge and reload completed successfully!{Colors.RESET}")
            print(f"{Colors.INFO}💡 Run 'python main.py query portfolio' to see updated P&L{Colors.RESET}")
        else:
            print(f"{Colors.ERROR}❌ Database reload failed{Colors.RESET}")
            
    except Exception as e:
        print(f"{Colors.ERROR}❌ Operation failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
