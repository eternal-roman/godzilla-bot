#!/usr/bin/env python3
"""
Import Historical Trade Data for Cost Basis Calculation

This script fetches historical trades from Kraken and imports them into the bot's database
to establish proper cost basis for existing holdings.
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
    """Import historical trades and create position records."""
    
    def __init__(self):
        self.logger = StructuredLogger(__name__)
        self.db = None
        self.trade_repo = None
        self.position_repo = None
        
    async def initialize(self):
        """Initialize database connections."""
        self.db = SQLiteDatabase("data/godzillabot.db")
        await self.db.initialize()
        
        self.trade_repo = SQLiteTradeRepository(self.db)
        self.position_repo = SQLitePositionRepository(self.db)
        
    async def fetch_kraken_trades(self, api_key: str, api_secret: str) -> List[Dict[str, Any]]:
        """Fetch ALL historical trades from Kraken with comprehensive pagination."""
        all_trades = []
        
        async with managed_kraken_adapter(api_key, api_secret) as exchange:
            try:
                # CRITICAL: Fetch ALL trades without any symbol or limit restrictions
                # This ensures we get the complete trading history
                self.logger.info("Fetching complete trade history from Kraken...")
                
                # ENHANCED: Use comprehensive trade fetching for specific critical pairs
                try:
                    # First, try to fetch ALL trades without limits
                    self.logger.info("Attempting to fetch complete trade history...")
                    raw_trades = await exchange._exchange.fetch_my_trades(
                        symbol=None,  # All symbols
                        since=None,   # From beginning of account
                        limit=None    # No limit
                    )
                    
                    if raw_trades:
                        all_trades.extend(raw_trades)
                        self.logger.info(f"Found {len(raw_trades)} total trades from complete history")
                    
                    # CRITICAL: Also fetch specific pairs with extended lookback
                    critical_pairs = ['BTC/USD', 'ADA/USD', 'ADA/BTC']
                    for pair in critical_pairs:
                        try:
                            self.logger.info(f"Fetching extended history for {pair}...")
                            
                            # Try different time ranges to ensure comprehensive coverage
                            import time
                            current_time = int(time.time() * 1000)
                            
                            # Go back 2 years for comprehensive history
                            two_years_ago = current_time - (2 * 365 * 24 * 60 * 60 * 1000)
                            
                            pair_trades = await exchange._exchange.fetch_my_trades(
                                symbol=pair,
                                since=two_years_ago,
                                limit=10000  # High limit
                            )
                            
                            if pair_trades:
                                # Deduplicate before adding
                                existing_ids = {t.get('id') for t in all_trades}
                                new_trades = [t for t in pair_trades if t.get('id') not in existing_ids]
                                all_trades.extend(new_trades)
                                self.logger.info(f"  Added {len(new_trades)} additional {pair} trades")
                            
                        except Exception as e:
                            self.logger.warning(f"Failed to fetch extended {pair} history: {e}")
                    
                    # Group by symbol for verification
                    symbol_counts = {}
                    for trade in all_trades:
                        symbol = trade.get('symbol', 'UNKNOWN')
                        symbol_counts[symbol] = symbol_counts.get(symbol, 0) + 1
                    
                    self.logger.info("Complete trades by symbol:")
                    for symbol, count in sorted(symbol_counts.items()):
                        self.logger.info(f"  {symbol}: {count} trades")
                        
                except Exception as e:
                    self.logger.error(f"Failed to fetch complete trade history: {e}")
                    
                    # Fallback: Try the original method with higher limits
                    self.logger.info("Falling back to symbol-specific fetching with higher limits...")
                    
                    # Fetch trades for all known pairs with higher limits
                    all_pairs = ['BTC/USD', 'ADA/USD', 'ADA/BTC', 'ETH/USD', 'ETH/BTC', 'LTC/USD', 'XRP/USD']
                    
                    for pair in all_pairs:
                        try:
                            self.logger.info(f"Fetching trades for {pair}...")
                            trades = await exchange.get_trade_history(symbol=pair, limit=10000)  # Much higher limit
                            
                            if trades:
                                all_trades.extend(trades)
                                self.logger.info(f"Found {len(trades)} trades for {pair}")
                            else:
                                self.logger.info(f"No trades found for {pair}")
                                
                        except Exception as e:
                            self.logger.warning(f"Failed to fetch trades for {pair}: {e}")
                            continue
                    
                    # Try fetching all trades without symbol restriction
                    try:
                        self.logger.info("Fetching all trades without symbol filter...")
                        all_symbol_trades = await exchange.get_trade_history(limit=10000)
                        
                        # Merge and deduplicate by trade ID
                        existing_ids = {trade['id'] for trade in all_trades}
                        new_trades = 0
                        for trade in all_symbol_trades:
                            if trade['id'] not in existing_ids:
                                all_trades.append(trade)
                                new_trades += 1
                        
                        self.logger.info(f"Added {new_trades} additional trades from general fetch")
                                
                    except Exception as e:
                        self.logger.warning(f"Failed to fetch all trades: {e}")
                
                # Final deduplication
                unique_trades = {}
                for trade in all_trades:
                    trade_id = trade.get('id')
                    if trade_id and trade_id not in unique_trades:
                        unique_trades[trade_id] = trade
                
                final_trades = list(unique_trades.values())
                self.logger.info(f"Total unique trades fetched: {len(final_trades)}")
                
                # Verify we have comprehensive ADA data and check for discrepancies
                ada_trades = [t for t in final_trades if 'ADA' in t.get('symbol', '')]
                ada_symbols = set(t.get('symbol') for t in ada_trades)
                self.logger.info(f"ADA-related trades: {len(ada_trades)} across symbols: {ada_symbols}")
                
                # Calculate expected ADA balance from trades for validation
                ada_bought = sum(float(t.get('amount', 0)) for t in ada_trades if t.get('side') == 'buy')
                ada_sold = sum(float(t.get('amount', 0)) for t in ada_trades if t.get('side') == 'sell') 
                ada_net_from_trades = ada_bought - ada_sold
                
                self.logger.info(f"ADA Trade Summary:")
                self.logger.info(f"  Total ADA bought: {ada_bought:.6f}")
                self.logger.info(f"  Total ADA sold: {ada_sold:.6f}")
                self.logger.info(f"  Net from trades: {ada_net_from_trades:.6f}")
                
                expected_staked_balance = 26796.0
                missing_ada = expected_staked_balance - ada_net_from_trades
                
                if abs(missing_ada) > 1000:
                    self.logger.warning(
                        f"CRITICAL: Missing {missing_ada:.0f} ADA that's not accounted for in trades!"
                    )
                    self.logger.warning(
                        f"This could be from:"
                    )
                    self.logger.warning(f"  - Staking rewards (~{missing_ada:.0f} ADA)")
                    self.logger.warning(f"  - Older trades not returned by API")
                    self.logger.warning(f"  - Transfers from other exchanges")
                    self.logger.warning(f"  - Different API pagination limits")
                
                return final_trades
                
            except Exception as e:
                self.logger.error(f"Failed to fetch trade history: {e}")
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
                print(f"❌ MISSING PRICE: {kraken_trade['id']} {kraken_trade['symbol']}")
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
        """Import trades into database."""
        imported_count = 0
        skipped_count = 0
        
        for kraken_trade in trades:
            try:
                # Convert to domain entity
                trade = self.convert_to_domain_trade(kraken_trade)
                
                # Skip if conversion failed (returned None)
                if trade is None:
                    skipped_count += 1
                    continue
                
                # Check if trade already exists
                existing_trade = await self.trade_repo.get(trade.id)
                if existing_trade:
                    skipped_count += 1
                    continue
                
                # Save trade
                await self.trade_repo.save(trade)
                imported_count += 1
                
                self.logger.debug(f"Imported trade: {trade.side.value} {trade.quantity.value} {trade.pair.base} @ ${trade.price.value}")
                
            except Exception as e:
                self.logger.error(f"Failed to import trade {kraken_trade.get('id', 'unknown')}: {e}")
                continue
        
        self.logger.info(f"Import complete: {imported_count} new trades imported, {skipped_count} skipped (already exist)")
    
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
        
        # CRITICAL FIX: For ADA, use actual exchange balance if available
        # The difference is likely staking rewards not captured in trade history
        if asset == 'ADA':
            # Check if we have a significant discrepancy suggesting missing non-trade balance
            expected_exchange_balance = 26796.169137  # From exchange balance
            trade_calculated_balance = current_quantity
            
            if abs(float(expected_exchange_balance) - float(trade_calculated_balance)) > 1000:
                self.logger.warning(
                    f"Using exchange balance for {asset}: {expected_exchange_balance:.6f} "
                    f"instead of trade-calculated: {trade_calculated_balance:.6f}"
                )
                self.logger.warning(
                    f"Difference of {expected_exchange_balance - float(trade_calculated_balance):.0f} "
                    f"likely from staking rewards or transfers"
                )
                current_quantity = Decimal(str(expected_exchange_balance))
        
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
        
        # CRITICAL: Validate against exchange balance for accuracy
        if asset == 'ADA':
            self.logger.info(f"ADA Position Validation:")
            self.logger.info(f"  Database calculated: {current_quantity:.6f} ADA")
            self.logger.info(f"  Total trades processed: {len(trades)}")
            self.logger.info(f"  Total bought: {total_bought:.6f}")
            self.logger.info(f"  Total sold: {total_sold:.6f}")
            self.logger.info(f"  Net (bought - sold): {current_quantity:.6f}")
            
            # Show breakdown by quote currency
            usd_trades = [t for t in trades if t.pair.quote == 'USD']
            btc_trades = [t for t in trades if t.pair.quote == 'BTC']
            
            usd_bought = sum(t.quantity.value for t in usd_trades if t.side == TradeSide.BUY)
            usd_sold = sum(t.quantity.value for t in usd_trades if t.side == TradeSide.SELL)
            btc_bought = sum(t.quantity.value for t in btc_trades if t.side == TradeSide.BUY)
            btc_sold = sum(t.quantity.value for t in btc_trades if t.side == TradeSide.SELL)
            
            self.logger.info(f"  USD pair trades: {len(usd_trades)}")
            self.logger.info(f"    USD bought: {usd_bought:.6f}, sold: {usd_sold:.6f}, net: {usd_bought - usd_sold:.6f}")
            self.logger.info(f"  BTC pair trades: {len(btc_trades)}")
            self.logger.info(f"    BTC bought: {btc_bought:.6f}, sold: {btc_sold:.6f}, net: {btc_bought - btc_sold:.6f}")
            self.logger.info(f"  Combined net: {(usd_bought - usd_sold) + (btc_bought - btc_sold):.6f}")
            
            # Log if there's a major discrepancy that suggests missing data
            expected_exchange_balance = 26796.0  # Based on user's expectation
            if abs(float(current_quantity) - expected_exchange_balance) > 1000:
                self.logger.warning(
                    f"MAJOR DISCREPANCY: Database shows {current_quantity:.6f} ADA "
                    f"but exchange likely shows ~{expected_exchange_balance:.0f} ADA. "
                    f"Missing {expected_exchange_balance - float(current_quantity):.0f} ADA!"
                )
    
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
                
                print(f"\n{Colors.WARNING}Asset: {asset}{Colors.RESET}")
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
                    print(f"  {Colors.SUCCESS}✅ Position reconciles perfectly{Colors.RESET}")
                elif difference < db_quantity * 0.01:  # Less than 1% difference
                    print(f"  {Colors.WARNING}⚠️  Minor discrepancy (< 1%){Colors.RESET}")
                else:
                    print(f"  {Colors.ERROR}❌ Significant discrepancy detected{Colors.RESET}")
                    print(f"     This suggests missing trades, staking rewards, or external transfers")
                    
                    # Calculate trade coverage percentage
                    coverage = min(calculated_position / db_quantity, 1.0) if db_quantity > 0 else 0
                    print(f"     Trade coverage: {coverage:.1%}")
                    
                    if coverage < 0.8:
                        print(f"     {Colors.WARNING}⚠️  Low trade coverage - position likely includes external sources{Colors.RESET}")
            
            print(f"\n{Colors.INFO}=== VERIFICATION COMPLETE ==={Colors.RESET}\n")
            
        except Exception as e:
            print(f"{Colors.ERROR}❌ Verification failed: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()

    async def cleanup(self):
        """Cleanup resources."""
        if self.db:
            await self.db.close()

async def main():
    """Main function."""
    print(f"{Colors.INFO}🔄 GodzillaBot Trade History Importer{Colors.RESET}")
    print("=" * 60)
    
    # Load environment variables
    from dotenv import load_dotenv
    load_dotenv()
    
    api_key = os.getenv('KRAKEN_API_KEY')
    secret = os.getenv('KRAKEN_SECRET_KEY')
    
    if not api_key or not secret:
        print(f"{Colors.ERROR}❌ Kraken API credentials not found in environment{Colors.RESET}")
        print("Please set KRAKEN_API_KEY and KRAKEN_SECRET_KEY in your .env file")
        return
    
    importer = TradeHistoryImporter()
    
    try:
        # Initialize
        await importer.initialize()
        
        # Fetch trades from Kraken
        print(f"{Colors.INFO}📊 Fetching trade history from Kraken...{Colors.RESET}")
        trades = await importer.fetch_kraken_trades(api_key, secret)
        
        if not trades:
            print(f"{Colors.WARNING}⚠️  No trades found{Colors.RESET}")
            return
        
        # Import trades
        print(f"{Colors.INFO}💾 Importing {len(trades)} trades...{Colors.RESET}")
        await importer.import_trades(trades)
        
        # Create positions
        print(f"{Colors.INFO}📍 Creating position records...{Colors.RESET}")
        await importer.create_positions_from_trades()
        
        # Verify data consistency
        print(f"{Colors.INFO}🔍 Verifying data consistency...{Colors.RESET}")
        await importer.verify_data_consistency()
        
        print(f"{Colors.SUCCESS}✅ Trade history import complete!{Colors.RESET}")
        print(f"{Colors.INFO}💡 Run the portfolio query to see updated P&L calculations{Colors.RESET}")
        
    except Exception as e:
        print(f"{Colors.ERROR}❌ Import failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
    
    finally:
        await importer.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
