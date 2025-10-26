#!/usr/bin/env python3
"""
Complete Database Purge and Reload from Kraken Source of Truth

This script:
1. Backs up the current database
2. Purges all trading data
3. Fetches MAXIMUM historical data from Kraken using optimal pagination
4. Loads data as the permanent source of truth
5. Creates positions with accurate FIFO cost basis

Kraken API Research:
- TradesHistory endpoint returns max 50 trades per call
- Uses 'ofs' (offset) parameter for pagination
- Historical data available for ~90 days by default
- Can use 'start' and 'end' timestamps for specific ranges
- Rate limit: ~15 calls per second (tier 2)
"""

import asyncio
import sys
import os
import sqlite3
import shutil
import argparse
from pathlib import Path
from typing import List, Dict, Any
from datetime import datetime, timedelta

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors
from dotenv import load_dotenv

class ComprehensiveDatabaseReloader:
    """Comprehensive database purge and reload from Kraken source of truth."""
    
    def __init__(self):
        self.logger = StructuredLogger(__name__)
        self.db_path = "data/godzillabot.db"
        self.backup_path = None
        
    def create_backup(self):
        """Create timestamped backup of current database."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.backup_path = f"data/godzillabot_backup_{timestamp}.db"
        
        print(f"\n{Colors.INFO}[System] Creating backup...{Colors.RESET}")
        
        try:
            if os.path.exists(self.db_path):
                shutil.copy2(self.db_path, self.backup_path)
                file_size = os.path.getsize(self.backup_path) / 1024  # KB
                print(f"  [OK] Backup created: {self.backup_path} ({file_size:.1f} KB)")
                return True
            else:
                print(f"  ! No existing database found - skipping backup")
                return True
                
        except Exception as e:
            print(f"{Colors.ERROR}  [X] Backup failed: {e}{Colors.RESET}")
            return False
    
    def purge_all_data(self):
        """Purge all data from database while preserving schema."""
        print(f"\n{Colors.WARNING}[System] Purging all trading data...{Colors.RESET}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # Get all tables
            cursor.execute("""
                SELECT name FROM sqlite_master 
                WHERE type='table' AND name NOT IN ('sqlite_sequence')
            """)
            tables = [row[0] for row in cursor.fetchall()]
            
            # Disable foreign keys temporarily
            cursor.execute("PRAGMA foreign_keys = OFF")
            
            # Delete all data from each table
            for table in tables:
                cursor.execute(f"DELETE FROM {table}")
                count = cursor.rowcount
                print(f"  [OK] Cleared {table}: {count} rows deleted")
            
            # Reset auto-increment sequences
            cursor.execute("DELETE FROM sqlite_sequence")
            
            # Re-enable foreign keys
            cursor.execute("PRAGMA foreign_keys = ON")
            
            conn.commit()
            print(f"{Colors.SUCCESS}  [OK] All data purged successfully{Colors.RESET}")
            return True
            
        except Exception as e:
            conn.rollback()
            print(f"{Colors.ERROR}  [X] Purge failed: {e}{Colors.RESET}")
            return False
        finally:
            conn.close()
    
    def verify_empty(self):
        """Verify all tables are empty."""
        print(f"\n{Colors.INFO}[System] Verifying database is empty...{Colors.RESET}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            cursor.execute("""
                SELECT name FROM sqlite_master 
                WHERE type='table' AND name NOT IN ('sqlite_sequence')
            """)
            tables = [row[0] for row in cursor.fetchall()]
            
            total_rows = 0
            for table in tables:
                cursor.execute(f"SELECT COUNT(*) FROM {table}")
                count = cursor.fetchone()[0]
                if count > 0:
                    print(f"  [X] {table}: {count} rows remaining")
                    total_rows += count
            
            if total_rows == 0:
                print(f"{Colors.SUCCESS}  [OK] Database verified empty{Colors.RESET}")
                return True
            else:
                print(f"{Colors.ERROR}  [X] Database still has {total_rows} rows{Colors.RESET}")
                return False
                
        except Exception as e:
            print(f"{Colors.ERROR}  [X] Verification failed: {e}{Colors.RESET}")
            return False
        finally:
            conn.close()
    
    async def fetch_complete_kraken_history(self, api_key: str, api_secret: str) -> List[Dict[str, Any]]:
        """
        Fetch MAXIMUM trade history from Kraken using optimal pagination strategy.
        
        Strategy:
        1. Fetch all pairs individually with full pagination
        2. Use ofs (offset) parameter to get all pages
        3. Deduplicate across pairs
        4. Sort chronologically for FIFO calculations
        """
        from godzillabot.infrastructure.exchanges.kraken_adapter import managed_kraken_adapter
        
        print(f"\n{Colors.INFO}[System] Fetching complete trade history from Kraken...{Colors.RESET}")
        print(f"  Strategy: Comprehensive pagination with offset-based fetching")
        print(f"  Limit: Kraken API returns max 50 trades per call")
        print(f"  Coverage: All available historical data from API")
        
        all_trades = []
        
        async with managed_kraken_adapter(api_key, api_secret) as exchange:
            try:
                # Get all available markets
                print(f"\n{Colors.INFO}[Step 1/4] Loading markets from Kraken...{Colors.RESET}")
                markets = await exchange._exchange.load_markets()
                print(f"  [OK] Loaded {len(markets)} markets")
                
                # Priority pairs based on known holdings
                priority_pairs = [
                    'BTC/USD', 'ETH/USD', 'ADA/USD', 'ADA/BTC',
                    'LTC/USD', 'XRP/USD', 'MF/USD', 'LINK/USD'
                ]
                
                # Add any other pairs from markets
                all_pairs = list(set(priority_pairs + list(markets.keys())))
                
                print(f"\n{Colors.INFO}[Step 2/4] Scanning {len(all_pairs)} trading pairs for history...{Colors.RESET}")
                
                pairs_with_trades = 0
                total_fetched = 0
                pairs_scanned = 0
                
                for pair in all_pairs:
                    if pair not in markets:
                        continue
                    
                    pairs_scanned += 1
                    print(f"  [{pairs_scanned}/{len(all_pairs)}] Checking {pair}...", end=' ', flush=True)
                    
                    pair_trades = []
                    offset = 0
                    batch_size = 50
                    batch_count = 0
                    
                    while True:
                        try:
                            # Fetch batch with offset
                            batch = await exchange._exchange.fetch_my_trades(
                                symbol=pair,
                                since=None,  # From beginning
                                limit=batch_size,
                                params={'ofs': offset}
                            )
                            
                            if not batch:
                                break
                            
                            pair_trades.extend(batch)
                            batch_count += 1
                            offset += batch_size
                            
                            # Show progress for pairs with data
                            if batch_count == 1:
                                print(f"Fetching... (batch {batch_count}, {len(pair_trades)} trades)", end='', flush=True)
                            elif batch_count % 5 == 0:
                                print(f"\r  [{pairs_scanned}/{len(all_pairs)}] {pair}: batch {batch_count}, {len(pair_trades)} trades...", end='', flush=True)
                            
                            # Stop if we got fewer than batch_size (no more data)
                            if len(batch) < batch_size:
                                break
                            
                            # Safety limit: max 10,000 trades per pair
                            if offset >= 10000:
                                print(f" [LIMIT REACHED]", end='', flush=True)
                                break
                                
                        except Exception as e:
                            # Some pairs may not have trades or may error
                            if offset == 0:  # No trades at all for this pair
                                break
                            else:
                                print(f" [ERROR at offset {offset}]", end='', flush=True)
                                self.logger.warning(f"Error fetching {pair} at offset {offset}: {e}")
                                break
                    
                    if pair_trades:
                        # Deduplicate before adding
                        existing_ids = {t.get('id') for t in all_trades}
                        new_trades = [t for t in pair_trades if t.get('id') not in existing_ids]
                        all_trades.extend(new_trades)
                        
                        pairs_with_trades += 1
                        total_fetched += len(new_trades)
                        
                        print(f"\r  [{pairs_scanned}/{len(all_pairs)}] {pair}: {len(pair_trades)} trades ({len(new_trades)} new)")
                    else:
                        print(f"No trades")
                
                print(f"\n{Colors.SUCCESS}  [OK] Scanned {pairs_scanned} pairs, found trades in {pairs_with_trades} pairs{Colors.RESET}")
                
                # Final deduplication
                print(f"\n{Colors.INFO}[Step 3/4] Deduplicating trades...{Colors.RESET}")
                unique_trades = {}
                for trade in all_trades:
                    trade_id = trade.get('id')
                    if trade_id and trade_id not in unique_trades:
                        unique_trades[trade_id] = trade
                
                final_trades = list(unique_trades.values())
                print(f"  [OK] {len(all_trades)} total -> {len(final_trades)} unique")
                
                # Sort chronologically (oldest first)
                print(f"\n{Colors.INFO}[Step 4/4] Sorting trades chronologically...{Colors.RESET}")
                final_trades.sort(key=lambda t: t.get('timestamp', 0))
                print(f"  [OK] Sorted {len(final_trades)} trades")
                
                print(f"\n{Colors.SUCCESS}[System] Trade History Summary:{Colors.RESET}")
                print(f"  - Total unique trades: {len(final_trades)}")
                print(f"  - Pairs with trades: {pairs_with_trades}")
                print(f"  - Date range: {self._get_date_range(final_trades)}")
                
                # Show breakdown by symbol
                symbol_counts = {}
                for trade in final_trades:
                    symbol = trade.get('symbol', 'UNKNOWN')
                    symbol_counts[symbol] = symbol_counts.get(symbol, 0) + 1
                
                print(f"\n  Breakdown by pair:")
                for symbol, count in sorted(symbol_counts.items(), key=lambda x: x[1], reverse=True):
                    print(f"    - {symbol}: {count} trades")
                
                return final_trades
                
            except Exception as e:
                print(f"{Colors.ERROR}  [X] Failed to fetch history: {e}{Colors.RESET}")
                import traceback
                traceback.print_exc()
                return []
    
    def _get_date_range(self, trades: List[Dict]) -> str:
        """Get date range of trades."""
        if not trades:
            return "No trades"
        
        timestamps = [t.get('timestamp', 0) for t in trades if t.get('timestamp')]
        if not timestamps:
            return "Unknown"
        
        oldest = datetime.fromtimestamp(min(timestamps) / 1000)
        newest = datetime.fromtimestamp(max(timestamps) / 1000)
        
        return f"{oldest.strftime('%Y-%m-%d')} to {newest.strftime('%Y-%m-%d')}"
    
    async def load_trades_to_database(self, trades: List[Dict[str, Any]]):
        """Load trades into database with proper conversion."""
        from scripts.import_trade_history import TradeHistoryImporter
        
        print(f"\n{Colors.INFO}[System] Loading {len(trades)} trades into database...{Colors.RESET}")
        
        importer = TradeHistoryImporter()
        
        try:
            print(f"  [1/3] Initializing importer...")
            await importer.initialize()
            print(f"  [OK] Importer ready")
            
            # Import trades
            print(f"  [2/3] Importing trades...")
            await importer.import_trades(trades)
            print(f"  [OK] Trades imported")
            
            # Create positions with FIFO cost basis
            print(f"\n{Colors.INFO}[System] Creating positions with FIFO cost basis...{Colors.RESET}")
            print(f"  [3/3] Calculating FIFO cost basis...")
            await importer.create_positions_from_trades()
            print(f"  [OK] Positions created")
            
            # Verify data consistency
            print(f"\n{Colors.INFO}[System] Verifying data consistency...{Colors.RESET}")
            await importer.verify_data_consistency()
            
            return True
            
        except Exception as e:
            print(f"{Colors.ERROR}  [X] Failed to load trades: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            await importer.cleanup()
    
    def display_final_summary(self):
        """Display comprehensive summary of loaded data."""
        print(f"\n{Colors.INFO}=" * 70 + f"{Colors.RESET}")
        print(f"{Colors.INFO}                    FINAL DATABASE SUMMARY                            {Colors.RESET}")
        print(f"{Colors.INFO}=" * 70 + f"{Colors.RESET}")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            # Trades summary
            cursor.execute("SELECT COUNT(*), MIN(executed_at), MAX(executed_at) FROM trades")
            trade_count, oldest, newest = cursor.fetchone()
            
            print(f"\n{Colors.SUCCESS}[Trades]{Colors.RESET}")
            print(f"  Total trades: {trade_count}")
            if oldest and newest:
                print(f"  Date range: {oldest[:10]} to {newest[:10]}")
            
            # Trades by pair
            cursor.execute("""
                SELECT pair_base || '/' || pair_quote as pair, side, COUNT(*) as count
                FROM trades
                GROUP BY pair, side
                ORDER BY count DESC
                LIMIT 10
            """)
            
            print(f"\n  Top pairs:")
            for pair, side, count in cursor.fetchall():
                print(f"    - {pair} {side}: {count} trades")
            
            # Positions summary
            cursor.execute("SELECT COUNT(*) FROM positions WHERE is_closed = 0")
            position_count = cursor.fetchone()[0]
            
            print(f"\n{Colors.SUCCESS}[Positions]{Colors.RESET}")
            print(f"  Open positions: {position_count}")
            
            cursor.execute("""
                SELECT asset, quantity, entry_price 
                FROM positions 
                WHERE is_closed = 0
                ORDER BY quantity * entry_price DESC
            """)
            
            for asset, qty, price in cursor.fetchall():
                value = qty * price
                print(f"    - {asset}: {qty:.6f} @ ${price:.6f} (${value:,.2f})")
            
            # Database file size
            db_size = os.path.getsize(self.db_path) / 1024  # KB
            print(f"\n{Colors.INFO}[Database]{Colors.RESET}")
            print(f"  File size: {db_size:.1f} KB")
            print(f"  Location: {self.db_path}")
            
            if self.backup_path:
                print(f"  Backup: {self.backup_path}")
            
        except Exception as e:
            print(f"{Colors.ERROR}  [X] Failed to generate summary: {e}{Colors.RESET}")
        finally:
            conn.close()

async def main():
    """Main purge and reload process."""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description='Purge and reload database from Kraken')
    parser.add_argument('--yes', '-y', action='store_true', 
                       help='Skip confirmation prompt and proceed automatically')
    args = parser.parse_args()
    
    print(f"{Colors.INFO}=" * 70 + f"{Colors.RESET}")
    print(f"{Colors.INFO}         GodzillaBot Complete Database Purge & Reload                {Colors.RESET}")
    print(f"{Colors.INFO}=" * 70 + f"{Colors.RESET}")
    
    print(f"\n{Colors.WARNING}WARNING: This will:{Colors.RESET}")
    print(f"  - Backup current database")
    print(f"  - DELETE ALL trading data")
    print(f"  - Fetch MAXIMUM history from Kraken API")
    print(f"  - Load as permanent source of truth")
    print(f"  - Create positions with FIFO cost basis")
    
    # Confirm (skip if --yes flag provided)
    if not args.yes:
        print(f"\n{Colors.WARNING}Type 'PURGE AND RELOAD' to continue:{Colors.RESET}")
        try:
            response = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{Colors.INFO}Operation cancelled.{Colors.RESET}")
            return
        
        if response != "PURGE AND RELOAD":
            print(f"\n{Colors.INFO}Operation cancelled.{Colors.RESET}")
            return
    else:
        print(f"\n{Colors.SUCCESS}Auto-confirmed with --yes flag{Colors.RESET}")
    
    # Load environment variables
    load_dotenv()
    api_key = os.getenv('KRAKEN_API_KEY')
    api_secret = os.getenv('KRAKEN_SECRET_KEY')
    
    if not api_key or not api_secret:
        print(f"\n{Colors.ERROR}[X] Kraken API credentials not found{Colors.RESET}")
        print(f"  Please set KRAKEN_API_KEY and KRAKEN_SECRET_KEY in .env file")
        return
    
    reloader = ComprehensiveDatabaseReloader()
    
    try:
        # Step 1: Create backup
        if not reloader.create_backup():
            print(f"\n{Colors.ERROR}[X] Backup failed - stopping for safety{Colors.RESET}")
            return
        
        # Step 2: Purge all data
        if not reloader.purge_all_data():
            print(f"\n{Colors.ERROR}[X] Purge failed - stopping{Colors.RESET}")
            return
        
        # Step 3: Verify empty
        if not reloader.verify_empty():
            print(f"\n{Colors.ERROR}[X] Verification failed - database not empty{Colors.RESET}")
            return
        
        # Step 4: Fetch complete history from Kraken
        trades = await reloader.fetch_complete_kraken_history(api_key, api_secret)
        
        if not trades:
            print(f"\n{Colors.ERROR}[X] No trades fetched from Kraken{Colors.RESET}")
            return
        
        # Step 5: Load into database
        if not await reloader.load_trades_to_database(trades):
            print(f"\n{Colors.ERROR}[X] Failed to load trades into database{Colors.RESET}")
            return
        
        # Step 6: Display final summary
        reloader.display_final_summary()
        
        print(f"\n{Colors.SUCCESS}=" * 70 + f"{Colors.RESET}")
        print(f"{Colors.SUCCESS}                     SUCCESS - DATABASE RELOADED                      {Colors.RESET}")
        print(f"{Colors.SUCCESS}=" * 70 + f"{Colors.RESET}")
        
        print(f"\n{Colors.INFO}Next steps:{Colors.RESET}")
        print(f"  1. Run: python main.py")
        print(f"  2. Select 'Portfolio Status' to verify cost basis")
        print(f"  3. Verify BTC confidence is now >90%")
        print(f"  4. Trading cycle should be unblocked")
        
    except KeyboardInterrupt:
        print(f"\n\n{Colors.WARNING}Operation cancelled by user{Colors.RESET}")
    except Exception as e:
        print(f"\n{Colors.ERROR}[X] Operation failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())

