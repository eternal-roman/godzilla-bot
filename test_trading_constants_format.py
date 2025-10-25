#!/usr/bin/env python3
"""Test the new trading constants formatting."""

import os
import sys
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add the project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from godzillabot.shared.config import ConfigLoader
from godzillabot.shared.trading_constants import TradingConstants

def test_trading_constants_format():
    print("=== Testing Trading Constants Formatting ===")
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load()
    
    # Initialize trading constants (this will trigger the new formatting)
    trading_constants = TradingConstants(settings)
    
    print("\n=== Test Complete ===")

if __name__ == "__main__":
    test_trading_constants_format()
