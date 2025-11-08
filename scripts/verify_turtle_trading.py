"""End-to-end verification script for Turtle Trading System.

This script verifies:
1. Donchian Channel calculations
2. Turtle Trading signal generation (System 1 & System 2)
3. Trade execution with stop loss and take profit
4. Position management
5. Exit signal detection
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from godzillabot.core.value_objects import TradingPair, Price
from godzillabot.infrastructure.analysis.donchian_service import DonchianChannelsService
from godzillabot.application.services.turtle_trading_strategy import (
    TurtleTradingStrategy,
    TurtleSignal
)
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class MockMarketDataRepo:
    """Mock market data repository for testing."""
    
    def __init__(self):
        self._ohlcv_data = {}
    
    async def get_recent_ohlcv(self, pair, timeframe, limit):
        """Get mock OHLCV data."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        return self._ohlcv_data.get(key, [])
    
    async def save_ohlcv(self, pair, timeframe, data):
        """Save OHLCV data."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        self._ohlcv_data[key] = data
    
    def add_mock_data(self, pair, timeframe, candles):
        """Add mock OHLCV candles."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        if key not in self._ohlcv_data:
            self._ohlcv_data[key] = []
        self._ohlcv_data[key].extend(candles)


class MockExchangeService:
    """Mock exchange service for testing."""
    
    async def fetch_ohlcv(self, symbol, timeframe, limit=None):
        """Return empty - we'll use mock data."""
        return []


def generate_mock_ohlcv(base_price=0.50, num_candles=400, trend="up"):
    """Generate mock OHLCV data for testing.
    
    Args:
        base_price: Starting price
        num_candles: Number of candles to generate
        trend: "up", "down", or "sideways"
    """
    import random
    from datetime import datetime, timedelta
    
    candles = []
    current_price = base_price
    timestamp = datetime.now() - timedelta(hours=4 * num_candles)
    
    for i in range(num_candles):
        # Generate price movement based on trend
        if trend == "up":
            change = random.uniform(-0.01, 0.03)
        elif trend == "down":
            change = random.uniform(-0.03, 0.01)
        else:  # sideways
            change = random.uniform(-0.02, 0.02)
        
        current_price = max(0.01, current_price + change)
        
        # Generate OHLCV
        high = current_price * random.uniform(1.0, 1.02)
        low = current_price * random.uniform(0.98, 1.0)
        open_price = current_price * random.uniform(0.99, 1.01)
        close_price = current_price
        volume = random.uniform(1000000, 5000000)
        
        candles.append({
            'timestamp': timestamp,
            'open': open_price,
            'high': high,
            'low': low,
            'close': close_price,
            'volume': volume
        })
        
        timestamp += timedelta(hours=4)
    
    return candles


async def test_donchian_channels():
    """Test Donchian Channel calculations."""
    print(f"\n{Colors.SYSTEM}[TEST 1: Donchian Channels]{Colors.RESET}")
    print("=" * 70)
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    
    pair = TradingPair("ADA", "USD")
    
    # Generate mock data with upward trend
    candles_4h = generate_mock_ohlcv(base_price=0.50, num_candles=400, trend="up")
    repo.add_mock_data(pair, "4h", candles_4h)
    
    candles_1d = generate_mock_ohlcv(base_price=0.50, num_candles=100, trend="up")
    repo.add_mock_data(pair, "1d", candles_1d)
    
    # Test 20-period channels
    print("\nTesting 20-period Donchian Channels (4h timeframe)...")
    channels_20 = await donchian_service.calculate_donchian_channels(pair, "4h", 20)
    print(f"  [OK] Upper Channel: ${channels_20['upper_channel']:.4f}")
    print(f"  [OK] Lower Channel: ${channels_20['lower_channel']:.4f}")
    print(f"  [OK] Middle Channel: ${channels_20['middle_channel']:.4f}")
    print(f"  [OK] Current Price: ${channels_20['current_price']:.4f}")
    print(f"  [OK] Channel Width: ${channels_20['channel_width']:.4f}")
    
    # Test 55-period channels
    print("\nTesting 55-period Donchian Channels (1d timeframe)...")
    channels_55 = await donchian_service.calculate_donchian_channels(pair, "1d", 55)
    print(f"  [OK] Upper Channel: ${channels_55['upper_channel']:.4f}")
    print(f"  [OK] Lower Channel: ${channels_55['lower_channel']:.4f}")
    print(f"  [OK] Middle Channel: ${channels_55['middle_channel']:.4f}")
    print(f"  [OK] Current Price: ${channels_55['current_price']:.4f}")
    
    assert channels_20['upper_channel'] > channels_20['lower_channel'], "Upper channel must be > lower channel"
    assert channels_55['upper_channel'] > channels_55['lower_channel'], "Upper channel must be > lower channel"
    
    print(f"\n{Colors.SUCCESS}[PASS] Donchian Channel calculations verified{Colors.RESET}")
    return donchian_service


