#!/usr/bin/env python3
"""Purge database and rebuild with correct Kraken data."""

import os
import sys
import asyncio
import shutil
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add the project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from godzillabot.infrastructure.persistence.sqlite.database import Database
from godzillabot.infrastructure.exchanges.kraken_adapter import KrakenExchangeAdapter
from godzillabot.shared.config import ConfigLoader
from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.core.entities import Trade, Position, MarketData
from godzillabot.core.enums import TradeSide, OrderType, TradeStatus
from godzillabot.infrastructure.persistence.sqlite.trade_repository import SQLiteTradeRepository
from godzillabot.infrastructure.persistence.sqlite.position_repository import SQLitePositionRepository
from godzillabot.infrastructure.persistence.sqlite.market_data_repository import SQLiteMarketDataRepository

async def purge_and_rebuild_database():
    print("=== Database Purge and Rebuild ===")
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load()
    
    # Backup current database
    db_path = "data/godzillabot.db"
    backup_path = f"data/godzillabot_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    
    if os.path.exists(db_path):
        print(f"Creating backup: {backup_path}")
        shutil.copy2(db_path, backup_path)
    
    # Initialize new database
    print("Initializing new database...")
    db = Database(db_path)
    await db.initialize()
    
    # Initialize repositories
    trade_repo = SQLiteTradeRepository(db)
    position_repo = SQLitePositionRepository(db)
    market_data_repo = SQLiteMarketDataRepository(db)
    
    # Initialize Kraken adapter
    print("Connecting to Kraken...")
    kraken = KrakenExchangeAdapter(
        api_key=settings.exchange.api_key,
        api_secret=settings.exchange.api_secret
    )
    
    try:
        await kraken.initialize()
        print("Kraken connected successfully")
        
        # 1. Get current exchange balances
        print("\n1. Fetching current exchange balances...")
        balances = await kraken.get_balance()
        print(f"Current balances: {balances}")
        
        # 2. Create positions based on actual exchange balances
        print("\n2. Creating positions from exchange balances...")
        
        for asset, amount in balances.items():
            if amount > 0 and asset not in ['USD', 'USDT']:  # Skip cash currencies
                # Get current market price
                try:
                    # Only process assets that are in supported trading pairs
                    supported_pairs = settings.trading.pairs
                    pair_symbol = f"{asset}/USD"
                    
                    if pair_symbol not in supported_pairs:
                        print(f"Skipping {asset} - not in supported trading pairs: {supported_pairs}")
                        continue
                    
                    pair = TradingPair(asset, 'USD')
                    
                    market_data = await kraken.get_market_data(pair)
                    current_price = market_data.last.value
                    
                    # Create position with current market price as entry price
                    # This is a simplified approach - in reality, you'd need historical data
                    position = Position(
                        asset=asset,
                        quantity=Quantity(amount),
                        entry_price=Price(current_price),
                        is_closed=False
                    )
                    
                    await position_repo.save(position)
                    print(f"Created position: {asset} - {amount:.6f} @ ${current_price:.4f}")
                    
                    # Save market data
                    await market_data_repo.save(market_data)
                    
                except Exception as e:
                    print(f"Error creating position for {asset}: {e}")
        
        # 3. Fetch recent trade history from Kraken
        print("\n3. Fetching trade history from Kraken...")
        
        try:
            # Get trades for the last 30 days
            since_timestamp = int((datetime.now().timestamp() - 30 * 24 * 60 * 60) * 1000)
            trades = await kraken.get_trade_history(since=since_timestamp)
            
            print(f"Found {len(trades)} recent trades")
            
            # Save trades to database
            for trade_data in trades:
                try:
                    # Parse symbol
                    symbol = trade_data['symbol']
                    if '/' in symbol:
                        base, quote = symbol.split('/')
                    else:
                        continue
                    
                    # Create trade entity
                    trade = Trade(
                        id=trade_data['id'],
                        pair=TradingPair(base, quote),
                        side=TradeSide.BUY if trade_data['side'] == 'buy' else TradeSide.SELL,
                        order_type=OrderType.MARKET,  # Default to market
                        quantity=Quantity(trade_data['amount']),
                        price=Price(trade_data['price']),
                        status=TradeStatus.EXECUTED,
                        executed_at=datetime.fromtimestamp(trade_data['timestamp'] / 1000),
                        executed_price=Price(trade_data['price'])
                    )
                    
                    await trade_repo.save(trade)
                    print(f"Saved trade: {symbol} - {trade_data['side']} {trade_data['amount']} @ {trade_data['price']}")
                    
                except Exception as e:
                    print(f"Error saving trade {trade_data.get('id', 'unknown')}: {e}")
        
        except Exception as e:
            print(f"Error fetching trade history: {e}")
        
        # 4. Verify the rebuild
        print("\n4. Verifying rebuild...")
        
        # Check positions
        positions = await position_repo.find_open_positions()
        print(f"Open positions: {len(positions)}")
        for pos in positions:
            print(f"  {pos.asset}: {pos.quantity.value:.6f} @ ${pos.entry_price.value:.4f}")
        
        # Check trades
        trades = await trade_repo.find_recent(limit=10)
        print(f"Recent trades: {len(trades)}")
        for trade in trades:
            print(f"  {trade.pair.base}/{trade.pair.quote} - {trade.side.value} {trade.quantity.value:.6f} @ ${trade.price.value:.4f}")
        
        print("\n=== Database rebuild complete ===")
        print(f"Backup saved as: {backup_path}")
        print("New database created with correct exchange balances")
        
    except Exception as e:
        print(f"Error during rebuild: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        await kraken.close()
        await db.close()

if __name__ == "__main__":
    asyncio.run(purge_and_rebuild_database())
