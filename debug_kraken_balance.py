#!/usr/bin/env python3
"""Debug Kraken balance retrieval to find the exact issue."""

import os
import sys
import asyncio
import json
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add the project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from godzillabot.infrastructure.exchanges.kraken_adapter import KrakenExchangeAdapter
from godzillabot.shared.config import ConfigLoader

async def debug_kraken_balance():
    print("=== Kraken Balance Debug ===")
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load()
    
    # Initialize Kraken adapter
    kraken = KrakenExchangeAdapter(
        api_key=settings.exchange.api_key,
        api_secret=settings.exchange.api_secret
    )
    
    try:
        await kraken.initialize()
        print("[OK] Kraken adapter initialized successfully")
        
        # Get raw balance data from CCXT
        print("\n1. Raw CCXT Balance Data:")
        raw_balance = await kraken._exchange.fetch_balance()
        print(f"Raw balance keys: {list(raw_balance.keys())}")
        
        # Print all balance data
        for key, value in raw_balance.items():
            if isinstance(value, dict):
                print(f"\n{key}:")
                for asset, amount in value.items():
                    if isinstance(amount, (int, float)) and amount > 0:
                        print(f"  {asset}: {amount}")
                    elif isinstance(amount, list):
                        print(f"  {asset}: {amount} (list)")
            elif isinstance(value, (int, float)) and value > 0:
                print(f"{key}: {value}")
            elif isinstance(value, list):
                print(f"{key}: {value} (list)")
            else:
                print(f"{key}: {value}")
        
        # Test our get_balance method
        print("\n2. Our get_balance() Method:")
        our_balance = await kraken.get_balance()
        print(f"Our balance: {our_balance}")
        
        # Test direct CCXT fetch_balance with different parameters
        print("\n3. Testing Different Balance Parameters:")
        
        # Try with different parameters
        try:
            balance_params = await kraken._exchange.fetch_balance({'type': 'spot'})
            print(f"Spot balance: {balance_params}")
        except Exception as e:
            print(f"Spot balance error: {e}")
        
        try:
            balance_all = await kraken._exchange.fetch_balance({'type': 'all'})
            print(f"All balance: {balance_all}")
        except Exception as e:
            print(f"All balance error: {e}")
        
        # Check if there are different account types
        print("\n4. Checking Account Types:")
        try:
            # Try to get account info
            account_info = await kraken._exchange.fetch_account()
            print(f"Account info: {account_info}")
        except Exception as e:
            print(f"Account info error: {e}")
        
        # Check markets to see what assets are available
        print("\n5. Available Markets:")
        markets = kraken._exchange.markets
        ada_markets = [symbol for symbol in markets.keys() if 'ADA' in symbol]
        btc_markets = [symbol for symbol in markets.keys() if 'BTC' in symbol or 'XBT' in symbol]
        
        print(f"ADA markets: {ada_markets}")
        print(f"BTC markets: {btc_markets}")
        
        # Check if we can fetch specific asset balances
        print("\n6. Testing Specific Asset Balance Fetch:")
        try:
            # Try different asset names
            asset_names = ['ADA', 'XADA', 'XXADA', 'BTC', 'XBT', 'XXBT']
            for asset in asset_names:
                try:
                    balance = await kraken._exchange.fetch_balance()
                    if asset in balance.get('total', {}):
                        amount = balance['total'][asset]
                        if amount > 0:
                            print(f"Found {asset}: {amount}")
                except Exception as e:
                    print(f"Error fetching {asset}: {e}")
        
        except Exception as e:
            print(f"Specific asset fetch error: {e}")
        
        # Test trade history to see what assets we've traded
        print("\n7. Recent Trade History:")
        try:
            trades = await kraken.get_trade_history(limit=10)
            print(f"Found {len(trades)} recent trades")
            
            # Group by asset
            assets_traded = set()
            for trade in trades:
                symbol = trade['symbol']
                if '/' in symbol:
                    base, quote = symbol.split('/')
                    assets_traded.add(base)
                    assets_traded.add(quote)
                print(f"  Trade: {symbol} - {trade['side']} {trade['amount']} @ {trade['price']}")
            
            print(f"Assets traded: {sorted(assets_traded)}")
            
        except Exception as e:
            print(f"Trade history error: {e}")
        
    except Exception as e:
        print(f"[ERROR] Error: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        await kraken.close()
    
    print("\n=== Debug Complete ===")

if __name__ == "__main__":
    asyncio.run(debug_kraken_balance())