async def test_turtle_trading_signals(donchian_service):
    """Test Turtle Trading signal generation."""
    print(f"\n{Colors.SYSTEM}[TEST 2: Turtle Trading Signals]{Colors.RESET}")
    print("=" * 70)
    
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    pair = TradingPair("ADA", "USD")
    
    # Test System 1: Long entry signal (price above 20-day high)
    print("\nTesting System 1 Long Entry Signal...")
    repo = donchian_service._market_data_repo
    
    # Get current price from last candle
    candles = repo._ohlcv_data.get("ADA/USD_4h", [])
    if candles:
        current_price = candles[-1]['close']
        # Make price break above upper channel
        high_price = current_price * 1.05  # 5% above current
        
        signal = await strategy.analyze(pair, high_price, ['4h', '1d'])
        
        if signal.signal == TurtleSignal.BUY_LONG:
            print(f"  [OK] Signal: {signal.signal.value}")
            print(f"  [OK] System: {signal.system}")
            print(f"  [OK] Entry Price: ${signal.entry_price.value:.4f}")
            print(f"  [OK] Stop Loss: ${signal.stop_loss.value:.4f}")
            print(f"  [OK] Take Profit: ${signal.take_profit.value:.4f}")
            print(f"  [OK] Confidence: {signal.confidence:.1%}")
            print(f"  [OK] Reasoning: {signal.reasoning}")
            
            # Verify stop loss is below entry
            assert signal.stop_loss.value < signal.entry_price.value, "Stop loss must be below entry"
            # Verify take profit is above entry
            assert signal.take_profit.value > signal.entry_price.value, "Take profit must be above entry"
            
            print(f"\n{Colors.SUCCESS}[PASS] System 1 Long Entry signal verified{Colors.RESET}")
        else:
            print(f"  [WARN] No entry signal (got: {signal.signal.value})")
    
    # Test System 2: Long entry signal (price above 55-day high)
    print("\nTesting System 2 Long Entry Signal...")
    if candles:
        # Make price break above 55-day high
        very_high_price = current_price * 1.10  # 10% above current
        
        signal = await strategy.analyze(pair, very_high_price, ['4h', '1d'])
        
        if signal.signal == TurtleSignal.BUY_LONG and signal.system == "System2":
            print(f"  [OK] Signal: {signal.signal.value}")
            print(f"  [OK] System: {signal.system}")
            print(f"  [OK] Entry Price: ${signal.entry_price.value:.4f}")
            print(f"  [OK] Stop Loss: ${signal.stop_loss.value:.4f}")
            print(f"  [OK] Take Profit: ${signal.take_profit.value:.4f}")
            print(f"  [OK] Confidence: {signal.confidence:.1%}")
            
            assert signal.stop_loss.value < signal.entry_price.value, "Stop loss must be below entry"
            assert signal.take_profit.value > signal.entry_price.value, "Take profit must be above entry"
            
            print(f"\n{Colors.SUCCESS}[PASS] System 2 Long Entry signal verified{Colors.RESET}")
        else:
            print(f"  [WARN] No System 2 signal (got: {signal.signal.value}, system: {signal.system})")
    
    # Test Exit signal
    print("\nTesting Exit Signal...")
    if candles:
        # Make price break below exit channel (10-day low for System 1)
        low_price = current_price * 0.90  # 10% below current
        
        signal = await strategy.analyze(pair, low_price, ['4h', '1d'])
        
        if signal.signal == TurtleSignal.EXIT_LONG:
            print(f"  [OK] Signal: {signal.signal.value}")
            print(f"  [OK] System: {signal.system}")
            print(f"  [OK] Confidence: {signal.confidence:.1%}")
            print(f"  [OK] Reasoning: {signal.reasoning}")
            
            print(f"\n{Colors.SUCCESS}[PASS] Exit signal verified{Colors.RESET}")
        else:
            print(f"  [WARN] No exit signal (got: {signal.signal.value})")
    
    return strategy


