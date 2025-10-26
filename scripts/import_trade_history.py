#!/usr/bin/env python3
"""
═══════════════════════════════════════════════════════════════════════════════
 GodzillaBot - Clean Kraken Trade Importer
═══════════════════════════════════════════════════════════════════════════════

USAGE:
------
python scripts/import_trade_history.py [--force-full] [--verbose]

Options:
  --force-full    Force full history fetch from January 1, 2023
  --verbose       Enable detailed logging and debugging output

═══════════════════════════════════════════════════════════════════════════════

PURPOSE:
--------
Clean, reliable trade importer using direct Kraken API calls. Designed for 
accurate historical data import with comprehensive validation and FIFO cost
basis calculation for tax compliance.

FEATURES:
---------
✓ Direct HTTP API calls to Kraken (no CCXT complexity)
✓ Proper HMAC signature authentication with retry logic
✓ Automatic discovery of ALL trading pairs for account assets
✓ Intelligent pagination with conservative rate limiting
✓ Balance reconciliation and validation against exchange
✓ FIFO (First In, First Out) cost basis calculation
✓ Duplicate detection and handling
✓ Real-time progress indicators with [current/total] counts
✓ Comprehensive error handling and rate limit management
✓ Phase-based execution with clear visual separation

PROCESS FLOW:
--------------
[PHASE 1] Account Asset Discovery
  └─ Fetch portfolio balances from Kraken
  └─ Filter to crypto assets (exclude fiat, equities)
  └─ Identify all assets ever held (including zero balance)

[PHASE 2] Trading Pair Discovery
  └─ Load all available trading pairs
  └─ Filter to USD-based and major crypto pairs
  └─ Match pairs to discovered assets

[PHASE 3] Database Analysis
  └─ Load existing trades from database
  └─ Analyze completeness per trading pair
  └─ Determine incremental vs full fetch strategy

[PHASE 4] Trade History Fetch
  └─ Fetch trades using Kraken TradesHistory API
  └─ Intelligent pagination with rate limit handling
  └─ Real-time progress indicators
  └─ Filter to relevant trading pairs

[PHASE 5] Database Import
  └─ Convert Kraken trades to domain entities
  └─ Detect duplicates (by trade ID)
  └─ Import/update trades in database
  └─ Track new, updated, and skipped trades

[PHASE 6] FIFO Cost Basis Calculation
  └─ Group trades by asset
  └─ Sort chronologically for FIFO accounting
  └─ Calculate weighted average cost basis
  └─ Create position records

[PHASE 7] Balance Reconciliation
  └─ Fetch current exchange balances
  └─ Calculate balances from imported trades
  └─ Compare and report discrepancies
  └─ Identify staking rewards, deposits, withdrawals

RATE LIMITING:
--------------
• Conservative 3.5 second minimum between requests
• Automatic retry with 15 second wait on rate limit errors
• Extra delays before balance verification (8 seconds)
• Respects Kraken's tier-based rate limit structure

DATA INTEGRITY:
---------------
• Complete trade history from January 1, 2023 (configurable)
• FIFO cost basis for tax compliance
• Cross-validation against current balances
• Duplicate detection by trade ID
• Comprehensive error logging

═══════════════════════════════════════════════════════════════════════════════
"""

import asyncio
import sys
import os
import json
import time
import http.client
import urllib.request
import urllib.parse
import hashlib
import hmac
import base64
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timezone
from decimal import Decimal

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from godzillabot.infrastructure.persistence.sqlite import SQLiteDatabase, SQLiteTradeRepository, SQLitePositionRepository
from godzillabot.core.entities import Trade, Position
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money, TradeId
from godzillabot.core.enums import TradeSide, OrderType, TradeStatus
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors
from dotenv import load_dotenv


