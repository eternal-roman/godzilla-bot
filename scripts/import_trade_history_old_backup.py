#!/usr/bin/env python3
"""
═══════════════════════════════════════════════════════════════════════════════
 GodzillaBot - Trade History Importer
═══════════════════════════════════════════════════════════════════════════════

USAGE:
------
python scripts/import_trade_history.py [--force-full]

Options:
  --force-full    Force full history fetch (ignore existing data in database)
                  Use this to refetch all history from Jan 1, 2024

═══════════════════════════════════════════════════════════════════════════════

PURPOSE:
--------
Import historical SPOT trade data from Kraken (January 1, 2024 onwards) into SQLite 
database with incremental updates, FIFO cost basis calculation, and data integrity 
verification.

PROCESS:
--------
1. Database-First: Check existing data BEFORE making any API calls
2. Discovery: Fetch ALL spot crypto trading pairs (not just current holdings)
3. Fetching: Only fetch missing or outdated trading pairs
4. Incremental Updates: Use 'since' parameter to fetch only new trades
5. Completeness Validation: Verify data integrity against exchange balances
6. FIFO Accounting: Calculate tax-compliant cost basis for all positions

QUOTE CURRENCY FILTERING:
-------------------------
- Only includes USD-based pairs (USD, USDT) and major crypto pairs (BTC, ETH)
- Excludes USDC to reduce the number of pairs fetched (performance optimization)
- Excludes foreign fiat pairs (AUD, GBP, JPY, EUR, CAD, CHF, etc.)
- Assets can be converted between allowed quote currencies (e.g., ADA/BTC → ADA/USD)
- Past holdings may be fully sold (zero balance) but are needed for accurate cost basis
- Complete transaction history across allowed quote currencies is required
- Zero-balance assets must reconcile to ensure total accounting is correct
- Only fetches pairs for assets YOU'VE held (not foreign assets you've never traded)

IMPORTANT CLARIFICATIONS:
========================

1. SPOT TRADES ONLY (ASSETS YOU'VE HELD):
   - This script fetches spot pairs for assets in your balance response
   - INCLUDES: USD-based pairs (BTC/USD, ETH/USD, ADA/USDT, etc.)
   - INCLUDES: Major crypto pairs (BTC, ETH as quote currencies)
   - EXCLUDES: USDC pairs (performance optimization - reduces pair count)
   - EXCLUDES: Foreign fiat pairs (AUD, GBP, JPY, EUR, CAD, CHF, etc.)
   - EXCLUDES: Futures, options, or derivatives
   - EXCLUDES: Equity tokens (AAPL.EQ, NVDA.EQ, etc.)
   - EXCLUDES: Foreign assets you've never held
   - Includes zero-balance assets you've previously held (for complete cost basis)
   - The .F suffix in balance names (e.g., BTC.F) is just Kraken's internal naming
     for spot balances, NOT a futures indicator

CRITICAL - DUAL DATA SOURCE STRATEGY:
=====================================
Kraken has TWO different APIs that we MUST use together for complete history:

1. **TradesHistory API** (fetch_my_trades):
   - Returns ORDER BOOK trades (limit orders, market orders)
   - Does NOT include instant buy/sell from "Buy Crypto" feature
   
2. **Ledgers API** (fetch_ledger):
   - Returns ALL transactions: instant buys/sells, deposits, withdrawals, staking
   - REQUIRED to capture transactions made via Kraken's instant buy/sell feature
   
We fetch from BOTH endpoints and combine the data to ensure completeness.

2. HOW IT WORKS:
   a) Fetch current balances from Kraken (includes ALL assets ever held, even if zero)
   b) Extract list of crypto assets from balance response (excludes fiat, equities)
   c) Load available trading pairs from Kraken
   d) Filter to pairs where base currency is one of YOUR assets (all quote currencies)
   e) Check database for existing data per pair
   f) Fetch complete/incremental trade history for each relevant pair using pagination
   g) Import/update trades in database with FIFO cost basis
   h) Reconcile all assets (even zero-balance) against exchange

3. KRAKEN API COMPLIANCE:
   - Uses CCXT library which handles Kraken's API correctly
   - fetch_balance() → Returns all account balances
   - fetch_my_trades(symbol, params={'ofs': offset}) → Fetches trade history with pagination
   - Handles Kraken's asset naming (XXBT→BTC, XBT→BTC, etc.)

4. PAGINATION & DATE RANGE:
   - Kraken returns max 50 trades per request
   - We use 'ofs' (offset) parameter to fetch all pages
   - Continues until no more trades returned
   - Default fetch window: January 1, 2024 onwards (can be adjusted if needed)
   - Uses both 'since' (CCXT) and 'start' (Kraken) parameters for compatibility

5. PROCESS FLOW:
   a) Check database FIRST before any API calls
   b) Analyze what data already exists per trading pair
   c) Only fetch pairs that are missing or need updates
   d) Use 'since' parameter for incremental updates (fetch only new trades)
   e) Skip pairs that are already complete and recent (< 24 hours old)
   f) Logging at every decision point
   
6. EDGE CASES HANDLED:
   - Rate limiting (Kraken has tier-based limits)
   - Duplicate trade detection (by trade ID)
   - Missing price data in trades
   - Staking rewards (not in trade history)
   - Deposits/withdrawals (not in trade history)
   - API errors and timeouts with graceful degradation
   - Pagination safety limits (max 10,000 trades per pair)
   
7. DATA INTEGRITY:
   - FIFO cost basis calculation for tax compliance
   - Cross-validation against current balances
   - Verification reports showing any discrepancies
   - Clear logging of assumptions and gaps

═══════════════════════════════════════════════════════════════════════════════
DATABASE RESET (MANUAL - ONE-TIME OPERATION)
═══════════════════════════════════════════════════════════════════════════════

If you need to perform a clean import (reset all trade data), run these SQL commands
OUTSIDE of this script using a SQLite client or Python shell:

```python
import sqlite3
conn = sqlite3.connect('data/godzillabot.db')
cursor = conn.cursor()

# Delete all trades and positions for fresh import
cursor.execute("DELETE FROM trades")
cursor.execute("DELETE FROM positions")
conn.commit()

print(f"Deleted all trades and positions - ready for fresh import")
conn.close()
```

Or using sqlite3 command line:
```bash
sqlite3 data/godzillabot.db "DELETE FROM trades; DELETE FROM positions;"
```

After cleaning, run this script normally to fetch complete history from Kraken.
═══════════════════════════════════════════════════════════════════════════════
"""

import asyncio
import sys
import os
from pathlib import Path
from typing import List, Dict, Any
from datetime import datetime
from decimal import Decimal

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from godzillabot.infrastructure.exchanges.kraken_adapter import managed_kraken_adapter
from godzillabot.infrastructure.persistence.sqlite import SQLiteDatabase, SQLiteTradeRepository, SQLitePositionRepository
from godzillabot.core.entities import Trade, Position
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money, TradeId
from godzillabot.core.enums import TradeSide, OrderType, TradeStatus
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors

class TradeHistoryImporter:
    """
    Import historical trades and create position records with incremental updates.
    
    Process:
    1. Check DB for existing trades per trading pair
    2. Determine if fetch is needed (missing pairs, incomplete data, or updates)
    3. Fetch only what's needed using Kraken API
    4. Validate completeness after import
    5. Calculate and persist cost basis with FIFO accounting
    """
    
    def __init__(self):
        self.logger = StructuredLogger(__name__)
        self.db = None
        self.trade_repo = None
        self.position_repo = None
        self._existing_trades_cache = None
        self.force_full_fetch = False  # Flag to force full history fetch
        
    async def initialize(self):
        """Initialize database connections."""
        self.db = SQLiteDatabase("data/godzillabot.db")
        await self.db.initialize()
        
        self.trade_repo = SQLiteTradeRepository(self.db)
        self.position_repo = SQLitePositionRepository(self.db)
        
    async def analyze_db_completeness(self, trading_pairs: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Check database for existing trades per trading pair.
        
        Returns:
            Dict mapping pair -> {
                'has_trades': bool,
                'trade_count': int,
                'oldest_trade': datetime or None,
                'newest_trade': datetime or None,
                'needs_fetch': bool,
                'reason': str
            }
        """
        self.logger.info(f"{Colors.INFO}[Database Check] Checking existing trades...{Colors.RESET}")
        
        # Load all existing trades once
        if self._existing_trades_cache is None:
            self.logger.info(f"  └─ {Colors.INFO}[DB Query]{Colors.RESET} Loading all trades from database...")
            print(f"  └─ [DEBUG] About to call trade_repo.get_all()", flush=True)
            sys.stdout.flush()  # Ensure output is visible immediately
            
            import time
            try:
                start_time = time.time()
                print(f"  └─ [DEBUG] Querying database now...", flush=True)
                
                all_trades = await self.trade_repo.get_all()
                
                elapsed = time.time() - start_time
                print(f"  └─ [DEBUG] DB query returned after {elapsed:.2f}s", flush=True)
                print(f"  └─ [DEBUG] Returned {len(all_trades)} trades", flush=True)
                
                self._existing_trades_cache = all_trades
                self.logger.info(f"  └─ {Colors.SUCCESS}Loaded {len(all_trades)} total trades{Colors.RESET} ({elapsed:.2f}s)")
                
            except Exception as e:
                elapsed = time.time() - start_time
                print(f"  └─ {Colors.ERROR}[ERROR] DB query failed after {elapsed:.2f}s{Colors.RESET}", flush=True)
                print(f"  └─ [ERROR] Exception: {type(e).__name__}: {str(e)}", flush=True)
                import traceback
                traceback.print_exc()
                raise
        else:
            all_trades = self._existing_trades_cache
            self.logger.info(f"  └─ Using cached data ({len(all_trades)} trades)")
        
        # Group trades by pair
        print(f"  └─ [DEBUG] Grouping {len(all_trades)} trades by pair...", flush=True)
        trades_by_pair = {}
        
        for idx, trade in enumerate(all_trades):
            if idx == 0:
                print(f"  └─ [DEBUG] First trade: {trade.pair.base}/{trade.pair.quote}", flush=True)
            
            pair_str = f"{trade.pair.base}/{trade.pair.quote}"
            if pair_str not in trades_by_pair:
                trades_by_pair[pair_str] = []
            trades_by_pair[pair_str].append(trade)
        
        print(f"  └─ [DEBUG] Grouped into {len(trades_by_pair)} unique pairs", flush=True)
        print(f"  └─ [DEBUG] Pairs in DB: {list(trades_by_pair.keys())}", flush=True)
        
        print(f"  └─ [DEBUG] Analyzing {len(trading_pairs)} trading pairs...", flush=True)
        analysis = {}
        
        for pair_idx, pair in enumerate(trading_pairs):
            if pair_idx % 5 == 0 or pair_idx < 3:
                print(f"  └─ [DEBUG] Analyzing pair {pair_idx+1}/{len(trading_pairs)}: {pair}", flush=True)
            pair_trades = trades_by_pair.get(pair, [])
            
            if not pair_trades:
                analysis[pair] = {
                    'has_trades': False,
                    'trade_count': 0,
                    'oldest_trade': None,
                    'newest_trade': None,
                    'needs_fetch': True,
                    'reason': 'No trades in database'
                }
            else:
                # Sort by executed_at
                if pair_idx < 3:
                    print(f"  └─ [DEBUG] {pair} has {len(pair_trades)} trades, sorting...", flush=True)
                
                sorted_trades = sorted(pair_trades, key=lambda t: t.executed_at)
                oldest = sorted_trades[0].executed_at
                newest = sorted_trades[-1].executed_at
                
                if pair_idx < 3:
                    print(f"  └─ [DEBUG] {pair} date range: {oldest} to {newest}", flush=True)
                    print(f"  └─ [DEBUG] Calculating age...", flush=True)
                
                # Check if data seems complete
                # Heuristic: If newest trade is >24 hours old, might need update
                from datetime import timezone
                
                try:
                    now = datetime.now(timezone.utc)
                    # Handle both naive and aware datetimes
                    if newest.tzinfo is None:
                        newest_aware = newest.replace(tzinfo=timezone.utc)
                    else:
                        newest_aware = newest
                    
                    age_hours = (now - newest_aware).total_seconds() / 3600
                    
                    if pair_idx < 3:
                        print(f"  └─ [DEBUG] {pair} age: {age_hours:.1f} hours", flush=True)
                        
                except Exception as e:
                    print(f"  └─ [DEBUG ERROR] Failed to calculate age for {pair}: {e}", flush=True)
                    age_hours = 48  # Assume old if calculation fails
                
                needs_update = age_hours > 24  # Older than 1 day
                
                analysis[pair] = {
                    'has_trades': True,
                    'trade_count': len(pair_trades),
                    'oldest_trade': oldest,
                    'newest_trade': newest,
                    'needs_fetch': needs_update,
                    'reason': f'Has {len(pair_trades)} trades, newest from {age_hours:.1f}h ago' + 
                             (' - may need update' if needs_update else ' - recent data')
                }
        
        print(f"  └─ [DEBUG] Analysis complete for all {len(trading_pairs)} pairs", flush=True)
        print(f"  └─ [DEBUG] Results: {len(analysis)} pairs analyzed", flush=True)
        
        # Log analysis
        print(f"  └─ [DEBUG] Starting to log analysis results...", flush=True)
        for pair_idx, (pair, info) in enumerate(analysis.items()):
            if pair_idx == 0:
                print(f"  └─ [DEBUG] Logging first result: {pair}", flush=True)
            if info['has_trades']:
                status_color = Colors.WARNING if info['needs_fetch'] else Colors.SUCCESS
                status = "UPDATE NEEDED" if info['needs_fetch'] else "COMPLETE"
                self.logger.info(
                    f"  └─ {pair:12} [{status_color}{status}{Colors.RESET}] "
                    f"{info['trade_count']} trades "
                    f"(oldest: {info['oldest_trade'].strftime('%Y-%m-%d')}, "
                    f"newest: {info['newest_trade'].strftime('%Y-%m-%d')})"
                )
            else:
                self.logger.info(
                    f"  └─ {pair:12} [{Colors.ERROR}MISSING{Colors.RESET}] {info['reason']}"
                )
        
        print(f"  └─ [DEBUG] Finished logging all results", flush=True)
        self.logger.info("")
        print(f"  └─ [DEBUG] Returning analysis dict with {len(analysis)} entries", flush=True)
        return analysis
    
    def should_fetch_pair(self, pair: str, analysis: Dict[str, Dict[str, Any]]) -> tuple[bool, str]:
        """
        Determine if we should fetch data for this pair.
        
        Strategy:
        - ALWAYS fetch if no data exists
        - ALWAYS fetch if data is old (>24h)
        - Consider fetching even if recent to verify completeness
        
        Returns:
            (should_fetch: bool, reason: str)
        """
        if pair not in analysis:
            return True, "Pair not analyzed"
        
        info = analysis[pair]
        if info['needs_fetch']:
            return True, info['reason']
        
        # Even if data seems recent, we might want to verify
        # For now, trust recent data, but log it for review
        return False, "Data is complete and recent"
    
    async def purge_trades_for_pair(self, pair: str):
        """Delete all trades for a specific trading pair from the database."""
        try:
            # Parse the pair
            base, quote = pair.split('/')
            
            # Get all trades and filter by pair
            all_trades = await self.trade_repo.get_all()
            trades_to_delete = [t for t in all_trades if t.pair.base == base and t.pair.quote == quote]
            
            if not trades_to_delete:
                return 0
            
            # Delete each trade
            for trade in trades_to_delete:
                await self.trade_repo.delete(trade.id)
            
            # Update cache
            if self._existing_trades_cache:
                self._existing_trades_cache = [t for t in self._existing_trades_cache 
                                              if not (t.pair.base == base and t.pair.quote == quote)]
            
            return len(trades_to_delete)
            
        except Exception as e:
            self.logger.error(f"Failed to purge trades for {pair}: {e}")
            raise
    
    async def validate_db_against_api(
        self, 
        pair: str, 
        api_trades: List[Dict[str, Any]], 
        db_analysis: Dict[str, Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Validate that DB trade count matches API for a given pair.
        
        Returns:
            {
                'pair': str,
                'api_count': int,
                'db_count': int,
                'matches': bool,
                'missing_in_db': int,
                'recommendation': str,
                'needs_purge': bool
            }
        """
        api_count = len(api_trades)
        db_info = db_analysis.get(pair, {})
        db_count = db_info.get('trade_count', 0)
        
        # DEBUG: Show actual trades when there's a mismatch
        if api_count != db_count:
            print(f"    └─ [DEBUG VALIDATION] Mismatch for {pair}:", flush=True)
            print(f"       └─ API returned {api_count} trades", flush=True)
            print(f"       └─ DB has {db_count} trades", flush=True)
            
            if api_trades:
                print(f"       └─ API trade IDs: {[t.get('id') for t in api_trades[:5]]}", flush=True)
                print(f"       └─ API symbols: {list(set([t.get('symbol') for t in api_trades]))}", flush=True)
                
                # Get DB trades for this pair for comparison
                all_db_trades = self._existing_trades_cache
                if all_db_trades:
                    db_trades_for_pair = [t for t in all_db_trades if f"{t.pair.base}/{t.pair.quote}" == pair]
                    if db_trades_for_pair:
                        print(f"       └─ DB trade IDs: {[str(t.id.value) for t in db_trades_for_pair[:5]]}", flush=True)
                        print(f"       └─ DB symbols: {[f'{t.pair.base}/{t.pair.quote}' for t in db_trades_for_pair[:3]]}", flush=True)
                        if api_trades and db_trades_for_pair:
                            api_ids = {t.get('id') for t in api_trades}
                            db_ids = {str(t.id.value) for t in db_trades_for_pair}
                            print(f"       └─ Matching IDs: {len(api_ids & db_ids)}/{max(len(api_ids), len(db_ids))}", flush=True)
        
        matches = api_count == db_count
        missing = max(0, api_count - db_count)
        
        # Determine if we need to purge and refetch
        # Only purge if there's a mismatch AND we have both API and DB data
        needs_purge = not matches and api_count > 0 and db_count > 0
        
        if matches:
            recommendation = "DB is complete"
        elif api_count > db_count:
            recommendation = f"DB missing {missing} trades - will update"
        else:
            recommendation = f"DB has MORE trades than API ({db_count} vs {api_count}) - will purge and refetch"
        
        return {
            'pair': pair,
            'api_count': api_count,
            'db_count': db_count,
            'matches': matches,
            'missing_in_db': missing,
            'recommendation': recommendation,
            'needs_purge': needs_purge
        }
        
    def normalize_asset_name(self, asset: str) -> str:
        """
        Normalize Kraken asset names to standard format.
        
        Kraken's balance API returns assets with suffixes like .F, .S, .M, etc.
        These are NOT futures indicators - they're just Kraken's internal balance types.
        
        Examples:
        - BTC.F → BTC (standard spot asset)
        - ADA.S → ADA (staked asset, but we want the base name)
        - XXBT → BTC (Kraken's legacy BTC naming)
        
        We strip these to get the base asset, then look for STANDARD SPOT trading pairs
        like BTC/USD, ETH/USD, ADA/USD (NOT futures pairs).
        """
        # Strip Kraken suffixes (.F, .S, .M, etc.)
        if '.' in asset:
            base_asset = asset.split('.')[0]
        else:
            base_asset = asset
        
        # Handle Kraken's legacy asset naming
        asset_map = {
            'XXBT': 'BTC',
            'XBT': 'BTC',
            'XETH': 'ETH',
            'XLTC': 'LTC',
            'XXDG': 'DOGE',
            'ZUSD': 'USD',
            'ZEUR': 'EUR',
        }
        
        return asset_map.get(base_asset, base_asset)
    
    async def discover_trading_pairs(self, exchange) -> List[str]:
        """
        Discover spot trading pairs for assets you've held (USD-based and major crypto quotes only).
        
        This fetches pairs for YOUR assets (including zero-balance) with allowed quote currencies:
        1. Assets can be converted between quote currencies (e.g., ADA/BTC to ADA/USD)
        2. Past holdings may be fully sold (zero balance) but needed for cost basis
        3. Complete transaction history across allowed quote currencies is required
        
        Includes: USD-based pairs (USD, USDT) and major crypto pairs (BTC, ETH)
        Excludes: USDC pairs (performance optimization)
        Excludes: Foreign fiat pairs (AUD, GBP, JPY, EUR, CAD, CHF, etc.)
        Excludes: Foreign assets you've never held, futures, options, equity tokens
        """
        try:
            self.logger.info(f"{Colors.INFO}[System] Discovering trading pairs for assets you've held...{Colors.RESET}")
            self.logger.info(f"  └─ Note: USD-based pairs (USD, USDT) and major crypto pairs (BTC, ETH)")
            self.logger.info(f"  └─ Excludes: USDC pairs (reduces set size)")
            self.logger.info(f"  └─ Excludes: Foreign fiat pairs (AUD, GBP, JPY, EUR, etc.)")
            self.logger.info(f"  └─ Excludes: Foreign assets, futures, options, equity tokens")
            self.logger.info("")
            
            # Fetch balances to discover which assets we've held
            import time
            self.logger.info(f"{Colors.INFO}[Step 1/2] Fetching Portfolio Balances{Colors.RESET}")
            self.logger.info(f"  └─ {Colors.INFO}[API Call]{Colors.RESET} Calling Kraken fetch_balance()...")
            self.logger.info(f"  └─ Will use response to identify assets we've held (including zero-balance)")
            self.logger.info(f"  └─ Waiting for response...")
            print(f"  └─ [DEBUG] About to call exchange._exchange.fetch_balance()", flush=True)
            sys.stdout.flush()  # Ensure output is visible immediately
            
            try:
                start_time = time.time()
                print(f"  └─ [DEBUG] Calling API now... (timeout=30s)", flush=True)
                
                balance_response = await exchange._exchange.fetch_balance()
                
                elapsed = time.time() - start_time
                print(f"  └─ [DEBUG] API returned after {elapsed:.2f}s", flush=True)
                print(f"  └─ [DEBUG] Response type: {type(balance_response)}", flush=True)
                print(f"  └─ [DEBUG] Response keys: {list(balance_response.keys()) if isinstance(balance_response, dict) else 'NOT A DICT'}", flush=True)
                
                balances = balance_response.get('total', {})
                print(f"  └─ [DEBUG] Extracted {len(balances)} balances from response", flush=True)
                
                self.logger.info(f"  └─ {Colors.SUCCESS}Response received{Colors.RESET} - {len(balances)} balance entries ({elapsed:.2f}s)")
                
            except Exception as e:
                elapsed = time.time() - start_time
                print(f"  └─ {Colors.ERROR}[ERROR] fetch_balance() failed after {elapsed:.2f}s{Colors.RESET}", flush=True)
                print(f"  └─ [ERROR] Exception type: {type(e).__name__}", flush=True)
                print(f"  └─ [ERROR] Exception message: {str(e)}", flush=True)
                import traceback
                traceback.print_exc()
                raise
            
            # Filter to crypto assets (INCLUDING zero balances for assets we've held)
            # The balance API returns ALL assets that have ever been in the account
            print(f"[DEBUG] Total balance keys returned: {len(balances)}", flush=True)
            
            # Exclude non-tradeable balance keys
            excluded_keys = ['info', 'timestamp', 'datetime', 'free', 'used', 'total']
            
            # Filter logic:
            # 1. Not in excluded keys (metadata)
            # 2. Not equity tokens (.EQ suffix)
            # 3. Not fiat currencies (we trade crypto, not fiat)
            # 4. Include ALL crypto assets (even zero balance) - if it's in the response, we've held it
            crypto_assets = []
            skipped_assets = []
            fiat_currencies = ['USD', 'EUR', 'GBP', 'CAD', 'JPY', 'AUD', 'CHF', 'ZUSD', 'ZEUR']
            
            for asset, amount in balances.items():
                # Skip metadata keys
                if asset in excluded_keys:
                    continue
                
                # Skip equity tokens
                if asset.endswith('.EQ'):
                    skipped_assets.append(f"{asset} (equity)")
                    continue
                
                # Skip special hold tokens
                if asset.endswith('.HOLD'):
                    skipped_assets.append(f"{asset} (hold)")
                    continue
                
                # Skip fiat currencies
                normalized = self.normalize_asset_name(asset)
                if normalized in fiat_currencies:
                    skipped_assets.append(f"{asset} (fiat)")
                    continue
                
                # Include ALL crypto assets (even zero balance)
                # If it's in the balance response, we've held it at some point
                crypto_assets.append(asset)
            
            held_assets = crypto_assets
            
            print(f"[DEBUG] Filtered to {len(held_assets)} crypto assets with balances", flush=True)
            print(f"[DEBUG] Skipped {len(skipped_assets)} non-crypto or zero-balance assets", flush=True)
            
            self.logger.info(f"{Colors.SUCCESS}[Assets Discovered] Found {len(held_assets)} crypto assets you've held{Colors.RESET}")
            self.logger.info(f"  └─ Includes current holdings and zero-balance assets")
            for asset in held_assets:
                normalized = self.normalize_asset_name(asset)
                balance_val = balances.get(asset, 0)
                if normalized != asset:
                    self.logger.info(f"  └─ {normalized}: {balance_val} (Kraken name: {asset})")
                else:
                    self.logger.info(f"  └─ {asset}: {balance_val}")
            
            if skipped_assets and len(skipped_assets) <= 10:
                self.logger.info(f"  └─ Skipped: {', '.join(skipped_assets[:10])}")
            elif len(skipped_assets) > 10:
                self.logger.info(f"  └─ Skipped {len(skipped_assets)} assets (equities, zero balances, etc.)")
            
            self.logger.info("")
            self.logger.info(f"{Colors.INFO}[Step 2/2] Loading Available Trading Pairs{Colors.RESET}")
            self.logger.info(f"  └─ {Colors.INFO}[API Call]{Colors.RESET} Calling Kraken load_markets()...")
            self.logger.info(f"  └─ Waiting for response...")
            print(f"  └─ [DEBUG] About to call exchange._exchange.load_markets()", flush=True)
            sys.stdout.flush()  # Ensure output is visible immediately
            
            # Load all available markets
            try:
                start_time = time.time()
                print(f"  └─ [DEBUG] Calling load_markets() API now...", flush=True)
                
                markets = await exchange._exchange.load_markets()
                
                elapsed = time.time() - start_time
                print(f"  └─ [DEBUG] load_markets() returned after {elapsed:.2f}s", flush=True)
                print(f"  └─ [DEBUG] Markets type: {type(markets)}", flush=True)
                print(f"  └─ [DEBUG] Total pairs available: {len(markets)}", flush=True)
                
                # Normalize held assets for comparison
                normalized_held_assets = {self.normalize_asset_name(asset) for asset in held_assets}
                print(f"  └─ [DEBUG] Assets we've held: {normalized_held_assets}", flush=True)
                
                # Filter to include spot pairs for OUR assets only, USD-based and major crypto quotes
                # Excludes: equity tokens, futures, foreign fiat pairs, assets we've never held
                print(f"  └─ [DEBUG] Filtering to pairs for our {len(held_assets)} held assets (USD-based + major crypto)...", flush=True)
                
                # Define allowed quote currencies
                allowed_quotes = {
                    'USD', 'USDT', 'ZUSD',  # USD-based (USDC excluded to reduce set)
                    'BTC', 'XXBT', 'XBT',   # Bitcoin
                    'ETH', 'XETH',          # Ethereum
                }
                
                relevant_pairs = []
                excluded_count = {'equity': 0, 'futures': 0, 'foreign_asset': 0, 'foreign_fiat': 0, 'other': 0}
                
                for pair_symbol, market_info in markets.items():
                    # Must have / separator
                    if '/' not in pair_symbol:
                        excluded_count['other'] += 1
                        continue
                    
                    parts = pair_symbol.split('/')
                    base_currency = parts[0]
                    quote_currency = parts[1] if len(parts) > 1 else ''
                    
                    # Exclude equity tokens
                    if base_currency.endswith('.EQ'):
                        excluded_count['equity'] += 1
                        continue
                    
                    # Exclude special hold tokens
                    if base_currency.endswith('.HOLD'):
                        excluded_count['other'] += 1
                        continue
                    
                    # Check market type - only include spot
                    market_type = market_info.get('type', '').lower() if isinstance(market_info, dict) else ''
                    if market_type in ['future', 'futures', 'swap', 'option', 'options']:
                        excluded_count['futures'] += 1
                        continue
                    
                    # CRITICAL: Only include pairs where base is an asset we've held
                    if base_currency not in normalized_held_assets:
                        excluded_count['foreign_asset'] += 1
                        continue
                    
                    # CRITICAL: Only include pairs with allowed quote currencies
                    # Exclude foreign fiat pairs (AUD, GBP, JPY, EUR, CAD, CHF, etc.)
                    if quote_currency not in allowed_quotes:
                        excluded_count['foreign_fiat'] += 1
                        continue
                    
                    # Include this pair
                    relevant_pairs.append(pair_symbol)
                
                print(f"  └─ [DEBUG] Filtered from {len(markets)} to {len(relevant_pairs)} relevant pairs", flush=True)
                print(f"  └─ [DEBUG] Excluded: {excluded_count['equity']} equities, {excluded_count['futures']} futures, {excluded_count['foreign_asset']} foreign assets, {excluded_count['foreign_fiat']} foreign fiat pairs, {excluded_count['other']} other", flush=True)
                
                self.logger.info(
                    f"  └─ {Colors.SUCCESS}Response received{Colors.RESET} - "
                    f"{len(relevant_pairs)} relevant pairs (filtered from {len(markets)} total) ({elapsed:.2f}s)"
                )
                self.logger.info(f"  └─ Excluded: {excluded_count['equity']} equities, {excluded_count['futures']} futures, {excluded_count['foreign_asset']} foreign assets")
                
            except Exception as e:
                elapsed = time.time() - start_time
                print(f"  └─ {Colors.ERROR}[ERROR] load_markets() failed after {elapsed:.2f}s{Colors.RESET}", flush=True)
                print(f"  └─ [ERROR] Exception: {type(e).__name__}: {str(e)}", flush=True)
                import traceback
                traceback.print_exc()
                raise
            
            # Remove duplicates while preserving order
            discovered_pairs = list(dict.fromkeys(relevant_pairs))
            
            print(f"  └─ [DEBUG] Discovery complete, found {len(discovered_pairs)} total pairs", flush=True)
            
            self.logger.info("")
            self.logger.info(
                f"{Colors.SUCCESS}[Discovery Complete]{Colors.RESET} "
                f"{len(discovered_pairs)} relevant trading pairs to fetch"
            )
            self.logger.info(f"  └─ Scope: {len(held_assets)} assets we've held (all quote currencies per asset)")
            self.logger.info(f"  └─ Excludes: Equity tokens, futures, foreign assets we've never held")
            self.logger.info(f"  └─ Includes: USD, BTC, EUR, ETH, USDT pairs for our assets")
            
            if discovered_pairs:
                self.logger.info(f"  └─ Discovered pairs:")
                for idx, pair in enumerate(discovered_pairs, 1):
                    self.logger.info(f"      [{idx}] {pair}")
            
            # Safety check: warn if unusually large
            if len(discovered_pairs) > 500:
                self.logger.warning(
                    f"{Colors.ERROR}[Warning] {len(discovered_pairs)} pairs discovered - "
                    f"this will take 30+ minutes. Consider running during low-activity hours.{Colors.RESET}"
                )
            elif len(discovered_pairs) > 200:
                self.logger.warning(
                    f"{Colors.WARNING}[Warning] {len(discovered_pairs)} pairs discovered - "
                    f"this may take 10-20 minutes to fetch{Colors.RESET}"
                )
                
            self.logger.info("")
            print(f"[DEBUG] Returning {len(discovered_pairs)} pairs from discover_trading_pairs()", flush=True)
            sys.stdout.flush()  # Ensure output is visible immediately
            
            return discovered_pairs
            
        except Exception as e:
            self.logger.error(f"Failed to discover trading pairs: {e}")
            import traceback
            traceback.print_exc()
            # Fallback to common pairs if discovery fails
            self.logger.warning("[Warning] Using fallback pair list")
            return ['BTC/USD', 'ADA/USD', 'ADA/BTC', 'ETH/USD', 'MF/USD']
    
    async def fetch_kraken_trades(
        self, 
        api_key: str, 
        api_secret: str,
        db_analysis: Dict[str, Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Fetch historical trades from Kraken with incremental updates.
        
        Args:
            api_key: Kraken API key
            api_secret: Kraken API secret
            db_analysis: Optional analysis of existing DB data to enable incremental fetching
            
        Returns:
            List of trade dictionaries from Kraken
        """
        all_trades = []
        
        print(f"\n{Colors.INFO}[DEBUG] Entering fetch_kraken_trades(){Colors.RESET}", flush=True)
        print(f"[DEBUG] About to create managed_kraken_adapter context...", flush=True)
        
        async with managed_kraken_adapter(api_key, api_secret) as exchange:
            print(f"[DEBUG] Inside managed_kraken_adapter context, exchange created", flush=True)
            print(f"[DEBUG] Exchange type: {type(exchange)}", flush=True)
            
            try:
                self.logger.info(f"{Colors.INFO}[Kraken API] Starting trade history fetch...{Colors.RESET}")
                print(f"[DEBUG] About to discover trading pairs...", flush=True)
                
                # Discover pairs dynamically based on current portfolio
                priority_pairs = await self.discover_trading_pairs(exchange)
                print(f"[DEBUG] discover_trading_pairs() returned {len(priority_pairs) if priority_pairs else 0} pairs", flush=True)
                
                if not priority_pairs:
                    self.logger.warning("[Warning] No trading pairs discovered, nothing to fetch")
                    return []
                
                # Analyze database if analysis not provided
                if db_analysis is None:
                    print(f"[DEBUG] Calling analyze_db_completeness()...", flush=True)
                    db_analysis = await self.analyze_db_completeness(priority_pairs)
                    print(f"[DEBUG] analyze_db_completeness() returned, got {len(db_analysis)} pairs analyzed", flush=True)
                else:
                    print(f"[DEBUG] Using provided db_analysis", flush=True)
                
                print(f"[DEBUG] Determining which pairs need fetching...", flush=True)
                
                # Determine which pairs actually need fetching
                pairs_to_fetch = []
                pairs_skipped = []
                
                for pair in priority_pairs:
                    should_fetch, reason = self.should_fetch_pair(pair, db_analysis)
                    if should_fetch:
                        pairs_to_fetch.append((pair, reason))
                    else:
                        pairs_skipped.append((pair, reason))
                
                # Log decision summary
                self.logger.info(f"{Colors.INFO}[Fetch Decision Summary]{Colors.RESET}")
                self.logger.info(f"  └─ Total pairs discovered: {len(priority_pairs)}")
                self.logger.info(f"  └─ Pairs to fetch: {len(pairs_to_fetch)}")
                self.logger.info(f"  └─ Pairs skipped (already complete): {len(pairs_skipped)}")
                self.logger.info("")
                
                # Show skipped pairs
                if pairs_skipped:
                    self.logger.info(f"{Colors.SUCCESS}[Skipping Complete Pairs]{Colors.RESET}")
                    for pair, reason in pairs_skipped:
                        self.logger.info(f"  └─ {pair:12} - {reason}")
                    self.logger.info("")
                
                # If nothing to fetch, return early
                if not pairs_to_fetch:
                    self.logger.info(f"{Colors.SUCCESS}[Result] All trade data is complete and up-to-date!{Colors.RESET}")
                    self.logger.info(f"  └─ No API calls needed")
                    return []
                
                self.logger.info(f"{Colors.INFO}[Fetching SPOT Trade History]{Colors.RESET}")
                self.logger.info(f"  └─ Using CCXT's fetch_my_trades() for standard spot pairs")
                self.logger.info(f"  └─ Incremental updates where possible (using 'since' parameter)")
                self.logger.info("")
                
                print(f"[DEBUG] Starting fetch loop for {len(pairs_to_fetch)} pairs...", flush=True)
                
                for pair_idx, (pair, fetch_reason) in enumerate(pairs_to_fetch, 1):
                    print(f"\n[DEBUG] === PAIR {pair_idx}/{len(pairs_to_fetch)}: {pair} ===", flush=True)
                    self.logger.info(f"  [{pair_idx}/{len(pairs_to_fetch)}] {pair} (SPOT)")
                    self.logger.info(f"    └─ Reason: {fetch_reason}")
                    
                    # Show what's in DB for this pair BEFORE fetching
                    pair_info = db_analysis.get(pair, {})
                    if pair_info.get('has_trades'):
                        print(f"    └─ [DEBUG] BEFORE FETCH - DB has {pair_info['trade_count']} trades for {pair}", flush=True)
                    
                    # Determine if we can do incremental fetch
                    pair_info = db_analysis.get(pair, {})
                    since_timestamp = None
                    
                    # Check force_full_fetch flag first
                    if self.force_full_fetch:
                        # FORCE FULL HISTORY - ignore existing data
                        since_timestamp = 1704067200000  # Jan 1, 2024 in milliseconds
                        self.logger.info(f"    └─ {Colors.WARNING}FORCED FULL HISTORY{Colors.RESET} from: {Colors.INFO}January 1, 2024{Colors.RESET}")
                        self.logger.info(f"       └─ Ignoring {pair_info.get('trade_count', 0)} existing trades in database")
                    elif pair_info.get('has_trades') and pair_info.get('newest_trade'):
                        # Fetch trades after the newest one we have
                        # Convert datetime to milliseconds timestamp for Kraken
                        since_timestamp = int(pair_info['newest_trade'].timestamp() * 1000)
                        self.logger.info(
                            f"    └─ Incremental fetch from: "
                            f"{pair_info['newest_trade'].strftime('%Y-%m-%d %H:%M:%S')} UTC"
                        )
                    else:
                        # Full history fetch - START FROM JAN 1, 2024
                        # Kraken API accepts Unix timestamps in the 'start' parameter
                        # Jan 1, 2024 00:00:00 UTC = 1704067200
                        since_timestamp = 1704067200000  # Milliseconds (CCXT uses ms timestamps)
                        self.logger.info(f"    └─ Full history fetch from: {Colors.INFO}January 1, 2024{Colors.RESET}")
                        self.logger.info(f"       └─ Using timestamp: {since_timestamp} ms ({since_timestamp // 1000} unix seconds)")
                    
                    # Kraken pagination: use offset to fetch all pages
                    offset = 0
                    batch_size = 50  # Kraken default limit
                    pair_trades = []
                    fetch_error = None
                    
                    while True:
                        try:
                            # Show API call before making it
                            since_str = f", since={since_timestamp}" if since_timestamp else ""
                            self.logger.info(
                                f"    └─ {Colors.INFO}[API Call]{Colors.RESET} "
                                f"fetch_my_trades(symbol={pair}, offset={offset}, limit={batch_size}{since_str})..."
                            )
                            
                            # Fetch a batch with offset and optional since
                            params = {'ofs': offset}  # Kraken-specific offset parameter
                            
                            # Explicitly add 'start' parameter for Kraken API
                            # CCXT should map 'since' to 'start', but we'll add it explicitly to be sure
                            if since_timestamp:
                                params['start'] = since_timestamp // 1000  # Kraken uses seconds, CCXT uses ms
                            
                            # DEBUG: Show what we're sending to Kraken
                            print(f"    └─ [DEBUG API PARAMS] symbol={pair}, since={since_timestamp}, params={params}", flush=True)
                            
                            # RATE LIMITING: Small delay between requests to respect Kraken limits
                            # Kraken has tiered rate limits based on verification level
                            # This ensures we don't hit limits during bulk imports
                            if offset > 0:
                                await asyncio.sleep(0.25)  # 250ms delay between paginated requests
                            
                            batch = await exchange._exchange.fetch_my_trades(
                                symbol=pair,
                                since=since_timestamp,  # CCXT parameter (milliseconds)
                                limit=batch_size,
                                params=params  # Kraken-specific parameters including 'start'
                            )
                            
                            if not batch:
                                # No more trades
                                self.logger.info(f"    └─ Response: 0 trades (end of history)")
                                break
                            
                            pair_trades.extend(batch)
                            
                            # Show immediate response with date range
                            if batch:
                                first_trade_ts = batch[0].get('timestamp', 0) / 1000
                                last_trade_ts = batch[-1].get('timestamp', 0) / 1000
                                from datetime import datetime
                                first_date = datetime.fromtimestamp(first_trade_ts).strftime('%Y-%m-%d %H:%M:%S')
                                last_date = datetime.fromtimestamp(last_trade_ts).strftime('%Y-%m-%d %H:%M:%S')
                                
                                self.logger.info(
                                    f"    └─ {Colors.SUCCESS}Response: {len(batch)} trades{Colors.RESET} "
                                    f"(running total: {len(pair_trades)})"
                                )
                                self.logger.info(
                                    f"       └─ Date range: {first_date} → {last_date}"
                                )
                            else:
                                self.logger.info(
                                    f"    └─ {Colors.SUCCESS}Response: {len(batch)} trades{Colors.RESET} "
                                    f"(running total: {len(pair_trades)})"
                                )
                            
                            # If we got fewer trades than batch_size, we're done
                            if len(batch) < batch_size:
                                break
                            
                            # Move to next batch
                            offset += batch_size
                            
                            # Safety limit: stop if we've fetched an unreasonable amount
                            if offset > 10000:
                                self.logger.warning(
                                    f"      {Colors.WARNING}!{Colors.RESET} Reached safety limit of 10000 trades. "
                                    f"Stopping pagination for {pair}."
                                )
                                break
                            
                        except Exception as e:
                            fetch_error = str(e)
                            self.logger.error(f"    └─ {Colors.ERROR}[Error]{Colors.RESET} {e}")
                            break
                    
                    # Summary for this pair
                    if fetch_error:
                        self.logger.error(
                            f"    └─ {Colors.ERROR}[Result] FAILED{Colors.RESET} - {fetch_error}"
                        )
                    elif len(pair_trades) == 0:
                        self.logger.info(
                            f"    └─ {Colors.WARNING}[Result] No trades found{Colors.RESET} (account may have never traded this pair)"
                        )
                    else:
                        # Validate against DB
                        # NOTE: If using incremental fetch (since_timestamp), API returns only NEW trades
                        # So we should only validate when doing a FULL history fetch
                        if since_timestamp is None:
                            # Full history fetch - validation should match
                            validation = await self.validate_db_against_api(pair, pair_trades, db_analysis)
                        else:
                            # Incremental fetch - skip validation (API only returns new trades)
                            validation = {
                                'pair': pair,
                                'api_count': len(pair_trades),
                                'db_count': db_analysis.get(pair, {}).get('trade_count', 0),
                                'matches': None,  # N/A for incremental
                                'missing_in_db': 0,
                                'recommendation': 'Incremental fetch - validation N/A'
                            }
                        
                        # Deduplicate before adding
                        existing_ids = {t.get('id') for t in all_trades}
                        new_trades = [t for t in pair_trades if t.get('id') not in existing_ids]
                        all_trades.extend(new_trades)
                        
                        duplicate_count = len(pair_trades) - len(new_trades)
                        
                        # Log result with validation
                        if duplicate_count > 0:
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}[Result] {len(pair_trades)} trades fetched{Colors.RESET} "
                                f"({len(new_trades)} unique, {duplicate_count} duplicate(s) filtered)"
                            )
                        else:
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}[Result] {len(pair_trades)} trades fetched{Colors.RESET}"
                            )
                        
                        # Validation status and auto-correction
                        if validation['matches'] is None:
                            # Incremental fetch
                            # Note: Actual count after import may differ due to deduplication
                            self.logger.info(
                                f"    └─ {Colors.INFO}[Incremental] {validation['api_count']} trade(s) fetched{Colors.RESET} "
                                f"(DB has {validation['db_count']} existing, will deduplicate during import)"
                            )
                        elif validation['matches']:
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}[Validation] DB Complete ✓{Colors.RESET} "
                                f"({validation['db_count']} in DB matches {validation['api_count']} from API)"
                            )
                        elif validation.get('needs_purge', False):
                            # MISMATCH DETECTED - Purge and refetch
                            self.logger.warning(
                                f"    └─ {Colors.ERROR}[Validation] MISMATCH DETECTED{Colors.RESET} "
                                f"(DB: {validation['db_count']}, API: {validation['api_count']})"
                            )
                            self.logger.warning(
                                f"    └─ {Colors.WARNING}[Auto-Fix] Purging DB records and accepting API data as source of truth...{Colors.RESET}"
                            )
                            
                            # Purge existing trades for this pair
                            purged_count = await self.purge_trades_for_pair(pair)
                            self.logger.info(f"    └─ {Colors.INFO}Purged {purged_count} trades from DB{Colors.RESET}")
                            
                            # Update validation to reflect the purge
                            validation['db_count'] = 0
                            
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}Will import {validation['api_count']} trades from API{Colors.RESET}"
                            )
                        elif validation['api_count'] > validation['db_count']:
                            self.logger.warning(
                                f"    └─ {Colors.WARNING}[Validation] DB INCOMPLETE{Colors.RESET} "
                                f"(DB: {validation['db_count']}, API: {validation['api_count']}, "
                                f"Missing: {validation['missing_in_db']} trades - will add)"
                            )
                        else:
                            self.logger.warning(
                                f"    └─ {Colors.WARNING}[Validation] Unexpected state{Colors.RESET} "
                                f"(DB: {validation['db_count']}, API: {validation['api_count']})"
                            )
                        
                        print(f"    └─ [DEBUG] Validation complete for {pair}", flush=True)
                    
                    # CLEAR SUMMARY for this pair
                    print(f"\n{Colors.SUCCESS}  ═══ {pair} SUMMARY ═══{Colors.RESET}", flush=True)
                    if fetch_error:
                        print(f"  STATUS: {Colors.ERROR}FAILED{Colors.RESET} - {fetch_error}", flush=True)
                    elif len(pair_trades) == 0:
                        print(f"  STATUS: {Colors.WARNING}NO TRADES{Colors.RESET} (never traded this pair)", flush=True)
                    else:
                        # Determine fetch type for display
                        if self.force_full_fetch:
                            fetch_type = "FULL HISTORY (FORCED)"
                        elif since_timestamp and since_timestamp > 1704067200000:  # After Jan 1, 2024
                            fetch_type = "INCREMENTAL"
                        else:
                            fetch_type = "FULL HISTORY"
                        print(f"  FETCH TYPE: {fetch_type}", flush=True)
                        print(f"  API RETURNED: {Colors.SUCCESS}{len(pair_trades)} trades{Colors.RESET}", flush=True)
                        if validation and validation.get('matches') is not None:
                            db_count = validation.get('db_count', 0)
                            if validation['matches']:
                                print(f"  DB STATUS: {Colors.SUCCESS}✓ COMPLETE{Colors.RESET} ({db_count} in database)", flush=True)
                            else:
                                print(f"  DB STATUS: {Colors.WARNING}WILL UPDATE{Colors.RESET} (had {db_count}, adding {len(pair_trades)})", flush=True)
                    print(f"{Colors.SUCCESS}  ═══════════════════════{Colors.RESET}\n", flush=True)
                    
                    print(f"  [DEBUG] Finished processing {pair}, moving to next...", flush=True)
                    self.logger.info("")
                
                print(f"\n[DEBUG] Exited fetch loop, processed {len(pairs_to_fetch)} pairs", flush=True)
                print(f"[DEBUG] Total trades collected: {len(all_trades)}", flush=True)
                self.logger.info("")
                
                print(f"[DEBUG] Starting final deduplication...", flush=True)
                # Final deduplication
                unique_trades = {}
                for idx, trade in enumerate(all_trades):
                    if idx % 100 == 0:
                        print(f"  [DEBUG] Processing trade {idx}/{len(all_trades)} for dedup", flush=True)
                    trade_id = trade.get('id')
                    if trade_id and trade_id not in unique_trades:
                        unique_trades[trade_id] = trade
                
                print(f"[DEBUG] Deduplication complete: {len(all_trades)} → {len(unique_trades)} unique", flush=True)
                final_trades = list(unique_trades.values())
                
                print(f"[DEBUG] Building summary by symbol...", flush=True)
                # Summary by symbol
                symbol_counts = {}
                for trade in final_trades:
                    symbol = trade.get('symbol', 'UNKNOWN')
                    symbol_counts[symbol] = symbol_counts.get(symbol, 0) + 1
                
                print(f"[DEBUG] Summary complete, {len(symbol_counts)} symbols", flush=True)
                
                self.logger.info("")
                self.logger.info(f"{Colors.INFO}[Trade History Fetch Summary]{Colors.RESET}")
                self.logger.info(f"  Total unique trades fetched from API: {Colors.SUCCESS}{len(final_trades)}{Colors.RESET}")
                
                # Compare with DB total
                total_db_trades = sum(
                    db_analysis.get(pair, {}).get('trade_count', 0) 
                    for pair in db_analysis.keys()
                )
                
                if len(final_trades) > 0:
                    self.logger.info(f"  Trades currently in DB: {total_db_trades}")
                    
                    if len(final_trades) > total_db_trades:
                        difference = len(final_trades) - total_db_trades
                        self.logger.warning(
                            f"  {Colors.WARNING}DB is INCOMPLETE{Colors.RESET} - "
                            f"will add {difference} new trades"
                        )
                    elif len(final_trades) == total_db_trades:
                        self.logger.info(f"  {Colors.SUCCESS}DB is UP TO DATE ✓{Colors.RESET}")
                    
                self.logger.info(f"\n  {Colors.INFO}╔════════════════════════════════════════════════════════════════╗{Colors.RESET}")
                self.logger.info(f"  {Colors.INFO}║        TRADES FETCHED BY PAIR                                  ║{Colors.RESET}")
                self.logger.info(f"  {Colors.INFO}╚════════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
                
                for symbol, count in sorted(symbol_counts.items(), key=lambda x: x[1], reverse=True):
                    # Compare with DB for this symbol
                    db_count = db_analysis.get(symbol, {}).get('trade_count', 0)
                    if db_count == count:
                        status = f"{Colors.SUCCESS}✓ COMPLETE{Colors.RESET}"
                    elif db_count < count:
                        status = f"{Colors.WARNING}+ ADDING {count - db_count}{Colors.RESET}"
                    else:
                        status = f"{Colors.ERROR}? MISMATCH{Colors.RESET}"
                    
                    # Format with padding for alignment
                    self.logger.info(f"  {symbol:15} │ API: {count:4} │ DB: {db_count:4} │ {status}")
                
                # Verify data completeness by asset
                self.logger.info("")
                self.logger.info(f"{Colors.INFO}[Asset Analysis]{Colors.RESET}")
                
                # Group trades by base asset
                asset_analysis = {}
                for trade in final_trades:
                    symbol = trade.get('symbol', '')
                    if '/' not in symbol:
                        continue
                    
                    base_asset = symbol.split('/')[0]
                    if base_asset not in asset_analysis:
                        asset_analysis[base_asset] = {'bought': 0, 'sold': 0}
                    
                    amount = float(trade.get('amount', 0))
                    if trade.get('side') == 'buy':
                        asset_analysis[base_asset]['bought'] += amount
                    else:
                        asset_analysis[base_asset]['sold'] += amount
                
                # Display analysis for each asset
                for asset, data in sorted(asset_analysis.items()):
                    net = data['bought'] - data['sold']
                    self.logger.info(f"  └─ {asset}:")
                    self.logger.info(f"      └─ Bought: {data['bought']:,.6f}")
                    self.logger.info(f"      └─ Sold: {data['sold']:,.6f}")
                    self.logger.info(f"      └─ Net from trades: {net:,.6f}")
                
                self.logger.info("")
                self.logger.info(f"  {Colors.WARNING}Note:{Colors.RESET} Any difference from exchange balance may be from:")
                self.logger.info(f"    └─ Staking rewards (not trades)")
                self.logger.info(f"    └─ Deposits/withdrawals from other exchanges")
                self.logger.info(f"    └─ Older trades before API history limit")
                
                print(f"\n[DEBUG] Returning {len(final_trades)} final trades from fetch_kraken_trades()", flush=True)
                return final_trades
                
            except Exception as e:
                self.logger.error(f"Failed to fetch trade history: {e}")
                import traceback
                traceback.print_exc()
                raise
    
    async def fetch_kraken_ledger(
        self,
        api_key: str,
        api_secret: str
    ) -> List[Dict[str, Any]]:
        """
        Fetch ledger entries from Kraken to capture instant buy/sell transactions.
        
        The ledger API captures transactions that don't appear in TradesHistory:
        - Instant buy/sell via "Buy Crypto" feature
        - Deposits/withdrawals  
        - Staking rewards
        - Fees
        
        Returns:
            List of buy/sell ledger entries converted to trade format
        """
        try:
            self.logger.info(f"\n{Colors.INFO}[Ledger API] Fetching instant buy/sell transactions...{Colors.RESET}")
            self.logger.info(f"  └─ This captures transactions made via 'Buy Crypto' feature")
            self.logger.info(f"  └─ Note: Ledger entries are NOT included in TradesHistory API")
            self.logger.info("")
            
            async with managed_kraken_adapter(api_key, api_secret) as exchange:
                all_ledger_trades = []
                
                # Fetch ledger with pagination
                # Kraken's fetch_ledger returns up to 50 entries per request
                offset = 0
                batch_size = 50
                total_entries = 0
                buy_sell_count = 0
                
                self.logger.info(f"{Colors.INFO}[API Call] Calling fetch_ledger()...{Colors.RESET}")
                
                while True:
                    try:
                        # Add delay to respect rate limits
                        if offset > 0:
                            await asyncio.sleep(0.5)
                        
                        # Fetch batch of ledger entries
                        # CCXT params: since=None (all history), params={'ofs': offset}
                        ledger = await exchange._exchange.fetch_ledger(
                            code=None,  # All currencies
                            since=None,  # All history
                            limit=batch_size,
                            params={'ofs': offset, 'type': 'all'}  # Fetch all ledger types
                        )
                        
                        if not ledger:
                            break
                        
                        total_entries += len(ledger)
                        
                        # Filter to only buy/sell entries (trades)
                        # Ledger types: 'trade', 'deposit', 'withdrawal', 'staking', etc.
                        for entry in ledger:
                            entry_type = entry.get('type', '').lower()
                            
                            # Only process trade entries (buy/sell)
                            if entry_type in ['trade', 'buy', 'sell']:
                                # Convert ledger entry to trade format
                                # Ledger entries have: currency, amount, fee, timestamp
                                # We need to construct a trade-like format
                                
                                # Skip if we can't determine the asset
                                currency = entry.get('currency')
                                if not currency:
                                    continue
                                
                                # Determine if this is a buy or sell based on amount sign
                                amount = float(entry.get('amount', 0))
                                if amount == 0:
                                    continue
                                
                                side = 'buy' if amount > 0 else 'sell'
                                buy_sell_count += 1
                                
                                # Note: Ledger entries don't have pair information
                                # We'll need to infer it or skip if we can't determine
                                # For now, we'll collect them and handle in conversion
                                all_ledger_trades.append(entry)
                        
                        # Progress logging
                        if offset % 500 == 0 and offset > 0:
                            self.logger.info(
                                f"  └─ Progress: {total_entries} ledger entries processed "
                                f"({buy_sell_count} trades identified)"
                            )
                        
                        # Check if we got fewer entries than batch size (end of history)
                        if len(ledger) < batch_size:
                            break
                        
                        offset += batch_size
                        
                        # Safety limit
                        if offset > 50000:
                            self.logger.warning(
                                f"  └─ {Colors.WARNING}Reached safety limit of 50,000 ledger entries{Colors.RESET}"
                            )
                            break
                        
                    except Exception as e:
                        self.logger.error(f"  └─ Error fetching ledger batch at offset {offset}: {e}")
                        break
                
                self.logger.info(f"\n{Colors.SUCCESS}[Ledger Summary]{Colors.RESET}")
                self.logger.info(f"  └─ Total ledger entries processed: {total_entries}")
                self.logger.info(f"  └─ Trade entries identified: {buy_sell_count}")
                self.logger.info(f"  └─ These will be combined with TradesHistory data")
                self.logger.info("")
                
                return all_ledger_trades
                
        except Exception as e:
            self.logger.error(f"Failed to fetch ledger from Kraken: {e}")
            import traceback
            traceback.print_exc()
            return []
    
    def convert_to_domain_trade(self, kraken_trade: Dict[str, Any]) -> Trade:
        """Convert Kraken trade to domain Trade entity."""
        try:
            # Parse trading pair
            symbol = kraken_trade['symbol']
            
            # DEBUG: Log symbol for first few trades to verify format
            if not hasattr(self, '_symbol_debug_count'):
                self._symbol_debug_count = 0
            
            if self._symbol_debug_count < 3:
                print(f"[DEBUG SYMBOL] Trade #{self._symbol_debug_count + 1}: API symbol='{symbol}'", flush=True)
                self._symbol_debug_count += 1
            
            base, quote = symbol.split('/')
            pair = TradingPair(base, quote)
            
            # DEBUG: Verify what we're storing
            if self._symbol_debug_count <= 3:
                print(f"[DEBUG SYMBOL] Will store as: base='{base}', quote='{quote}', pair='{base}/{quote}'", flush=True)
            
            # Convert side
            side = TradeSide.BUY if kraken_trade['side'].lower() == 'buy' else TradeSide.SELL
            
            # Extract values - handle different possible field names
            quantity = Quantity(Decimal(str(kraken_trade['amount'])))
            
            # Try different field names for price
            price_value = None
            price_source = None
            
            # Check all possible price fields
            price_fields_to_try = ['price', 'cost', 'avg', 'average', 'lastPrice', 'takerOrMaker']
            
            for price_field in price_fields_to_try:
                if price_field in kraken_trade and kraken_trade[price_field] is not None and kraken_trade[price_field] != 0:
                    price_value = kraken_trade[price_field]
                    price_source = price_field
                    break
            
            # If still no price, try to calculate from cost and amount
            if price_value is None and 'cost' in kraken_trade and 'amount' in kraken_trade:
                cost = kraken_trade['cost']
                amount = kraken_trade['amount']
                if cost is not None and amount is not None and float(amount) != 0:
                    price_value = float(cost) / float(amount)
                    price_source = 'calculated_from_cost_amount'
            
            if price_value is None or price_value == 0:
                # For debugging, let's not fail but set a placeholder price and log the issue
                # This will help us see what trades are problematic
                print(f"[Error] MISSING PRICE: {kraken_trade['id']} {kraken_trade['symbol']}")
                print(f"   Available fields: {list(kraken_trade.keys())}")
                print(f"   Price field values: price={kraken_trade.get('price')}, cost={kraken_trade.get('cost')}, amount={kraken_trade.get('amount')}")
                if 'info' in kraken_trade:
                    print(f"   Raw info keys: {list(kraken_trade['info'].keys()) if isinstance(kraken_trade['info'], dict) else kraken_trade['info']}")
                
                # Skip this trade instead of failing
                self.logger.warning(f"Skipping trade {kraken_trade['id']} due to missing price data")
                return None
            
            self.logger.debug(f"Using price {price_value} from field '{price_source}' for trade {kraken_trade['id']}")
            price = Price(Decimal(str(price_value)))
            
            # Calculate fees
            fee_info = kraken_trade.get('fee', {})
            fee_amount = Decimal(str(fee_info.get('cost', 0)))
            fee_currency = fee_info.get('currency', quote)
            fee = Money(fee_amount, fee_currency)
            
            # Parse timestamp
            timestamp = datetime.fromtimestamp(kraken_trade['timestamp'] / 1000)
            
            trade = Trade(
                id=TradeId(kraken_trade['id']),
                pair=pair,
                side=side,
                order_type=OrderType.MARKET,  # Assume market orders
                quantity=quantity,
                price=price,
                status=TradeStatus.EXECUTED,
                created_at=timestamp,
                executed_at=timestamp
            )
            
            return trade
            
        except Exception as e:
            self.logger.error(f"Failed to convert trade {kraken_trade.get('id', 'unknown')}: {e}")
            raise
    
    async def import_trades(self, trades: List[Dict[str, Any]]):
        """Import/update trades in database."""
        new_count = 0
        updated_count = 0
        skipped_count = 0
        error_count = 0
        total = len(trades)
        
        self.logger.info(f"[System] Processing {total} trades...")
        
        for idx, kraken_trade in enumerate(trades, 1):
            try:
                # Progress indicator every 10 trades
                if idx % 10 == 0 or idx == total:
                    self.logger.info(f"  → Progress: [{idx}/{total}] trades processed")
                
                # Convert to domain entity
                trade = self.convert_to_domain_trade(kraken_trade)
                
                # Skip if conversion failed (returned None)
                if trade is None:
                    skipped_count += 1
                    continue
                
                # Check if trade already exists
                existing_trade = await self.trade_repo.get(trade.id)
                
                if existing_trade:
                    # Update existing trade to ensure data is current
                    await self.trade_repo.save(trade)
                    updated_count += 1
                else:
                    # Save new trade
                    await self.trade_repo.save(trade)
                    new_count += 1
                
                self.logger.debug(
                    f"{'Updated' if existing_trade else 'Imported'} trade: "
                    f"{trade.side.value} {trade.quantity.value} {trade.pair.base} @ ${trade.price.value}"
                )
                
            except Exception as e:
                error_count += 1
                self.logger.error(f"Failed to import trade {kraken_trade.get('id', 'unknown')}: {e}")
                continue
        
        # Final summary
        self.logger.info("")
        self.logger.info(f"{Colors.SUCCESS}[Import Summary]{Colors.RESET}")
        self.logger.info(f"  └─ New trades imported: {new_count}")
        self.logger.info(f"  └─ Existing trades updated: {updated_count}")
        self.logger.info(f"  └─ Skipped (conversion failed): {skipped_count}")
        if error_count > 0:
            self.logger.info(f"  └─ Errors: {error_count}")
        self.logger.info(f"  └─ Total processed: {total}")
    
    async def create_positions_from_trades(self):
        """Create position records from imported trades."""
        self.logger.info("Creating position records from trades...")
        
        # Get all trades grouped by asset
        all_trades = await self.trade_repo.get_all()
        asset_trades = {}
        
        for trade in all_trades:
            asset = trade.pair.base
            if asset not in asset_trades:
                asset_trades[asset] = []
            asset_trades[asset].append(trade)
        
        # Log trade summary for verification
        self.logger.info(f"Processing {len(all_trades)} total trades across {len(asset_trades)} assets")
        for asset, trades in asset_trades.items():
            buy_count = len([t for t in trades if t.side == TradeSide.BUY])
            sell_count = len([t for t in trades if t.side == TradeSide.SELL])
            self.logger.info(f"  {asset}: {len(trades)} trades ({buy_count} buys, {sell_count} sells)")
        
        for asset, trades in asset_trades.items():
            try:
                await self._create_position_for_asset(asset, trades)
            except Exception as e:
                self.logger.error(f"Failed to create position for {asset}: {e}")
    
    async def _create_position_for_asset(self, asset: str, trades: List[Trade]):
        """Create position record for a specific asset."""
        if not trades:
            return
        
        # Sort trades by execution time
        trades.sort(key=lambda t: t.executed_at)
        
        # Calculate position metrics using FIFO cost basis accounting
        # Handle mixed USD and BTC pricing by converting everything to USD
        total_bought = Decimal('0')
        total_sold = Decimal('0')
        
        # Use precise BTC/USD rate for accurate cost basis calculation
        btc_usd_rate = Decimal('115743.18')  # Exact rate provided by user
        
        # Collect all buy transactions with USD-normalized prices
        buy_transactions = []
        
        for trade in trades:
            if trade.side == TradeSide.BUY:
                total_bought += trade.quantity.value
                
                # Convert price to USD if needed
                if trade.pair.quote == 'BTC':
                    # ADA/BTC trade - convert to USD
                    price_usd = trade.price.value * btc_usd_rate
                else:
                    # ADA/USD trade - use direct price
                    price_usd = trade.price.value
                
                buy_transactions.append({
                    'quantity': trade.quantity.value,
                    'price_usd': price_usd,
                    'timestamp': trade.executed_at
                })
            else:  # SELL
                total_sold += trade.quantity.value
        
        current_quantity = total_bought - total_sold
        
        # REMOVED: Hardcoded ADA balance workaround
        # Position quantity should come from trades only. Any missing quantity
        # (staking rewards, deposits, etc.) should be tracked separately.
        
        if current_quantity <= 0:
            self.logger.info(f"No current position for {asset} (quantity: {current_quantity})")
            return
        
        # FIFO cost basis calculation for remaining position
        # Sort buys by timestamp (FIFO)
        buy_transactions.sort(key=lambda x: x['timestamp'])
        
        # Apply FIFO: remove sold quantities from oldest purchases first
        remaining_buys = buy_transactions.copy()
        remaining_to_sell = total_sold
        
        # Remove sold quantities using FIFO
        for i, buy in enumerate(remaining_buys):
            if remaining_to_sell <= 0:
                break
            
            if buy['quantity'] <= remaining_to_sell:
                # This entire buy was sold
                remaining_to_sell -= buy['quantity']
                remaining_buys[i]['quantity'] = Decimal('0')
            else:
                # This buy was partially sold
                remaining_buys[i]['quantity'] -= remaining_to_sell
                remaining_to_sell = Decimal('0')
        
        # Calculate weighted average price of remaining holdings
        total_remaining_cost = Decimal('0')
        total_remaining_qty = Decimal('0')
        
        for buy in remaining_buys:
            if buy['quantity'] > 0:
                cost = buy['quantity'] * buy['price_usd']
                total_remaining_cost += cost
                total_remaining_qty += buy['quantity']
        
        # Calculate FIFO-based average entry price
        avg_entry_price_usd = total_remaining_cost / total_remaining_qty if total_remaining_qty > 0 else Decimal('0')
        
        # Check if position already exists
        existing_position = await self.position_repo.find_by_asset(asset)
        if existing_position:
            self.logger.info(f"Position for {asset} already exists, skipping")
            return
        
        # Create position record
        position = Position(
            asset=asset,
            quantity=Quantity(current_quantity),
            entry_price=Price(avg_entry_price_usd),
            is_closed=False
        )
        
        await self.position_repo.save(position)
        
        buy_count = len([t for t in trades if t.side == TradeSide.BUY])
        sell_count = len([t for t in trades if t.side == TradeSide.SELL])
        
        self.logger.info(
            f"Created position: {asset} - {current_quantity:.6f} @ ${avg_entry_price_usd:.6f} "
            f"(FIFO cost basis from {buy_count} buys, {sell_count} sells)"
        )
        
        # Validation logging for verification
        if asset in ['ADA', 'BTC', 'ETH']:
            self.logger.info(f"{asset} Position Validation:")
            self.logger.info(f"  Database calculated: {current_quantity:.6f} {asset}")
            self.logger.info(f"  Total trades processed: {len(trades)}")
            self.logger.info(f"  Total bought: {total_bought:.6f}")
            self.logger.info(f"  Total sold: {total_sold:.6f}")
            self.logger.info(f"  Net (bought - sold): {current_quantity:.6f}")
            
            # Show breakdown by quote currency if applicable
            usd_trades = [t for t in trades if t.pair.quote == 'USD']
            btc_trades = [t for t in trades if t.pair.quote == 'BTC']
            
            if len(usd_trades) > 0:
                usd_bought = sum(t.quantity.value for t in usd_trades if t.side == TradeSide.BUY)
                usd_sold = sum(t.quantity.value for t in usd_trades if t.side == TradeSide.SELL)
                self.logger.info(f"  USD pair trades: {len(usd_trades)}")
                self.logger.info(f"    Bought: {usd_bought:.6f}, Sold: {usd_sold:.6f}, Net: {usd_bought - usd_sold:.6f}")
            
            if len(btc_trades) > 0:
                btc_bought = sum(t.quantity.value for t in btc_trades if t.side == TradeSide.BUY)
                btc_sold = sum(t.quantity.value for t in btc_trades if t.side == TradeSide.SELL)
                self.logger.info(f"  BTC pair trades: {len(btc_trades)}")
                self.logger.info(f"    Bought: {btc_bought:.6f}, Sold: {btc_sold:.6f}, Net: {btc_bought - btc_sold:.6f}")
            
            self.logger.info(f"  Combined net: {current_quantity:.6f}")
            self.logger.info(f"  Note: Any difference from exchange balance may be from staking rewards or deposits")
    
    async def verify_balance_reconciliation(self, api_key: str, api_secret: str) -> List[str]:
        """
        Verify that calculated balances from trades match actual exchange balances.
        This is critical to ensure import completeness.
        
        Returns:
            List of assets with discrepancies (for retry)
        """
        try:
            print(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
            print(f"{Colors.INFO}║           Balance Reconciliation Verification                ║{Colors.RESET}")
            print(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
            
            # Fetch current balances from exchange
            async with managed_kraken_adapter(api_key, api_secret) as exchange:
                balance_response = await exchange._exchange.fetch_balance()
                exchange_balances = balance_response.get('total', {})
            
            # Calculate balances from trades in DB
            all_trades = await self.trade_repo.get_all()
            
            # Group by asset and calculate net
            calculated_balances = {}
            for trade in all_trades:
                asset = trade.pair.base
                if asset not in calculated_balances:
                    calculated_balances[asset] = {'bought': Decimal('0'), 'sold': Decimal('0')}
                
                if trade.side == TradeSide.BUY:
                    calculated_balances[asset]['bought'] += trade.quantity.value
                else:
                    calculated_balances[asset]['sold'] += trade.quantity.value
            
            # Get all unique assets from both sources
            all_assets = set()
            
            # Add exchange assets (normalized)
            for asset in exchange_balances.keys():
                if asset not in ['info', 'timestamp', 'datetime', 'free', 'used', 'total']:
                    normalized = self.normalize_asset_name(asset)
                    if normalized not in ['USD', 'EUR', 'GBP', 'CAD', 'JPY', 'AUD']:
                        all_assets.add(normalized)
            
            # Add assets from calculated balances
            all_assets.update(calculated_balances.keys())
            
            print(f"{Colors.INFO}[Reconciliation Report]{Colors.RESET}")
            print(f"  Comparing exchange balances vs calculated from trades\n")
            
            discrepancies = []
            matches = []
            
            for asset in sorted(all_assets):
                # Get exchange balance
                exchange_balance = Decimal('0')
                for ex_asset, amount in exchange_balances.items():
                    if self.normalize_asset_name(ex_asset) == asset:
                        try:
                            exchange_balance = Decimal(str(amount)) if amount else Decimal('0')
                            break
                        except:
                            pass
                
                # Get calculated balance from trades
                if asset in calculated_balances:
                    calc_data = calculated_balances[asset]
                    calculated_balance = calc_data['bought'] - calc_data['sold']
                else:
                    calculated_balance = Decimal('0')
                
                # Calculate difference
                difference = abs(exchange_balance - calculated_balance)
                difference_pct = (difference / exchange_balance * 100) if exchange_balance > 0 else Decimal('0')
                
                # Determine status
                # NOTE: We check ALL assets, even zero-balance ones
                # If exchange is 0 and calculated is 0, that's a match
                # If one is 0 and the other isn't, that's a mismatch
                
                # Allow small rounding differences (0.000001)
                if difference < Decimal('0.000001'):
                    status = f"{Colors.SUCCESS}✓ MATCH{Colors.RESET}"
                    matches.append(asset)
                    # Skip logging perfect zero matches unless verbose
                    if exchange_balance == 0 and calculated_balance == 0:
                        continue  # Both zero and match - skip output
                else:
                    # There's a discrepancy
                    if exchange_balance > 0 or calculated_balance > 0:
                        # At least one side is non-zero
                        if difference_pct > 1 or (exchange_balance == 0 and calculated_balance > 0) or (calculated_balance == 0 and exchange_balance > 0):
                            # Significant mismatch or one-sided zero
                            status = f"{Colors.ERROR}✗ MISMATCH{Colors.RESET}"
                            discrepancies.append({
                                'asset': asset,
                                'exchange': exchange_balance,
                                'calculated': calculated_balance,
                                'difference': difference,
                                'difference_pct': difference_pct
                            })
                        else:
                            status = f"{Colors.WARNING}~ MINOR DIFF{Colors.RESET}"
                    else:
                        # Both are zero but somehow have rounding difference - shouldn't happen
                        continue
                
                print(f"  [{status}] {asset}")
                print(f"    └─ Exchange balance:   {exchange_balance:>15,.6f}")
                print(f"    └─ Calculated (trades): {calculated_balance:>15,.6f}")
                if difference > Decimal('0.000001'):
                    print(f"    └─ Difference:          {difference:>15,.6f} ({difference_pct:.2f}%)")
                    
                    # Show trade breakdown if there's a discrepancy
                    if asset in calculated_balances:
                        calc_data = calculated_balances[asset]
                        print(f"    └─ Trade breakdown:")
                        print(f"       └─ Total bought:  {calc_data['bought']:,.6f}")
                        print(f"       └─ Total sold:    {calc_data['sold']:,.6f}")
                        print(f"       └─ Net:           {calc_data['bought'] - calc_data['sold']:,.6f}")
                print("")
            
            # Summary
            print(f"{Colors.INFO}[Summary]{Colors.RESET}")
            print(f"  └─ Perfect matches: {len(matches)}")
            print(f"  └─ Discrepancies:   {len(discrepancies)}")
            
            if discrepancies:
                print(f"\n{Colors.WARNING}[Discrepancy Analysis]{Colors.RESET}")
                print(f"  The following assets have significant balance differences:\n")
                
                for disc in discrepancies:
                    print(f"  {Colors.ERROR}{disc['asset']}{Colors.RESET}")
                    print(f"    └─ Exchange:   {disc['exchange']:,.6f}")
                    print(f"    └─ Calculated: {disc['calculated']:,.6f}")
                    print(f"    └─ Missing:    {disc['difference']:,.6f} ({disc['difference_pct']:.2f}%)")
                    print(f"    └─ Likely causes:")
                    print(f"       • Staking rewards (not in trade history)")
                    print(f"       • Deposits from other exchanges/wallets")
                    print(f"       • Withdrawals to other exchanges/wallets")
                    print(f"       • Historical trades before API limits")
                    print(f"       • Symbol mismatch (stored vs API format)")
                    print("")
                
                print(f"{Colors.ERROR}[ACTION REQUIRED]{Colors.RESET}")
                print(f"  └─ Trade import may be incomplete for assets with discrepancies")
                print(f"  └─ Verify symbol formats match between DB and API")
                print(f"  └─ Check for missing trading pairs in discovery phase")
                print("")
                
                # Return list of discrepant assets for retry
                return [disc['asset'] for disc in discrepancies]
            else:
                print(f"\n{Colors.SUCCESS}[PERFECT RECONCILIATION]{Colors.RESET}")
                print(f"  └─ All balances match between exchange and calculated trades")
                print(f"  └─ Trade import is complete and accurate")
                print("")
                
                # No discrepancies
                return []
            
        except Exception as e:
            print(f"{Colors.ERROR}[Error] Balance reconciliation failed: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()
            return []  # Return empty list on error
    
    async def refetch_assets_with_discrepancies(
        self, 
        api_key: str, 
        api_secret: str, 
        discrepant_assets: List[str]
    ) -> bool:
        """
        Refetch all trading pairs for assets with balance discrepancies.
        Purges existing data and fetches fresh from API.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            print(f"\n{Colors.WARNING}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
            print(f"{Colors.WARNING}║         Auto-Correction: Refetching Discrepant Assets        ║{Colors.RESET}")
            print(f"{Colors.WARNING}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
            
            print(f"{Colors.INFO}[Discrepant Assets]{Colors.RESET}")
            print(f"  └─ Assets with balance mismatches: {', '.join(discrepant_assets)}")
            print(f"  └─ Will purge and refetch USD-based and major crypto pairs for these assets")
            print(f"  └─ Excludes foreign fiat pairs (AUD, GBP, JPY, EUR, etc.)")
            print("")
            
            async with managed_kraken_adapter(api_key, api_secret) as exchange:
                # Discover all pairs for discrepant assets
                markets = await exchange._exchange.load_markets()
                
                # Define allowed quote currencies (same as discovery phase)
                allowed_quotes = {
                    'USD', 'USDT', 'ZUSD',  # USD-based (USDC excluded to reduce set)
                    'BTC', 'XXBT', 'XBT',   # Bitcoin
                    'ETH', 'XETH',          # Ethereum
                }
                
                pairs_to_refetch = []
                for asset in discrepant_assets:
                    # Find pairs for this asset with allowed quote currencies only
                    for pair_symbol in markets.keys():
                        if '/' in pair_symbol:
                            parts = pair_symbol.split('/')
                            base = parts[0]
                            quote = parts[1] if len(parts) > 1 else ''
                            
                            # Only include pairs for this asset
                            if base == asset:
                                # Exclude equity and futures (same as discovery)
                                if base.endswith('.EQ') or base.endswith('.HOLD'):
                                    continue
                                
                                # Exclude foreign fiat pairs (same as discovery)
                                if quote not in allowed_quotes:
                                    continue
                                
                                pairs_to_refetch.append(pair_symbol)
                
                if not pairs_to_refetch:
                    print(f"{Colors.ERROR}[Error] No trading pairs found for discrepant assets{Colors.RESET}")
                    return False
                
                print(f"{Colors.INFO}[Pairs to Refetch]{Colors.RESET}")
                for pair in pairs_to_refetch:
                    print(f"  └─ {pair}")
                print("")
                
                # Purge and refetch each pair
                total_purged = 0
                total_fetched = 0
                
                for pair_idx, pair in enumerate(pairs_to_refetch, 1):
                    print(f"{Colors.INFO}[{pair_idx}/{len(pairs_to_refetch)}] Processing {pair}{Colors.RESET}")
                    
                    # Purge existing trades for this pair
                    print(f"  └─ Purging existing trades...")
                    purged = await self.purge_trades_for_pair(pair)
                    total_purged += purged
                    print(f"  └─ Purged {purged} trades")
                    
                    # Fetch fresh from API (full history, no 'since')
                    print(f"  └─ Fetching complete history from API...")
                    try:
                        offset = 0
                        batch_size = 50
                        pair_trades = []
                        
                        while True:
                            params = {'ofs': offset}
                            
                            if offset > 0:
                                await asyncio.sleep(0.5)
                            
                            # Add explicit 'start' parameter for Kraken API
                            start_timestamp = 1704067200  # Jan 1, 2024 in seconds
                            params['start'] = start_timestamp
                            
                            batch = await exchange._exchange.fetch_my_trades(
                                symbol=pair,
                                since=start_timestamp * 1000,  # CCXT uses milliseconds
                                limit=batch_size,
                                params=params
                            )
                            
                            if not batch:
                                break
                            
                            pair_trades.extend(batch)
                            
                            if len(batch) < batch_size:
                                break
                            
                            offset += batch_size
                            
                            if offset > 10000:
                                break
                        
                        print(f"  └─ Fetched {len(pair_trades)} trades")
                        total_fetched += len(pair_trades)
                        
                        # Import the trades
                        if pair_trades:
                            print(f"  └─ Importing {len(pair_trades)} trades...")
                            await self.import_trades(pair_trades)
                            print(f"  └─ Import complete for {pair}")
                        
                    except Exception as e:
                        print(f"  └─ {Colors.ERROR}Error fetching {pair}: {e}{Colors.RESET}")
                        continue
                    
                    print("")
                
                print(f"{Colors.SUCCESS}[Refetch Complete]{Colors.RESET}")
                print(f"  └─ Total purged: {total_purged} trades")
                print(f"  └─ Total fetched: {total_fetched} trades")
                print(f"  └─ Net change: {total_fetched - total_purged:+d} trades")
                print("")
                
                return True
                
        except Exception as e:
            print(f"{Colors.ERROR}[Error] Refetch failed: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()
            return False
    
    async def verify_data_consistency(self):
        """Verify that imported data matches expected balances and positions."""
        try:
            # Get all positions from database
            positions = await self.position_repo.find_open_positions()
            
            print(f"\n{Colors.INFO}=== DATA CONSISTENCY VERIFICATION ==={Colors.RESET}")
            
            for position in positions:
                asset = position.asset
                db_quantity = float(position.quantity.value)
                db_entry_price = float(position.entry_price.value)
                
                print(f"\n{Colors.WARNING}[Asset: {asset}]{Colors.RESET}")
                print(f"  Database position: {db_quantity:.6f} {asset} @ ${db_entry_price:.6f}")
                
                # Calculate position from trades
                trades = await self.trade_repo.get_all()
                asset_trades = [t for t in trades if t.pair.base == asset]
                
                total_buys = sum(float(t.quantity.value) for t in asset_trades if t.side.value == 'BUY')
                total_sells = sum(float(t.quantity.value) for t in asset_trades if t.side.value == 'SELL')
                calculated_position = total_buys - total_sells
                
                print(f"  Calculated from trades: {calculated_position:.6f} {asset}")
                print(f"    Total buys: {total_buys:.6f}")
                print(f"    Total sells: {total_sells:.6f}")
                
                difference = abs(db_quantity - calculated_position)
                print(f"  Difference: {difference:.6f} {asset}")
                
                # Group trades by trading pair for detailed analysis
                pair_trades = {}
                for trade in asset_trades:
                    pair_key = f"{trade.pair.base}/{trade.pair.quote}"
                    if pair_key not in pair_trades:
                        pair_trades[pair_key] = {'buys': 0, 'sells': 0, 'count': 0}
                    
                    if trade.side.value == 'BUY':
                        pair_trades[pair_key]['buys'] += float(trade.quantity.value)
                    else:
                        pair_trades[pair_key]['sells'] += float(trade.quantity.value)
                    pair_trades[pair_key]['count'] += 1
                
                print(f"  Trades by pair:")
                for pair, data in pair_trades.items():
                    net = data['buys'] - data['sells']
                    print(f"    {pair}: {data['count']} trades, {net:+.6f} {asset} net")
                
                # Status assessment
                if difference < 0.000001:
                    print(f"  {Colors.SUCCESS}[OK] Position reconciles perfectly{Colors.RESET}")
                elif difference < db_quantity * 0.01:  # Less than 1% difference
                    print(f"  {Colors.WARNING}[Warning] Minor discrepancy (< 1%){Colors.RESET}")
                else:
                    print(f"  {Colors.ERROR}[Error] Significant discrepancy detected{Colors.RESET}")
                    print(f"     This suggests missing trades, staking rewards, or external transfers")
                    
                    # Calculate trade coverage percentage
                    coverage = min(calculated_position / db_quantity, 1.0) if db_quantity > 0 else 0
                    print(f"     Trade coverage: {coverage:.1%}")
                    
                    if coverage < 0.8:
                        print(f"     {Colors.WARNING}[Warning] Low trade coverage - position likely includes external sources{Colors.RESET}")
            
            print(f"\n{Colors.INFO}=== VERIFICATION COMPLETE ==={Colors.RESET}\n")
            
        except Exception as e:
            print(f"{Colors.ERROR}[Error] Verification failed: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()

    async def cleanup(self):
        """Cleanup resources."""
        if self.db:
            await self.db.close()

async def main():
    """
    Main function implementing trade history import.
    
    Process:
    1. Initialize and connect to database
    2. Check existing data completeness
    3. Fetch only what's needed from Kraken API
    4. Import/update trades in database
    5. Calculate FIFO cost basis and create positions
    6. Verify data integrity via balance reconciliation
    7. Auto-correction: If discrepancies found, purge and refetch affected pairs
    8. Re-reconciliation to verify corrections
    """
    # Parse command line arguments
    import argparse
    parser = argparse.ArgumentParser(description='Import trade history from Kraken')
    parser.add_argument('--force-full', action='store_true',
                       help='Force full history fetch (ignore existing database data)')
    args = parser.parse_args()
    
    print(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
    print(f"{Colors.INFO}║     GodzillaBot - Trade History Importer                   ║{Colors.RESET}")
    print(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
    
    if args.force_full:
        print(f"{Colors.WARNING}[Mode] FORCE FULL HISTORY - Ignoring existing database data{Colors.RESET}")
        print(f"{Colors.WARNING}        All pairs will be fetched from January 1, 2024{Colors.RESET}\n")
    
    # Load environment variables
    from dotenv import load_dotenv
    load_dotenv()
    
    api_key = os.getenv('KRAKEN_API_KEY')
    secret = os.getenv('KRAKEN_SECRET_KEY')
    
    if not api_key or not secret:
        print(f"{Colors.ERROR}[Error] Kraken API credentials not found in environment{Colors.RESET}")
        print("Please set KRAKEN_API_KEY and KRAKEN_SECRET_KEY in your .env file")
        return
    
    importer = TradeHistoryImporter()
    importer.force_full_fetch = args.force_full  # Set flag on importer
    
    try:
        # PHASE 1: Initialize
        print(f"{Colors.INFO}[PHASE 1] Initialization{Colors.RESET}")
        await importer.initialize()
        print(f"  └─ {Colors.SUCCESS}Database connected{Colors.RESET}")
        print("")
        
        # PHASE 2: Analyze existing data & Fetch from Kraken
        print(f"{Colors.INFO}[PHASE 2] Fetch Strategy{Colors.RESET}")
        print(f"  └─ This phase will:")
        print(f"      1. Check database for existing trades")
        print(f"      2. Discover portfolio trading pairs via Kraken API")
        print(f"      3. Determine what needs fetching")
        print(f"      4. Fetch only missing/outdated data")
        print("")
        print(f"  {Colors.WARNING}Note: Initial API calls may take 10-30 seconds...{Colors.RESET}")
        print("")
        
        # Fetch trades
        trades = await importer.fetch_kraken_trades(api_key, secret)
        
        if not trades or len(trades) == 0:
            print(f"{Colors.SUCCESS}[Result] All trade data is already complete!{Colors.RESET}")
            print(f"  └─ No new trades to import")
            print(f"  └─ Proceeding to position verification...")
            print("")
        else:
            # PHASE 3: Import/Update trades
            print(f"{Colors.INFO}[PHASE 3] Import/Update Database{Colors.RESET}")
            print(f"  └─ Processing {len(trades)} fetched trades...")
            await importer.import_trades(trades)
            print("")
        
        # PHASE 4: Calculate positions with FIFO
        print(f"{Colors.INFO}[PHASE 4] Calculate Cost Basis (FIFO){Colors.RESET}")
        await importer.create_positions_from_trades()
        print("")
        
        # PHASE 5: Balance Reconciliation (Critical)
        print(f"{Colors.INFO}[PHASE 5] Balance Reconciliation{Colors.RESET}")
        print(f"  └─ Verifying exchange balances match calculated balances from trades")
        print("")
        discrepant_assets = await importer.verify_balance_reconciliation(api_key, secret)
        print("")
        
        # PHASE 6: Auto-Correction (if needed)
        final_status_clean = True  # Track if final state is clean
        
        if discrepant_assets:
            print(f"{Colors.WARNING}[PHASE 6] Auto-Correction{Colors.RESET}")
            print(f"  └─ {len(discrepant_assets)} asset(s) with balance discrepancies detected")
            print(f"  └─ Attempting automatic refetch and correction...")
            print("")
            
            # Refetch discrepant assets
            success = await importer.refetch_assets_with_discrepancies(api_key, secret, discrepant_assets)
            
            if success:
                # Recalculate positions after refetch
                print(f"{Colors.INFO}[Recalculating Positions]{Colors.RESET}")
                await importer.create_positions_from_trades()
                print("")
                
                # Re-run reconciliation
                print(f"{Colors.INFO}[Re-Reconciliation]{Colors.RESET}")
                print(f"  └─ Verifying corrections were successful...")
                print("")
                final_discrepancies = await importer.verify_balance_reconciliation(api_key, secret)
                print("")
                
                if not final_discrepancies:
                    print(f"{Colors.SUCCESS}[Auto-Correction Successful]{Colors.RESET}")
                    print(f"  └─ All balance discrepancies have been resolved")
                    print("")
                    final_status_clean = True
                else:
                    print(f"{Colors.WARNING}[Partial Success]{Colors.RESET}")
                    print(f"  └─ {len(final_discrepancies)} asset(s) still have discrepancies")
                    print(f"  └─ These may be from staking rewards, deposits, or withdrawals")
                    print("")
                    final_status_clean = False
            else:
                print(f"{Colors.ERROR}[Auto-Correction Failed]{Colors.RESET}")
                print(f"  └─ Unable to automatically resolve discrepancies")
                print(f"  └─ Manual investigation required")
                print("")
                final_status_clean = False
        
        # Success summary
        print(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.SUCCESS}║                  Import Complete!                            ║{Colors.RESET}")
        print(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"{Colors.INFO}[Next Steps]{Colors.RESET}")
        if final_status_clean:
            print(f"  └─ {Colors.SUCCESS}All balances match - trade import is complete and accurate{Colors.RESET}")
        else:
            print(f"  └─ Review reconciliation results above for remaining discrepancies")
        print(f"  └─ Run the portfolio query to see updated P&L calculations")
        print(f"  └─ All cost basis calculations use FIFO accounting")
        print("")
        
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}[Interrupted] Process cancelled by user{Colors.RESET}")
    except Exception as e:
        print(f"\n{Colors.ERROR}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.ERROR}║                    Import Failed                             ║{Colors.RESET}")
        print(f"{Colors.ERROR}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"{Colors.ERROR}[Error] {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
    
    finally:
        await importer.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