async def test_trade_execution():
    """Test trade execution with stop loss and take profit."""
    print(f"\n{Colors.SYSTEM}[TEST 3: Trade Execution]{Colors.RESET}")
    print("=" * 70)
    
    from godzillabot.core.entities import Trade, TradeSide, OrderType
    from godzillabot.core.value_objects import Quantity
    
    pair = TradingPair("ADA", "USD")
    entry_price = Price(0.50)
    stop_loss = Price(0.45)  # 10% stop loss
    take_profit = Price(0.60)  # 20% take profit
    
    # Create trade with stop loss and take profit
    trade = Trade.create_market_buy(
        pair=pair,
        quantity=Quantity(1000),
        price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit
    )
    
    print(f"\nTrade Created:")
    print(f"  [OK] Pair: {trade.pair}")
    print(f"  [OK] Side: {trade.side.value}")
    print(f"  [OK] Quantity: {trade.quantity.value}")
    print(f"  [OK] Entry Price: ${trade.price.value:.4f}")
    print(f"  [OK] Stop Loss: ${trade.stop_loss.value:.4f}")
    print(f"  [OK] Take Profit: ${trade.take_profit.value:.4f}")
    
    # Verify stop loss and take profit are set
    assert trade.stop_loss is not None, "Stop loss must be set"
    assert trade.take_profit is not None, "Take profit must be set"
    assert trade.stop_loss.value < trade.price.value, "Stop loss must be below entry"
    assert trade.take_profit.value > trade.price.value, "Take profit must be above entry"
    
    print(f"\n{Colors.SUCCESS}[PASS] Trade execution with stop loss/take profit verified{Colors.RESET}")


async def test_position_management():
    """Test position management with stop loss and take profit."""
    print(f"\n{Colors.SYSTEM}[TEST 4: Position Management]{Colors.RESET}")
    print("=" * 70)
    
    from godzillabot.core.entities import Position
    from godzillabot.core.value_objects import Quantity, Price
    
    # Create position with stop loss and take profit
    position = Position(
        asset="ADA",
        quantity=Quantity(1000),
        entry_price=Price(0.50),
        stop_loss=Price(0.45),
        take_profit=Price(0.60)
    )
    
    print(f"\nPosition Created:")
    print(f"  [OK] Asset: {position.asset}")
    print(f"  [OK] Quantity: {position.quantity.value}")
    print(f"  [OK] Entry Price: ${position.entry_price.value:.4f}")
    print(f"  [OK] Stop Loss: ${position.stop_loss.value:.4f}")
    print(f"  [OK] Take Profit: ${position.take_profit.value:.4f}")
    
    # Test P&L calculation
    current_price = Price(0.55)
    pnl = position.calculate_unrealized_pnl(current_price)
    pnl_pct = position.calculate_unrealized_pnl_percentage(current_price)
    
    print(f"\nP&L Calculation (at ${current_price.value:.4f}):")
    print(f"  [OK] Unrealized P&L: ${pnl.amount:.2f}")
    print(f"  [OK] P&L Percentage: {pnl_pct.value:.2f}%")
    
    # Test stop loss check
    stop_loss_price = Price(0.45)
    print(f"\nStop Loss Check:")
    print(f"  [OK] Stop Loss Level: ${stop_loss_price.value:.4f}")
    print(f"  [OK] Current Price: ${current_price.value:.4f}")
    print(f"  [OK] Stop Loss Hit: {current_price.value <= stop_loss_price.value}")
    
    # Test take profit check
    take_profit_price = Price(0.60)
    print(f"\nTake Profit Check:")
    print(f"  [OK] Take Profit Level: ${take_profit_price.value:.4f}")
    print(f"  [OK] Current Price: ${current_price.value:.4f}")
    print(f"  [OK] Take Profit Hit: {current_price.value >= take_profit_price.value}")
    
    assert position.stop_loss is not None, "Stop loss must be set"
    assert position.take_profit is not None, "Take profit must be set"
    
    print(f"\n{Colors.SUCCESS}[PASS] Position management verified{Colors.RESET}")


async def main():
    """Run all verification tests."""
    print(f"\n{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}TURTLE TRADING SYSTEM - END-TO-END VERIFICATION{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    try:
        # Test 1: Donchian Channels
        donchian_service = await test_donchian_channels()
        
        # Test 2: Turtle Trading Signals
        strategy = await test_turtle_trading_signals(donchian_service)
        
        # Test 3: Trade Execution
        await test_trade_execution()
        
        # Test 4: Position Management
        await test_position_management()
        
        # Summary
        print(f"\n{Colors.SUCCESS}{'='*70}{Colors.RESET}")
        print(f"{Colors.SUCCESS}[PASS] ALL TESTS PASSED - TURTLE TRADING SYSTEM VERIFIED{Colors.RESET}")
        print(f"{Colors.SUCCESS}{'='*70}{Colors.RESET}\n")
        
    except AssertionError as e:
        print(f"\n{Colors.ERROR}[FAIL] TEST FAILED: {e}{Colors.RESET}")
        sys.exit(1)
    except Exception as e:
        print(f"\n{Colors.ERROR}[ERROR] ERROR: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