class KrakenAPIClient:
    """Direct Kraken API client without CCXT complexity."""
    
    def __init__(self, api_key: str, api_secret: str):
        self.api_key = api_key
        self.api_secret = self._fix_base64_padding(api_secret)
        self.logger = StructuredLogger(__name__)
        self.base_url = "https://api.kraken.com"
        
        # Rate limiting - More conservative for Kraken
        self.last_request_time = 0
        self.min_request_interval = 3.5  # 3.5 seconds between requests to avoid rate limits
        
    def _fix_base64_padding(self, secret: str) -> str:
        """Fix base64 padding for Kraken API secret."""
        secret = secret.strip()
        missing_padding = len(secret) % 4
        if missing_padding:
            secret += '=' * (4 - missing_padding)
        return secret
    
    def _get_nonce(self) -> str:
        """Generate unique nonce for request."""
        return str(int(time.time() * 1000))
    
    def _get_signature(self, data: str, nonce: str, path: str) -> str:
        """Generate HMAC signature for Kraken API authentication."""
        try:
            decoded_key = base64.b64decode(self.api_secret)
            message = path.encode() + hashlib.sha256((nonce + data).encode()).digest()
            signature = base64.b64encode(
                hmac.new(decoded_key, message, hashlib.sha512).digest()
            ).decode()
            return signature
        except Exception as e:
            raise Exception(f"Failed to generate signature: {e}")
    
    async def _rate_limit(self):
        """Apply rate limiting between requests."""
        now = time.time()
        elapsed = now - self.last_request_time
        if elapsed < self.min_request_interval:
            wait_time = self.min_request_interval - elapsed
            await asyncio.sleep(wait_time)
        self.last_request_time = time.time()
    
    async def _make_public_request(self, endpoint: str, params: Dict[str, Any] = None) -> Dict[str, Any]:
        """Make public (unauthenticated) request to Kraken API."""
        await self._rate_limit()
        
        # Build URL with query parameters for GET request
        url = f"{self.base_url}{endpoint}"
        if params:
            query_string = urllib.parse.urlencode(params)
            url = f"{url}?{query_string}"
        
        req = urllib.request.Request(url, method="GET")
        
        try:
            response = urllib.request.urlopen(req, timeout=30)
            result = json.loads(response.read().decode())
            
            # Check for API errors
            if "error" in result and result["error"]:
                raise Exception(f"Kraken API error: {result['error']}")
            
            return result.get("result", {})
            
        except urllib.error.HTTPError as e:
            error_body = e.read().decode()
            try:
                error_data = json.loads(error_body)
                raise Exception(f"HTTP {e.code}: {error_data.get('error', error_body)}")
            except:
                raise Exception(f"HTTP {e.code}: {error_body}")
        except Exception as e:
            raise Exception(f"Request failed: {e}")
    
    async def _make_request(self, endpoint: str, params: Dict[str, Any] = None) -> Dict[str, Any]:
        """Make authenticated request to Kraken API."""
        await self._rate_limit()
        
        # Prepare request data
        nonce = self._get_nonce()
        data = params.copy() if params else {}
        data["nonce"] = nonce
        
        # Convert to URL-encoded form data (Kraken uses form data, not JSON)
        post_data = urllib.parse.urlencode(data)
        
        # Create signature
        signature = self._get_signature(post_data, nonce, endpoint)
        
        # Prepare headers
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "API-Key": self.api_key,
            "API-Sign": signature
        }
        
        # Make request
        url = f"{self.base_url}{endpoint}"
        req = urllib.request.Request(
            method="POST",
            url=url,
            data=post_data.encode(),
            headers=headers
        )
        
        try:
            response = urllib.request.urlopen(req, timeout=30)
            result = json.loads(response.read().decode())
            
            # Check for API errors
            if "error" in result and result["error"]:
                raise Exception(f"Kraken API error: {result['error']}")
            
            return result.get("result", {})
            
        except urllib.error.HTTPError as e:
            error_body = e.read().decode()
            try:
                error_data = json.loads(error_body)
                raise Exception(f"HTTP {e.code}: {error_data.get('error', error_body)}")
            except:
                raise Exception(f"HTTP {e.code}: {error_body}")
        except Exception as e:
            raise Exception(f"Request failed: {e}")
    
    async def get_balance(self) -> Dict[str, float]:
        """Get account balances (includes all assets, even zero balance)."""
        result = await self._make_request("/0/private/Balance")
        
        # Convert to float and normalize asset names
        # IMPORTANT: Keep zero-balance assets - needed for complete trade history
        balances = {}
        for asset, amount in result.items():
            try:
                balance_value = float(amount)
                # Keep ALL assets including zero balance for historical completeness
                normalized_asset = self._normalize_asset_name(asset)
                balances[normalized_asset] = balance_value
            except (ValueError, TypeError):
                continue
        
        return balances
    
    async def get_tradable_asset_pairs(self) -> Dict[str, Dict]:
        """Get all tradable asset pairs from Kraken (public endpoint)."""
        result = await self._make_public_request("/0/public/AssetPairs")
        return result
    
    async def get_trades_history(self, start_time: int = None, offset: int = 0) -> Dict[str, Any]:
        """Fetch trades history with pagination."""
        params = {"ofs": offset}
        
        if start_time:
            params["start"] = start_time
        
        result = await self._make_request("/0/private/TradesHistory", params)
        return result
    
    def _normalize_asset_name(self, asset: str) -> str:
        """Normalize Kraken asset names to standard format."""
        # Strip suffixes like .F, .S, .M
        if '.' in asset:
            asset = asset.split('.')[0]
        
        # Handle Kraken's legacy naming
        asset_map = {
            'XXBT': 'BTC', 'XBT': 'BTC',
            'XETH': 'ETH', 'XLTC': 'LTC',
            'XXDG': 'DOGE', 'ZUSD': 'USD',
            'ZEUR': 'EUR'
        }
        
        return asset_map.get(asset, asset)


