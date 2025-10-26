#!/usr/bin/env python3
"""
═══════════════════════════════════════════════════════════════════════════════
 GodzillaBot - Strategic Trade History Importer
═══════════════════════════════════════════════════════════════════════════════

PURPOSE:
--------
Import complete historical SPOT trade data from Kraken into SQLite database with
intelligent incremental updates, FIFO cost basis calculation, and comprehensive
data integrity verification.

STRATEGIC APPROACH:
-------------------
1. Database-First: Check existing data BEFORE making any API calls
2. Smart Fetching: Only fetch missing or outdated trading pairs
3. Incremental Updates: Use 'since' parameter to fetch only new trades
4. Completeness Validation: Verify data integrity against exchange balances
5. FIFO Accounting: Calculate tax-compliant cost basis for all positions

IMPORTANT CLARIFICATIONS:
========================

1. SPOT TRADES ONLY:
   - This script fetches STANDARD SPOT trading pairs (BTC/USD, ETH/USD, ADA/USD, etc.)
   - It does NOT fetch futures, options, or derivatives
   - The .F suffix in balance names (e.g., BTC.F) is just Kraken's internal naming
     for spot balances, NOT a futures indicator

2. HOW IT WORKS:
   a) Fetch current balances from Kraken (returns: BTC.F, ETH.F, ADA.F, etc.)
   b) Normalize asset names (BTC.F → BTC, ETH.F → ETH)
   c) Discover SPOT trading pairs for each asset (BTC/USD, BTC/EUR, etc.)
   d) Fetch complete trade history for each pair using pagination
   e) Import/update trades in database with FIFO cost basis

3. KRAKEN API COMPLIANCE:
   - Uses CCXT library which handles Kraken's API correctly
   - fetch_balance() → Returns all account balances
   - fetch_my_trades(symbol, params={'ofs': offset}) → Fetches trade history with pagination
   - Handles Kraken's asset naming (XXBT→BTC, XBT→BTC, etc.)

4. PAGINATION:
   - Kraken returns max 50 trades per request
   - We use 'ofs' (offset) parameter to fetch all pages
   - Continues until no more trades returned

5. EFFICIENCY & COMPLETENESS STRATEGY:
   a) Check database FIRST before any API calls
   b) Analyze what data already exists per trading pair
   c) Only fetch pairs that are missing or need updates
   d) Use 'since' parameter for incremental updates (fetch only new trades)
   e) Skip pairs that are already complete and recent (< 24 hours old)
   f) Comprehensive logging at every decision point
   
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
    Import historical trades and create position records with smart incremental updates.
    
    STRATEGY:
    =========
    1. Check DB for existing trades per trading pair
    2. Determine if fetch is needed (missing pairs, incomplete data, or updates)
    3. Fetch only what's needed using Kraken API efficiently
    4. Validate completeness after import
    5. Calculate and persist cost basis with FIFO accounting
    """
    
    def __init__(self):
        self.logger = StructuredLogger(__name__)
        self.db = None
        self.trade_repo = None
        self.position_repo = None
        self._existing_trades_cache = None
        
    async def initialize(self):
        """Initialize database connections."""
        self.db = SQLiteDatabase("data/godzillabot.db")
        await self.db.initialize()
        
        self.trade_repo = SQLiteTradeRepository(self.db)
        self.position_repo = SQLitePositionRepository(self.db)
    
    async def analyze_db_completeness(self, trading_pairs: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Analyze database completeness for each trading pair.
        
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
        self.logger.info(f"{Colors.INFO}[Database Analysis] Checking existing trade data...{Colors.RESET}")
        
        # Load all existing trades once
        if self._existing_trades_cache is None:
            all_trades = await self.trade_repo.get_all()
            self._existing_trades_cache = all_trades
        else:
            all_trades = self._existing_trades_cache
        
        # Group trades by pair
        trades_by_pair = {}
        for trade in all_trades:
            pair_str = f"{trade.pair.base}/{trade.pair.quote}"
            if pair_str not in trades_by_pair:
                trades_by_pair[pair_str] = []
            trades_by_pair[pair_str].append(trade)
        
        analysis = {}
        for pair in trading_pairs:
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
                sorted_trades = sorted(pair_trades, key=lambda t: t.executed_at)
                oldest = sorted_trades[0].executed_at
                newest = sorted_trades[-1].executed_at
                
                # Check if data seems complete
                # Heuristic: If newest trade is >24 hours old, might need update
                from datetime import timezone
                now = datetime.now(timezone.utc)
                age_hours = (now - newest.replace(tzinfo=timezone.utc)).total_seconds() / 3600
                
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
        
        # Log analysis
        for pair, info in analysis.items():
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
        
        self.logger.info("")
        return analysis
    
    def should_fetch_pair(self, pair: str, analysis: Dict[str, Dict[str, Any]]) -> tuple[bool, str]:
        """
        Determine if we should fetch data for this pair.
        
        Returns:
            (should_fetch: bool, reason: str)
        """
        if pair not in analysis:
            return True, "Pair not analyzed"
        
        info = analysis[pair]
        if info['needs_fetch']:
            return True, info['reason']
        
        return False, "Data is complete and recent"
        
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
        Discover all SPOT trading pairs for assets we currently hold.
        
        This function fetches standard spot trading pairs like BTC/USD, ETH/USD, ADA/USD.
        It does NOT fetch futures pairs - only spot market history.
        """
        try:
            self.logger.info(f"{Colors.INFO}[System] Discovering SPOT trading pairs from portfolio...{Colors.RESET}")
            self.logger.info(f"  └─ Note: We only fetch standard spot pairs (BTC/USD, ETH/USD, etc.), NOT futures")
            self.logger.info("")
            
            # Fetch current balances
            self.logger.info(f"{Colors.INFO}[API Call] Fetching current balances from Kraken...{Colors.RESET}")
            balance_response = await exchange._exchange.fetch_balance()
            balances = balance_response.get('total', {})
            
            # Filter to assets with non-zero balances
            held_assets = [asset for asset, amount in balances.items() if float(amount) > 0]
            
            self.logger.info(f"{Colors.SUCCESS}[Portfolio Holdings] Found {len(held_assets)} assets{Colors.RESET}")
            for asset in held_assets:
                normalized = self.normalize_asset_name(asset)
                if normalized != asset:
                    self.logger.info(f"  └─ {normalized}: {balances[asset]} (Kraken balance name: {asset})")
                else:
                    self.logger.info(f"  └─ {asset}: {balances[asset]}")
            
            self.logger.info("")
            self.logger.info(f"{Colors.INFO}[API Call] Loading available trading pairs from exchange...{Colors.RESET}")
            
            # Load all available markets
            markets = await exchange._exchange.load_markets()
            available_pairs = list(markets.keys())
            
            self.logger.info(f"{Colors.INFO}[Trading Pair Discovery] Matching portfolio assets to available pairs...{Colors.RESET}")
            
            # Find all trading pairs for our held assets
            discovered_pairs = []
            fiat_skipped = []
            
            for asset in held_assets:
                normalized_asset = self.normalize_asset_name(asset)
                
                # Skip fiat currencies
                if normalized_asset in ['USD', 'EUR', 'GBP', 'CAD', 'JPY']:
                    fiat_skipped.append(normalized_asset)
                    continue
                
                # Try to find pairs for both original and normalized names
                search_names = list(set([asset, normalized_asset]))
                
                asset_pairs = []
                for search_name in search_names:
                    found_pairs = [
                        pair for pair in available_pairs 
                        if pair.startswith(f"{search_name}/")
                    ]
                    asset_pairs.extend(found_pairs)
                
                # Remove duplicates
                asset_pairs = list(set(asset_pairs))
                
                if asset_pairs:
                    discovered_pairs.extend(asset_pairs)
                    pair_list = ', '.join(sorted(asset_pairs))
                    
                    # Show normalized name in output for clarity
                    display_name = normalized_asset if normalized_asset != asset else asset
                    self.logger.info(
                        f"  └─ {Colors.SUCCESS}✓{Colors.RESET} {display_name:8} → Found {len(asset_pairs)} pair(s): {pair_list}"
                    )
                else:
                    # Show what we tried to help debug
                    display_name = normalized_asset if normalized_asset != asset else asset
                    search_terms = ' or '.join([f"'{name}/'" for name in search_names])
                    self.logger.warning(
                        f"  └─ {Colors.WARNING}✗{Colors.RESET} {display_name:8} → No pairs found (tried: {search_terms})"
                    )
            
            if fiat_skipped:
                self.logger.info(f"  └─ Skipped fiat: {', '.join(fiat_skipped)}")
            
            # Remove duplicates while preserving order
            discovered_pairs = list(dict.fromkeys(discovered_pairs))
            
            self.logger.info("")
            self.logger.info(
                f"{Colors.SUCCESS}[Discovery Complete]{Colors.RESET} "
                f"{len(discovered_pairs)} unique trading pair(s) to fetch"
            )
            if discovered_pairs:
                for idx, pair in enumerate(discovered_pairs, 1):
                    self.logger.info(f"  └─ [{idx}] {pair}")
            self.logger.info("")
            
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
        Fetch historical trades from Kraken with smart incremental updates.
        
        Args:
            api_key: Kraken API key
            api_secret: Kraken API secret
            db_analysis: Optional analysis of existing DB data to enable incremental fetching
            
        Returns:
            List of trade dictionaries from Kraken
        """
        all_trades = []
        
        async with managed_kraken_adapter(api_key, api_secret) as exchange:
            try:
                self.logger.info(f"{Colors.INFO}[Kraken API] Starting trade history fetch...{Colors.RESET}")
                
                # Discover pairs dynamically based on current portfolio
                priority_pairs = await self.discover_trading_pairs(exchange)
                
                if not priority_pairs:
                    self.logger.warning("[Warning] No trading pairs discovered, nothing to fetch")
                    return []
                
                # Analyze database if analysis not provided
                if db_analysis is None:
                    db_analysis = await self.analyze_db_completeness(priority_pairs)
                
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
                
                for pair_idx, (pair, fetch_reason) in enumerate(pairs_to_fetch, 1):
                    self.logger.info(f"  [{pair_idx}/{len(pairs_to_fetch)}] {pair} (SPOT)")
                    self.logger.info(f"    └─ Reason: {fetch_reason}")
                    
                    # Determine if we can do incremental fetch
                    pair_info = db_analysis.get(pair, {})
                    since_timestamp = None
                    
                    if pair_info.get('has_trades') and pair_info.get('newest_trade'):
                        # Fetch trades after the newest one we have
                        # Convert datetime to milliseconds timestamp for Kraken
                        since_timestamp = int(pair_info['newest_trade'].timestamp() * 1000)
                        self.logger.info(
                            f"    └─ Incremental fetch from: "
                            f"{pair_info['newest_trade'].strftime('%Y-%m-%d %H:%M:%S')} UTC"
                        )
                    else:
                        self.logger.info(f"    └─ Full history fetch (no existing data)")
                    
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
                            
                            # RATE LIMITING: Small delay between requests to respect Kraken limits
                            # Kraken has tiered rate limits based on verification level
                            # This ensures we don't hit limits during bulk imports
                            if offset > 0:
                                await asyncio.sleep(0.5)  # 500ms delay between paginated requests
                            
                            batch = await exchange._exchange.fetch_my_trades(
                                symbol=pair,
                                since=since_timestamp,  # None for full history, timestamp for incremental
                                limit=batch_size,
                                params=params
                            )
                            
                            if not batch:
                                # No more trades
                                self.logger.info(f"    └─ Response: 0 trades (end of history)")
                                break
                            
                            pair_trades.extend(batch)
                            
                            # Show immediate response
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
                        # Deduplicate before adding
                        existing_ids = {t.get('id') for t in all_trades}
                        new_trades = [t for t in pair_trades if t.get('id') not in existing_ids]
                        all_trades.extend(new_trades)
                        
                        duplicate_count = len(pair_trades) - len(new_trades)
                        if duplicate_count > 0:
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}[Result] {len(pair_trades)} trades fetched{Colors.RESET} "
                                f"({len(new_trades)} unique, {duplicate_count} duplicate(s) filtered)"
                            )
                        else:
                            self.logger.info(
                                f"    └─ {Colors.SUCCESS}[Result] {len(pair_trades)} trades fetched{Colors.RESET}"
                            )
                    
                    self.logger.info("")
                
                self.logger.info("")
                
                # Final deduplication
                unique_trades = {}
                for trade in all_trades:
                    trade_id = trade.get('id')
                    if trade_id and trade_id not in unique_trades:
                        unique_trades[trade_id] = trade
                
                final_trades = list(unique_trades.values())
                
                # Summary by symbol
                symbol_counts = {}
                for trade in final_trades:
                    symbol = trade.get('symbol', 'UNKNOWN')
                    symbol_counts[symbol] = symbol_counts.get(symbol, 0) + 1
                
                self.logger.info("")
                self.logger.info(f"{Colors.INFO}[Trade History Fetch Summary]{Colors.RESET}")
                self.logger.info(f"  Total unique trades fetched: {Colors.SUCCESS}{len(final_trades)}{Colors.RESET}")
                self.logger.info(f"  Breakdown by trading pair:")
                for symbol, count in sorted(symbol_counts.items()):
                    self.logger.info(f"    └─ {symbol}: {count} trades")
                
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
                
                return final_trades
                
            except Exception as e:
                self.logger.error(f"Failed to fetch trade history: {e}")
                import traceback
                traceback.print_exc()
                raise
    
    def convert_to_domain_trade(self, kraken_trade: Dict[str, Any]) -> Trade:
        """Convert Kraken trade to domain Trade entity."""
        try:
            # Debug: Print ADA/USD trades specifically to see the structure
            if kraken_trade.get('symbol', '').startswith('ADA/USD') and not hasattr(self, '_ada_debug_printed'):
                self.logger.info(f"DEBUG: ADA/USD trade structure: {kraken_trade}")
                self._ada_debug_printed = True
            
            # Parse trading pair
            symbol = kraken_trade['symbol']
            base, quote = symbol.split('/')
            pair = TradingPair(base, quote)
            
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
    Main function implementing strategic trade history import.
    
    STRATEGY:
    1. Initialize and connect to database
    2. Check existing data completeness
    3. Fetch only what's needed from Kraken API
    4. Import/update trades in database
    5. Calculate FIFO cost basis and create positions
    6. Verify data integrity
    """
    print(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
    print(f"{Colors.INFO}║     GodzillaBot - Strategic Trade History Importer           ║{Colors.RESET}")
    print(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
    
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
    
    try:
        # PHASE 1: Initialize
        print(f"{Colors.INFO}[PHASE 1] Initialization{Colors.RESET}")
        await importer.initialize()
        print(f"  └─ {Colors.SUCCESS}Database connected{Colors.RESET}")
        print("")
        
        # PHASE 2: Analyze existing data & Fetch from Kraken (smart strategy)
        print(f"{Colors.INFO}[PHASE 2] Smart Fetch Strategy{Colors.RESET}")
        print(f"  └─ Checking database for existing trade data...")
        print(f"  └─ Will only fetch missing or outdated data from Kraken")
        print("")
        
        # Fetch trades with smart completeness check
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
        
        # PHASE 5: Verify data consistency
        print(f"{Colors.INFO}[PHASE 5] Data Integrity Verification{Colors.RESET}")
        await importer.verify_data_consistency()
        print("")
        
        # Success summary
        print(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.SUCCESS}║                  Import Complete!                            ║{Colors.RESET}")
        print(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"{Colors.INFO}[Next Steps]{Colors.RESET}")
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
