#!/usr/bin/env python3
"""
═══════════════════════════════════════════════════════════════════════════════
 GodzillaBot - Database Cleanup Utility
═══════════════════════════════════════════════════════════════════════════════

This script clears all trade and position data from the database to prepare for
a fresh import from Kraken.

USAGE:
------
Run this script BEFORE running import_trade_history.py if you want a completely
fresh import of all historical data.

WARNING:
--------
This will DELETE all existing trades and positions from your database.
Make sure you have a backup if needed!

WHAT IT DOES:
-------------
1. Deletes all records from the 'trades' table
2. Deletes all records from the 'positions' table
3. Leaves other data (balances, market data, etc.) intact

After running this, run import_trade_history.py to fetch fresh data from Kraken.
"""

import sys
import os
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from godzillabot.shared.constants import Colors

def clean_database():
    """Clean all trade and position data from the database."""
    
    print(f"\n{Colors.WARNING}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
    print(f"{Colors.WARNING}║              Database Cleanup Utility                        ║{Colors.RESET}")
    print(f"{Colors.WARNING}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
    
    print(f"{Colors.WARNING}WARNING:{Colors.RESET} This will DELETE all trades and positions from the database!")
    print(f"  └─ All trade history will be removed")
    print(f"  └─ All calculated positions will be removed")
    print(f"  └─ Other data (balances, market data) will remain intact")
    print("")
    
    response = input(f"{Colors.WARNING}Are you sure you want to continue? (type 'YES' to confirm): {Colors.RESET}")
    
    if response != 'YES':
        print(f"\n{Colors.INFO}[Cancelled] Database cleanup cancelled.{Colors.RESET}")
        print("  └─ No changes made to the database")
        return
    
    print("")
    print(f"{Colors.INFO}[Cleaning Database]{Colors.RESET}")
    
    try:
        import sqlite3
        
        db_path = Path(__file__).parent.parent / "data" / "godzillabot.db"
        
        if not db_path.exists():
            print(f"{Colors.ERROR}[Error] Database file not found: {db_path}{Colors.RESET}")
            return
        
        print(f"  └─ Database: {db_path}")
        
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        # Get counts before deletion
        cursor.execute("SELECT COUNT(*) FROM trades")
        trade_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM positions")
        position_count = cursor.fetchone()[0]
        
        print(f"  └─ Found {trade_count} trades")
        print(f"  └─ Found {position_count} positions")
        print("")
        
        # Delete all trades
        print(f"  └─ {Colors.WARNING}Deleting trades...{Colors.RESET}")
        cursor.execute("DELETE FROM trades")
        
        # Delete all positions
        print(f"  └─ {Colors.WARNING}Deleting positions...{Colors.RESET}")
        cursor.execute("DELETE FROM positions")
        
        conn.commit()
        conn.close()
        
        print("")
        print(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.SUCCESS}║              Database Cleaned Successfully!                  ║{Colors.RESET}")
        print(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print("")
        print(f"{Colors.INFO}[Summary]{Colors.RESET}")
        print(f"  └─ Deleted {trade_count} trades")
        print(f"  └─ Deleted {position_count} positions")
        print(f"  └─ Database is ready for fresh import")
        print("")
        print(f"{Colors.INFO}[Next Steps]{Colors.RESET}")
        print(f"  └─ Run: python scripts/import_trade_history.py")
        print(f"  └─ This will fetch complete history from Kraken")
        print("")
        
    except Exception as e:
        print(f"\n{Colors.ERROR}[Error] Database cleanup failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    clean_database()