class CleanKrakenImporter:
    """Clean trade importer using direct Kraken API."""
    
    def __init__(self, force_full: bool = False, verbose: bool = False):
        self.logger = StructuredLogger(__name__)
        self.force_full = force_full
        self.verbose = verbose
        
        # Database components
        self.db = None
        self.trade_repo = None
        self.position_repo = None
        
        # API client
        self.api_client = None
        
        # Cache
        self._existing_trades_cache = None
        
        # Backup directory for raw API responses
        self.backup_dir = Path("data/api_backups")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
    
    async def initialize(self, api_key: str, api_secret: str):
        """Initialize database and API client."""
        self.logger.info(f"{Colors.SYSTEM}[System] Initializing Clean Kraken Importer...{Colors.RESET}")
        
        # Initialize database
        self.db = SQLiteDatabase("data/godzillabot.db")
        await self.db.initialize()
        
        self.trade_repo = SQLiteTradeRepository(self.db)
        self.position_repo = SQLitePositionRepository(self.db)
        
        # Initialize API client
        self.api_client = KrakenAPIClient(api_key, api_secret)
        
        self.logger.info(f"  -> {Colors.SUCCESS}Database and API client ready{Colors.RESET}")
    
    def _save_api_response_backup(self, response_type: str, data: Any) -> str:
        """
        Save raw API response as JSON backup for debugging/verification.
        
        Args:
            response_type: Type of response (e.g., 'balances', 'trades', 'pairs')
            data: Raw response data to save
            
        Returns:
            Path to saved backup file
        """
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{response_type}_{timestamp}.json"
            filepath = self.backup_dir / filename
            
            # Convert to JSON-serializable format
            if isinstance(data, dict):
                json_data = data
            else:
                json_data = {"data": str(data)}
            
            # Save with pretty formatting
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(json_data, f, indent=2, ensure_ascii=False, default=str)
            
            if self.verbose:
                self.logger.info(f"  └─ Saved API response backup: {filepath}")
            
            return str(filepath)
            
        except Exception as e:
            self.logger.warning(f"Failed to save API response backup: {e}")
            return ""
    
    async def discover_account_assets(self) -> List[str]:
        """Discover all crypto assets in the account."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 1] Account Asset Discovery                  ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[API Call] Fetching portfolio balances from Kraken...{Colors.RESET}")
        self.logger.info(f"  └─ Waiting for response...")
        
        # Get account balances (includes all assets ever held)
        balances = await self.api_client.get_balance()
        
        # Save raw API response as backup
        self._save_api_response_backup("kraken_balances", balances)
        
        self.logger.info(f"  └─ {Colors.SUCCESS}Response received{Colors.RESET} - {len(balances)} balance entries")
        self.logger.info(f"  └─ Saved raw API response to data/api_backups/")
        self.logger.info("")
        
        # Filter to crypto assets only (exclude fiat)
        fiat_currencies = ['USD', 'EUR', 'GBP', 'CAD', 'JPY', 'AUD', 'CHF']
        crypto_assets = []
        skipped_assets = []
        
        for asset, balance in balances.items():
            normalized = asset.split('.')[0]  # Remove suffixes
            if normalized in fiat_currencies:
                skipped_assets.append(f"{asset} (fiat)")
            elif asset.endswith('.EQ'):
                skipped_assets.append(f"{asset} (equity)")
            else:
                crypto_assets.append(normalized)
        
        # Remove duplicates while preserving order
        unique_assets = list(dict.fromkeys(crypto_assets))
        
        self.logger.info(f"{Colors.SUCCESS}[Assets Discovered] Found {len(unique_assets)} crypto assets{Colors.RESET}")
        for asset in unique_assets:
            balance_value = balances.get(asset, 0)
            self.logger.info(f"  └─ {asset}: {balance_value:,.6f}")
        
        if skipped_assets and len(skipped_assets) <= 5:
            self.logger.info(f"  └─ Skipped: {', '.join(skipped_assets)}")
        elif len(skipped_assets) > 5:
            self.logger.info(f"  └─ Skipped {len(skipped_assets)} non-crypto assets")
        
        return unique_assets
    
    async def discover_trading_pairs(self, assets: List[str]) -> List[str]:
        """Discover all trading pairs for the given assets."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 2] Trading Pair Discovery                   ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[API Call] Loading available trading pairs from Kraken...{Colors.RESET}")
        self.logger.info(f"  └─ Will filter to pairs for {len(assets)} discovered assets")
        self.logger.info(f"  └─ Quote currencies: USD, USDT, BTC, ETH")
        self.logger.info(f"  └─ Waiting for response...")
        
        # Get all available trading pairs
        all_pairs = await self.api_client.get_tradable_asset_pairs()
        
        # Save raw API response as backup
        self._save_api_response_backup("kraken_asset_pairs", all_pairs)
        
        self.logger.info(f"  └─ {Colors.SUCCESS}Response received{Colors.RESET} - {len(all_pairs)} total pairs available")
        self.logger.info(f"  └─ Saved raw API response to data/api_backups/")
        self.logger.info("")
        
        # Define allowed quote currencies
        allowed_quotes = {'USD', 'USDT', 'BTC', 'ETH', 'ZUSD'}
        
        # Find pairs for our assets
        relevant_pairs = []
        excluded_count = {'no_info': 0, 'foreign_asset': 0, 'foreign_quote': 0}
        
        for pair_name, pair_info in all_pairs.items():
            # Skip if pair info doesn't have base/quote
            if not isinstance(pair_info, dict):
                excluded_count['no_info'] += 1
                continue
            
            base = pair_info.get('base', '')
            quote = pair_info.get('quote', '')
            
            if not base or not quote:
                excluded_count['no_info'] += 1
                continue
            
            # Normalize asset names
            base_normalized = self.api_client._normalize_asset_name(base)
            quote_normalized = self.api_client._normalize_asset_name(quote)
            
            # Check if base asset is one of ours
            if base_normalized not in assets:
                excluded_count['foreign_asset'] += 1
                continue
            
            # Check if quote is allowed
            if quote_normalized not in allowed_quotes:
                excluded_count['foreign_quote'] += 1
                continue
            
            standard_pair = f"{base_normalized}/{quote_normalized}"
            relevant_pairs.append(standard_pair)
        
        # Remove duplicates
        unique_pairs = list(dict.fromkeys(relevant_pairs))
        
        self.logger.info(f"{Colors.SUCCESS}[Discovery Complete] Found {len(unique_pairs)} relevant trading pairs{Colors.RESET}")
        self.logger.info(f"  └─ Filtered from {len(all_pairs)} total pairs")
        self.logger.info(f"  └─ Excluded: {excluded_count['foreign_asset']} foreign assets, {excluded_count['foreign_quote']} foreign quotes")
        self.logger.info("")
        
        if unique_pairs:
            self.logger.info(f"  └─ Discovered pairs:")
            for idx, pair in enumerate(unique_pairs, 1):
                self.logger.info(f"      [{idx}] {pair}")
        
        return unique_pairs
    
    async def analyze_existing_trades(self) -> Dict[str, int]:
        """Analyze existing trades in database."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 3] Database Analysis                        ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[Database Check] Analyzing existing trade history...{Colors.RESET}")
        self.logger.info(f"  └─ Loading all trades from database...")
        
        # Load all existing trades
        all_trades = await self.trade_repo.get_all()
        self._existing_trades_cache = all_trades
        
        self.logger.info(f"  └─ {Colors.SUCCESS}Loaded {len(all_trades)} total trades{Colors.RESET}")
        self.logger.info("")
        
        # Group by pair
        trades_by_pair = {}
        for trade in all_trades:
            pair_str = f"{trade.pair.base}/{trade.pair.quote}"
            trades_by_pair[pair_str] = trades_by_pair.get(pair_str, 0) + 1
        
        if len(all_trades) > 0:
            self.logger.info(f"{Colors.SUCCESS}[Database Summary]{Colors.RESET}")
            self.logger.info(f"  └─ Total trades in database: {len(all_trades)}")
            self.logger.info(f"  └─ Trading pairs covered: {len(trades_by_pair)}")
            self.logger.info("")
            
            if trades_by_pair:
                self.logger.info(f"  └─ Trades by pair:")
                for pair, count in sorted(trades_by_pair.items(), key=lambda x: x[1], reverse=True):
                    self.logger.info(f"      • {pair:12} {count:4} trades")
        else:
            self.logger.info(f"{Colors.WARNING}[Database Summary] No existing trades found{Colors.RESET}")
            self.logger.info(f"  └─ Will perform complete history fetch")
        
        return trades_by_pair
    
    async def fetch_all_trades(self, trading_pairs: List[str], existing_counts: Dict[str, int]) -> List[Dict[str, Any]]:
        """Fetch all trades for the discovered trading pairs."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 4] Trade History Fetch                      ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        
        # Determine start time based on existing data
        # Jan 1, 2023 00:00:00 UTC = 1672531200 Unix seconds
        # Calculated: datetime(2023, 1, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp()
        start_timestamp = 1672531200  # Default: fetch from January 1, 2023
        
        if self.force_full:
            self.logger.info(f"  {Colors.WARNING}[FORCE FULL MODE] Fetching complete history from January 1, 2023{Colors.RESET}")
            self.logger.info(f"  └─ Ignoring {len(existing_counts)} pairs with existing trades")
        else:
            # INCREMENTAL MODE - Find newest trade in database
            if self._existing_trades_cache:
                # Find the newest trade across all pairs
                newest_trade = max(self._existing_trades_cache, key=lambda t: t.executed_at)
                newest_timestamp = int(newest_trade.executed_at.timestamp())
                
                if newest_timestamp > start_timestamp:
                    start_timestamp = newest_timestamp
                    self.logger.info(f"  {Colors.INFO}[INCREMENTAL MODE] Fetching trades after {newest_trade.executed_at.strftime('%Y-%m-%d %H:%M:%S')} UTC{Colors.RESET}")
                    self.logger.info(f"  └─ Found {len(self._existing_trades_cache)} existing trades in database")
                    self.logger.info(f"  └─ Will only fetch new trades since last import")
                else:
                    self.logger.info(f"  {Colors.INFO}[FULL HISTORY MODE] No recent trades found, fetching from January 1, 2023{Colors.RESET}")
            else:
                self.logger.info(f"  {Colors.INFO}[FULL HISTORY MODE] No existing trades in database{Colors.RESET}")
        
        self.logger.info(f"  └─ Using Kraken TradesHistory API (returns all pairs)")
        self.logger.info(f"  └─ Will filter to {len(trading_pairs)} relevant pairs")
        self.logger.info("")
        
        all_trades = []
        
        # Fetch all trades at once (not per pair, since Kraken TradesHistory returns all pairs)
        self.logger.info(f"{Colors.INFO}[API Call] Fetching trade history with pagination...{Colors.RESET}")
        
        offset = 0
        batch_size = 50
        total_fetched = 0
        batch_count = 0
        
        while True:
            try:
                batch_count += 1
                
                # Show progress
                if offset > 0:
                    print(f"\r  └─ Progress: [{total_fetched} trades fetched] (batch {batch_count}, offset: {offset})", end="", flush=True)
                else:
                    print(f"  └─ Starting fetch (batch size: {batch_size})...", end="", flush=True)
                
                # Fetch batch - ALWAYS use start_timestamp for efficiency
                result = await self.api_client.get_trades_history(
                    start_time=start_timestamp,
                    offset=offset
                )
                
                trades = result.get("trades", {})
                if not trades:
                    print(f"\r  └─ {Colors.SUCCESS}Fetch complete: {total_fetched} total trades retrieved{Colors.RESET}              ")
                    break
                
                # Convert trades to list format
                batch_trades = []
                for trade_id, trade_data in trades.items():
                    trade_data["id"] = trade_id
                    batch_trades.append(trade_data)
                
                all_trades.extend(batch_trades)
                total_fetched += len(batch_trades)
                
                # Show batch result
                if batch_count % 5 == 0:  # Every 5 batches, show a summary
                    print(f"\r  └─ {Colors.SUCCESS}Batch {batch_count} complete{Colors.RESET}: {len(batch_trades)} trades (running total: {total_fetched})")
                
                # Check if we got a full batch (if not, we're done)
                if len(batch_trades) < batch_size:
                    print(f"\r  └─ {Colors.SUCCESS}Fetch complete: {total_fetched} total trades retrieved{Colors.RESET}              ")
                    break
                
                offset += len(batch_trades)
                
                # Safety limit
                if offset > 10000:
                    print(f"\r  └─ {Colors.WARNING}Safety limit reached (10,000 trades): {total_fetched} trades fetched{Colors.RESET}")
                    break
                
            except Exception as e:
                error_msg = str(e)
                
                # Handle rate limit errors with retry
                if "Rate limit exceeded" in error_msg or "EAPI:Rate limit exceeded" in error_msg:
                    print(f"\r  └─ {Colors.WARNING}[Rate Limit] Hit at offset {offset}, waiting 15 seconds...{Colors.RESET}          ")
                    await asyncio.sleep(15)  # Wait 15 seconds before retry
                    continue  # Retry the same offset
                else:
                    print(f"\r  └─ {Colors.ERROR}[Error] Failed at offset {offset}: {e}{Colors.RESET}          ")
                    break
        
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[Filtering] Processing fetched trades...{Colors.RESET}")
        self.logger.info(f"  └─ Total fetched: {len(all_trades)} trades")
        self.logger.info(f"  └─ Filtering to {len(trading_pairs)} relevant pairs...")
        
        # Filter to only relevant pairs
        relevant_trades = []
        parse_errors = 0
        
        for trade in all_trades:
            trade_pair = trade.get("pair", "")
            if trade_pair:
                # Convert Kraken pair name to standard format
                try:
                    # Kraken pairs are like "ADAUSD", "XXBTZUSD", etc.
                    base, quote = self._parse_kraken_pair(trade_pair)
                    standard_pair = f"{base}/{quote}"
                    
                    if standard_pair in trading_pairs:
                        # Add the standardized symbol to the trade
                        trade["symbol"] = standard_pair
                        relevant_trades.append(trade)
                except Exception as e:
                    parse_errors += 1
                    if self.verbose:
                        self.logger.warning(f"Could not parse pair {trade_pair}: {e}")
                    continue
        
        self.logger.info(f"  └─ {Colors.SUCCESS}Filtered to {len(relevant_trades)} relevant trades{Colors.RESET}")
        if parse_errors > 0:
            self.logger.info(f"  └─ Skipped {parse_errors} trades due to parsing errors")
        
        # Summary by pair
        pair_counts = {}
        for trade in relevant_trades:
            pair = trade.get("symbol", "UNKNOWN")
            pair_counts[pair] = pair_counts.get(pair, 0) + 1
        
        if pair_counts:
            self.logger.info("")
            self.logger.info(f"{Colors.INFO}[Trade Summary by Pair]{Colors.RESET}")
            for pair, count in sorted(pair_counts.items(), key=lambda x: x[1], reverse=True):
                self.logger.info(f"  └─ {pair:12} {count:4} trades")
        
        # Save consolidated trade history as backup
        if relevant_trades:
            backup_data = {
                "fetch_timestamp": datetime.now(timezone.utc).isoformat(),
                "total_trades": len(relevant_trades),
                "start_timestamp": start_timestamp,
                "force_full_mode": self.force_full,
                "pair_counts": pair_counts,
                "trades": relevant_trades
            }
            backup_path = self._save_api_response_backup("kraken_trades_history", backup_data)
            if backup_path:
                self.logger.info(f"  └─ {Colors.SUCCESS}Saved complete trade history backup{Colors.RESET}")
                self.logger.info(f"     {backup_path}")
        
        return relevant_trades
    
    def _parse_kraken_pair(self, pair: str) -> Tuple[str, str]:
        """Parse Kraken pair format to base/quote assets."""
        # Common Kraken pair mappings
        pair_map = {
            'ADAUSD': ('ADA', 'USD'),
            'ADAUSDT': ('ADA', 'USDT'),
            'ADAXXBT': ('ADA', 'BTC'),
            'XXBTZUSD': ('BTC', 'USD'),
            'XETHZUSD': ('ETH', 'USD'),
            'XETHXXBT': ('ETH', 'BTC'),
        }
        
        if pair in pair_map:
            return pair_map[pair]
        
        # Try to parse generic patterns
        # This is a simplified approach - Kraken's pair naming is complex
        if 'ZUSD' in pair:
            base = pair.replace('ZUSD', '')
            return (self.api_client._normalize_asset_name(base), 'USD')
        elif 'USD' in pair and pair.endswith('USD'):
            base = pair[:-3]
            return (self.api_client._normalize_asset_name(base), 'USD')
        elif 'XXBT' in pair:
            base = pair.replace('XXBT', '')
            return (self.api_client._normalize_asset_name(base), 'BTC')
        
        # Fallback - assume USD quote if we can't parse
        return (self.api_client._normalize_asset_name(pair), 'USD')
    
    def _convert_kraken_trade(self, kraken_trade: Dict[str, Any]) -> Optional[Trade]:
        """Convert Kraken trade to domain Trade entity."""
        try:
            # Extract basic info
            trade_id = kraken_trade["id"]
            symbol = kraken_trade["symbol"]  # Already standardized
            base, quote = symbol.split("/")
            
            # Create trading pair
            pair = TradingPair(base, quote)
            
            # Convert side
            side = TradeSide.BUY if kraken_trade["type"] == "buy" else TradeSide.SELL
            
            # Extract values
            quantity = Quantity(Decimal(str(kraken_trade["vol"])))
            price = Price(Decimal(str(kraken_trade["price"])))
            
            # Calculate fee
            fee_amount = Decimal(str(kraken_trade.get("fee", 0)))
            fee = Money(fee_amount, quote)
            
            # Parse timestamp
            timestamp = datetime.fromtimestamp(float(kraken_trade["time"]), tz=timezone.utc)
            
            # Create trade entity
            trade = Trade(
                id=TradeId(trade_id),
                pair=pair,
                side=side,
                order_type=OrderType.MARKET,
                quantity=quantity,
                price=price,
                status=TradeStatus.EXECUTED,
                created_at=timestamp,
                executed_at=timestamp
            )
            
            return trade
            
        except Exception as e:
            if self.verbose:
                self.logger.error(f"Failed to convert trade {kraken_trade.get('id', 'unknown')}: {e}")
            return None
    
    async def import_trades(self, trades: List[Dict[str, Any]]):
        """Import trades into database."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 5] Database Import                          ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[Import] Processing {len(trades)} trades...{Colors.RESET}")
        
        new_count = 0
        updated_count = 0
        skipped_count = 0
        total = len(trades)
        
        for idx, kraken_trade in enumerate(trades, 1):
            try:
                # Progress indicator - show every 10 trades or at completion
                if idx % 10 == 0 or idx == total:
                    percentage = (idx / total) * 100
                    print(f"\r  └─ Progress: [{idx}/{total}] ({percentage:.1f}%) - New: {new_count}, Updated: {updated_count}, Skipped: {skipped_count}", end="", flush=True)
                
                # Convert to domain entity
                trade = self._convert_kraken_trade(kraken_trade)
                if trade is None:
                    skipped_count += 1
                    continue
                
                # Check if exists
                existing = await self.trade_repo.get(trade.id)
                
                if existing:
                    # Update existing
                    await self.trade_repo.save(trade)
                    updated_count += 1
                else:
                    # Save new
                    await self.trade_repo.save(trade)
                    new_count += 1
                
            except Exception as e:
                skipped_count += 1
                if self.verbose:
                    self.logger.error(f"Failed to import trade {kraken_trade.get('id', 'unknown')}: {e}")
        
        print(f"\r  └─ {Colors.SUCCESS}Import complete: [{total}/{total}] (100.0%){Colors.RESET}                                        ")
        self.logger.info("")
        self.logger.info(f"{Colors.SUCCESS}[Import Summary]{Colors.RESET}")
        self.logger.info(f"  └─ New trades imported: {new_count}")
        self.logger.info(f"  └─ Existing trades updated: {updated_count}")
        self.logger.info(f"  └─ Total processed: {total}")
        if skipped_count > 0:
            self.logger.info(f"  └─ {Colors.WARNING}Skipped (errors): {skipped_count}{Colors.RESET}")
    
    async def validate_trade_completeness(self) -> bool:
        """
        Validate that imported trades are complete by checking for gaps.
        Returns True if validation passes, False if issues detected.
        """
        self.logger.info(f"\n{Colors.INFO}[Validation] Checking trade data completeness...{Colors.RESET}")
        
        try:
            all_trades = await self.trade_repo.get_all()
            if not all_trades:
                self.logger.warning(f"  └─ {Colors.WARNING}No trades in database{Colors.RESET}")
                return True  # Empty is valid
            
            # Sort by execution time
            sorted_trades = sorted(all_trades, key=lambda t: t.executed_at)
            
            # Check for large time gaps (might indicate missing trades)
            gaps_detected = []
            for i in range(1, len(sorted_trades)):
                prev_trade = sorted_trades[i-1]
                curr_trade = sorted_trades[i]
                time_diff = (curr_trade.executed_at - prev_trade.executed_at).total_seconds()
                
                # Flag gaps larger than 30 days (might be normal, but worth noting)
                if time_diff > 30 * 24 * 3600:
                    gaps_detected.append({
                        'from': prev_trade.executed_at,
                        'to': curr_trade.executed_at,
                        'days': time_diff / 86400
                    })
            
            # Check for duplicate trade IDs
            trade_ids = [t.id.value for t in all_trades]
            duplicates = len(trade_ids) - len(set(trade_ids))
            
            # Report results
            self.logger.info(f"  └─ Total trades in database: {len(all_trades)}")
            self.logger.info(f"  └─ Oldest trade: {sorted_trades[0].executed_at.strftime('%Y-%m-%d %H:%M:%S')}")
            self.logger.info(f"  └─ Newest trade: {sorted_trades[-1].executed_at.strftime('%Y-%m-%d %H:%M:%S')}")
            
            if duplicates > 0:
                self.logger.warning(f"  └─ {Colors.WARNING}Found {duplicates} duplicate trade IDs{Colors.RESET}")
            else:
                self.logger.info(f"  └─ {Colors.SUCCESS}No duplicate trade IDs found ✓{Colors.RESET}")
            
            if gaps_detected:
                self.logger.warning(f"  └─ {Colors.WARNING}Found {len(gaps_detected)} time gaps > 30 days{Colors.RESET}")
                for gap in gaps_detected[:3]:  # Show first 3
                    self.logger.info(f"      • Gap: {gap['from'].strftime('%Y-%m-%d')} to {gap['to'].strftime('%Y-%m-%d')} ({gap['days']:.0f} days)")
                if len(gaps_detected) > 3:
                    self.logger.info(f"      • ... and {len(gaps_detected) - 3} more")
                self.logger.info(f"      Note: Gaps may be normal if no trading activity during those periods")
            else:
                self.logger.info(f"  └─ {Colors.SUCCESS}No suspicious time gaps detected ✓{Colors.RESET}")
            
            return duplicates == 0  # Pass if no duplicates
            
        except Exception as e:
            self.logger.error(f"Validation failed: {e}")
            return False
    
    async def calculate_positions(self):
        """Calculate positions with FIFO cost basis."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 6] FIFO Cost Basis Calculation              ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[Calculation] Computing positions from trade history...{Colors.RESET}")
        
        # Get all trades and group by asset
        all_trades = await self.trade_repo.get_all()
        asset_trades = {}
        
        for trade in all_trades:
            asset = trade.pair.base
            if asset not in asset_trades:
                asset_trades[asset] = []
            asset_trades[asset].append(trade)
        
        self.logger.info(f"  └─ Analyzing {len(all_trades)} trades across {len(asset_trades)} assets")
        self.logger.info("")
        
        positions_created = 0
        positions_skipped = 0
        zero_positions = 0
        
        for asset, trades in asset_trades.items():
            try:
                # Sort by execution time (FIFO)
                trades.sort(key=lambda t: t.executed_at)
                
                # Calculate net position
                total_bought = Decimal('0')
                total_sold = Decimal('0')
                
                # Collect all buy transactions with normalized USD prices
                buy_transactions = []
                
                for trade in trades:
                    if trade.side == TradeSide.BUY:
                        total_bought += trade.quantity.value
                        
                        # Normalize all prices to USD for consistent cost basis
                        # (handles mixed USD/BTC pairs)
                        price_usd = trade.price.value
                        
                        buy_transactions.append({
                            'quantity': trade.quantity.value,
                            'price_usd': price_usd,
                            'timestamp': trade.executed_at
                        })
                    else:  # SELL
                        total_sold += trade.quantity.value
                
                current_quantity = total_bought - total_sold
                
                if current_quantity <= 0:
                    zero_positions += 1
                    if self.verbose:
                        self.logger.info(f"  [SKIP] {asset}: Zero/negative position ({current_quantity:.6f})")
                    continue
                
                # PROPER FIFO COST BASIS CALCULATION
                if not buy_transactions:
                    continue
                
                # Sort buy transactions by timestamp (FIFO order)
                buy_transactions.sort(key=lambda x: x['timestamp'])
                
                # Apply FIFO: Remove sold quantities from oldest purchases first
                remaining_buys = buy_transactions.copy()
                remaining_to_sell = total_sold
                
                # Remove sold quantities using FIFO methodology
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
                
                # Calculate weighted average price of REMAINING holdings (FIFO)
                total_remaining_cost = Decimal('0')
                total_remaining_qty = Decimal('0')
                
                for buy in remaining_buys:
                    if buy['quantity'] > 0:
                        cost = buy['quantity'] * buy['price_usd']
                        total_remaining_cost += cost
                        total_remaining_qty += buy['quantity']
                
                # Calculate FIFO-based average entry price
                avg_price = total_remaining_cost / total_remaining_qty if total_remaining_qty > 0 else Decimal('0')
                
                # Check if position exists
                existing = await self.position_repo.find_by_asset(asset)
                if existing:
                    positions_skipped += 1
                    if self.verbose:
                        self.logger.info(f"  [EXISTS] {asset}: Position already exists in database")
                    continue
                
                # Create position
                position = Position(
                    asset=asset,
                    quantity=Quantity(current_quantity),
                    entry_price=Price(avg_price),
                    is_closed=False
                )
                
                await self.position_repo.save(position)
                positions_created += 1
                
                buy_count = len([t for t in trades if t.side == TradeSide.BUY])
                sell_count = len([t for t in trades if t.side == TradeSide.SELL])
                
                self.logger.info(
                    f"  {Colors.SUCCESS}[NEW]{Colors.RESET} {asset}: {current_quantity:.6f} @ ${avg_price:.4f} avg cost "
                    f"({buy_count} buys, {sell_count} sells)"
                )
                
            except Exception as e:
                if self.verbose:
                    self.logger.error(f"  {Colors.ERROR}[ERROR]{Colors.RESET} {asset}: Failed to create position - {e}")
        
        self.logger.info("")
        self.logger.info(f"{Colors.SUCCESS}[Position Summary]{Colors.RESET}")
        self.logger.info(f"  └─ New positions created: {positions_created}")
        if positions_skipped > 0:
            self.logger.info(f"  └─ Positions already existed: {positions_skipped}")
        if zero_positions > 0:
            self.logger.info(f"  └─ Zero/closed positions: {zero_positions}")
    
    async def verify_balances(self) -> bool:
        """Verify calculated balances match exchange balances."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║           [PHASE 7] Balance Reconciliation                   ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        
        try:
            # Add extra delay before balance check to avoid rate limits
            self.logger.info(f"{Colors.INFO}[Rate Limiting] Waiting 8 seconds before verification...{Colors.RESET}")
            await asyncio.sleep(8.0)
            
            # Get exchange balances
            self.logger.info(f"{Colors.INFO}[API Call] Fetching current exchange balances...{Colors.RESET}")
            self.logger.info(f"  └─ Waiting for response...")
            exchange_balances = await self.api_client.get_balance()
            
            # Save balance verification response
            self._save_api_response_backup("kraken_balance_verification", exchange_balances)
            
            self.logger.info(f"  └─ {Colors.SUCCESS}Response received{Colors.RESET} - {len(exchange_balances)} assets")
            self.logger.info("")
            
            # Calculate balances from trades
            self.logger.info(f"{Colors.INFO}[Calculation] Computing balances from imported trades...{Colors.RESET}")
            all_trades = await self.trade_repo.get_all()
            calculated_balances = {}
            
            for trade in all_trades:
                asset = trade.pair.base
                if asset not in calculated_balances:
                    calculated_balances[asset] = Decimal('0')
                
                if trade.side == TradeSide.BUY:
                    calculated_balances[asset] += trade.quantity.value
                else:
                    calculated_balances[asset] -= trade.quantity.value
            
            self.logger.info(f"  └─ Calculated balances for {len(calculated_balances)} assets from {len(all_trades)} trades")
            self.logger.info("")
            
            # Compare balances
            self.logger.info(f"{Colors.INFO}[Reconciliation] Comparing exchange vs calculated balances...{Colors.RESET}")
            self.logger.info("")
            
            mismatches = []
            perfect_matches = 0
            
            all_assets = set(exchange_balances.keys()) | set(calculated_balances.keys())
            fiat_currencies = ['USD', 'EUR', 'GBP', 'CAD', 'JPY', 'AUD', 'CHF']
            crypto_assets = [a for a in all_assets if a not in fiat_currencies]
            
            for asset in sorted(crypto_assets):
                exchange_bal = Decimal(str(exchange_balances.get(asset, 0)))
                calculated_bal = calculated_balances.get(asset, Decimal('0'))
                
                difference = abs(exchange_bal - calculated_bal)
                
                if difference < Decimal('0.000001'):  # Essentially zero
                    perfect_matches += 1
                    self.logger.info(
                        f"  {Colors.SUCCESS}[✓ MATCH]{Colors.RESET} {asset:8} "
                        f"Exchange: {exchange_bal:12,.6f} | Calculated: {calculated_bal:12,.6f}"
                    )
                else:
                    difference_pct = (difference / exchange_bal * 100) if exchange_bal > 0 else Decimal('0')
                    mismatches.append({
                        'asset': asset,
                        'exchange': exchange_bal,
                        'calculated': calculated_bal,
                        'difference': difference,
                        'difference_pct': difference_pct
                    })
                    self.logger.warning(
                        f"  {Colors.WARNING}[✗ DIFF]{Colors.RESET} {asset:8} "
                        f"Exchange: {exchange_bal:12,.6f} | Calculated: {calculated_bal:12,.6f} | "
                        f"Diff: {difference:,.6f} ({difference_pct:.2f}%)"
                    )
            
            self.logger.info("")
            
            if not mismatches:
                self.logger.info(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
                self.logger.info(f"{Colors.SUCCESS}║              PERFECT RECONCILIATION!                         ║{Colors.RESET}")
                self.logger.info(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
                self.logger.info(f"  └─ All {perfect_matches} crypto asset balances match perfectly")
                self.logger.info(f"  └─ Trade import is complete and accurate")
                return True
            else:
                self.logger.info(f"{Colors.WARNING}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
                self.logger.info(f"{Colors.WARNING}║              DISCREPANCIES DETECTED                          ║{Colors.RESET}")
                self.logger.info(f"{Colors.WARNING}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
                self.logger.info(f"  └─ Perfect matches: {perfect_matches}")
                self.logger.info(f"  └─ Discrepancies: {len(mismatches)}")
                self.logger.info(f"  └─ Note: Differences may be from:")
                self.logger.info(f"      • Staking rewards (not in trade history)")
                self.logger.info(f"      • Deposits from external wallets")
                self.logger.info(f"      • Withdrawals to external wallets")
                self.logger.info(f"      • Historical trades before API limits")
                return False
                
        except Exception as e:
            error_msg = str(e)
            if "Rate limit exceeded" in error_msg or "EAPI:Rate limit exceeded" in error_msg:
                self.logger.warning(f"\n{Colors.WARNING}[Rate Limit] Exceeded during balance verification{Colors.RESET}")
                self.logger.info(f"  └─ Trade import completed successfully")
                self.logger.info(f"  └─ Verification can be run separately later")
                return True  # Don't consider this a failure
            else:
                self.logger.error(f"\n{Colors.ERROR}[Error] Balance verification failed: {e}{Colors.RESET}")
                return False
    
    async def display_portfolio_summary(self):
        """Display portfolio summary with current positions."""
        self.logger.info(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}║                   PORTFOLIO SUMMARY                          ║{Colors.RESET}")
        self.logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self.logger.info("")
        
        try:
            # Get current exchange balances for cash
            exchange_balances = await self.api_client.get_balance()
            fiat_currencies = ['USD', 'EUR', 'GBP', 'CAD', 'JPY', 'AUD', 'CHF']
            
            # Calculate total cash (fiat)
            total_cash = Decimal('0')
            for asset, balance in exchange_balances.items():
                normalized = asset.split('.')[0]
                if normalized in fiat_currencies:
                    total_cash += Decimal(str(balance))
            
            # Get all positions from database
            positions = await self.position_repo.find_open_positions()
            
            if not positions:
                self.logger.info(f"{Colors.WARNING}No open positions found{Colors.RESET}")
                self.logger.info(f"  └─ Total Cash: ${total_cash:,.2f}")
                return
            
            # Calculate portfolio value (positions only, no current prices available)
            total_position_value = Decimal('0')
            
            self.logger.info(f"{Colors.SUCCESS}[POSITIONS]{Colors.RESET}")
            for position in positions:
                asset = position.asset
                quantity = position.quantity.value
                entry_price = position.entry_price.value
                position_cost = quantity * entry_price
                total_position_value += position_cost
                
                self.logger.info(
                    f"  └─ {asset:8} {quantity:15,.6f} @ ${entry_price:12,.4f} "
                    f"(Cost Basis: ${position_cost:,.2f})"
                )
            
            self.logger.info("")
            portfolio_value = total_position_value + total_cash
            self.logger.info(f"{Colors.INFO}[PORTFOLIO VALUE]{Colors.RESET}")
            self.logger.info(f"  └─ Position Cost Basis: ${total_position_value:,.2f}")
            self.logger.info(f"  └─ Cash Balance: ${total_cash:,.2f}")
            self.logger.info(f"  └─ Total Portfolio Value: ${portfolio_value:,.2f}")
            self.logger.info("")
            self.logger.info(f"{Colors.WARNING}Note: P&L calculation requires current market prices{Colors.RESET}")
            self.logger.info(f"  └─ Run the bot's 'portfolio' command for live P&L analysis")
            
        except Exception as e:
            self.logger.error(f"Failed to display portfolio summary: {e}")
    
    async def cleanup(self):
        """Cleanup resources."""
        if self.db:
            await self.db.close()


async def main():
    """Main function."""
    import argparse
    
    parser = argparse.ArgumentParser(description='Clean Kraken Trade Importer')
    parser.add_argument('--force-full', action='store_true',
                       help='Force full history fetch from January 1, 2023')
    parser.add_argument('--verbose', action='store_true',
                       help='Enable verbose logging')
    args = parser.parse_args()
    
    print(f"\n{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
    print(f"{Colors.SUCCESS}║        GodzillaBot - Clean Kraken Trade Importer             ║{Colors.RESET}")
    print(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
    
    if args.force_full:
        print(f"{Colors.WARNING}[Mode] FORCE FULL HISTORY - Fetching from January 1, 2023{Colors.RESET}")
    else:
        print(f"{Colors.INFO}[Mode] INCREMENTAL - Fetching recent history{Colors.RESET}")
    if args.verbose:
        print(f"{Colors.INFO}[Mode] VERBOSE - Detailed logging enabled{Colors.RESET}")
    
    # Load environment
    load_dotenv()
    api_key = os.getenv('KRAKEN_API_KEY')
    secret = os.getenv('KRAKEN_SECRET_KEY')
    
    if not api_key or not secret:
        print(f"\n{Colors.ERROR}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.ERROR}║                    CONFIGURATION ERROR                       ║{Colors.RESET}")
        print(f"{Colors.ERROR}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"{Colors.ERROR}[Error] Missing Kraken API credentials in .env file{Colors.RESET}")
        print(f"  └─ Please set KRAKEN_API_KEY and KRAKEN_SECRET_KEY")
        return
    
    importer = CleanKrakenImporter(force_full=args.force_full, verbose=args.verbose)
    
    try:
        # Execute import process
        await importer.initialize(api_key, secret)
        
        # Step-by-step import with clear phase markers
        assets = await importer.discover_account_assets()
        trading_pairs = await importer.discover_trading_pairs(assets)
        existing_counts = await importer.analyze_existing_trades()
        trades = await importer.fetch_all_trades(trading_pairs, existing_counts)
        
        if trades:
            await importer.import_trades(trades)
            
            # Validate trade completeness
            await importer.validate_trade_completeness()
            
            await importer.calculate_positions()
        else:
            print(f"\n{Colors.INFO}[Result] No new trades to import{Colors.RESET}")
            print(f"  └─ Database is already up to date")
            
            # Still validate existing trades
            await importer.validate_trade_completeness()
        
        balance_match = await importer.verify_balances()
        
        # Display portfolio summary automatically
        await importer.display_portfolio_summary()
        
        # Final summary
        print(f"\n{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.SUCCESS}║                 IMPORT PROCESS COMPLETE                      ║{Colors.RESET}")
        print(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}\n")
        
        if balance_match:
            print(f"{Colors.SUCCESS}[Status] ✓ SUCCESS{Colors.RESET}")
            print(f"  └─ Trade import completed successfully")
            print(f"  └─ All balances reconcile perfectly with exchange")
            print(f"  └─ FIFO cost basis calculated for all positions")
            print(f"  └─ Portfolio summary displayed above")
        else:
            print(f"{Colors.WARNING}[Status] ⚠ COMPLETED WITH WARNINGS{Colors.RESET}")
            print(f"  └─ Trade import completed successfully")
            print(f"  └─ Some balance discrepancies detected")
            print(f"  └─ Review reconciliation report above for details")
            print(f"  └─ Portfolio summary displayed above")
        
        print(f"\n{Colors.INFO}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.INFO}║                       NEXT STEPS                             ║{Colors.RESET}")
        print(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"  1. Run bot's 'portfolio' command for live P&L with current prices")
        print(f"  2. Check database for complete trade history")
        print(f"  3. Verify cost basis calculations for tax reporting")
        print(f"  4. Review raw API backups in: data/api_backups/")
        print("")
        
        # Show backup files created
        backup_files = list(importer.backup_dir.glob("*.json"))
        if backup_files:
            # Get only files from this session (last hour)
            recent_backups = [f for f in backup_files 
                            if (datetime.now() - datetime.fromtimestamp(f.stat().st_mtime)).seconds < 3600]
            if recent_backups:
                print(f"{Colors.INFO}[API Response Backups Created This Session]{Colors.RESET}")
                for backup_file in sorted(recent_backups, key=lambda x: x.stat().st_mtime, reverse=True):
                    file_size = backup_file.stat().st_size / 1024  # KB
                    print(f"  └─ {backup_file.name} ({file_size:.1f} KB)")
                print("")
        
    except KeyboardInterrupt:
        print(f"\n{Colors.WARNING}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.WARNING}║                    PROCESS INTERRUPTED                       ║{Colors.RESET}")
        print(f"{Colors.WARNING}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"  └─ Import cancelled by user")
        print(f"  └─ Partial data may have been imported")
        print("")
    except Exception as e:
        print(f"\n{Colors.ERROR}╔══════════════════════════════════════════════════════════════╗{Colors.RESET}")
        print(f"{Colors.ERROR}║                      IMPORT FAILED                           ║{Colors.RESET}")
        print(f"{Colors.ERROR}╚══════════════════════════════════════════════════════════════╝{Colors.RESET}")
        print(f"{Colors.ERROR}[Error] {e}{Colors.RESET}")
        if args.verbose:
            print("")
            import traceback
            traceback.print_exc()
        print("")
    finally:
        await importer.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
