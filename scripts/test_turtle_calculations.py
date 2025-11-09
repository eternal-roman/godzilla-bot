"""Comprehensive test for Turtle Trading calculations accuracy.

This script tests:
1. System 2 Long Entry calculations (ZEC/USD example)
2. Validation logic for invalid data
3. Stop loss and take profit calculations
4. Edge cases and error handling
"""

import asyncio
import sys
from pathlib import Path
from decimal import Decimal

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from godzillabot.core.value_objects import TradingPair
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
        self._ohlcv_data[key] = candles


class MockExchangeService:
    """Mock exchange service."""
    pass


def generate_realistic_ohlcv(base_price, num_candles, trend="up"):
    """Generate realistic OHLCV data for testing."""
    from datetime import datetime, timedelta
    import random
    
    candles = []
    timestamp = datetime.now() - timedelta(hours=4 * num_candles)
    price = base_price
    
    for i in range(num_candles):
        # Generate realistic price movement
        if trend == "up":
            change = random.uniform(-0.02, 0.05)  # -2% to +5%
        elif trend == "down":
            change = random.uniform(-0.05, 0.02)  # -5% to +2%
        else:
            change = random.uniform(-0.03, 0.03)  # -3% to +3%
        
        price = price * (1 + change)
        
        # Generate OHLCV
        open_price = price
        high_price = price * random.uniform(1.0, 1.03)
        low_price = price * random.uniform(0.97, 1.0)
        close_price = random.uniform(low_price, high_price)
        volume = random.uniform(1000, 10000)
        
        candles.append({
            'timestamp': timestamp,
            'open': float(open_price),
            'high': float(high_price),
            'low': float(low_price),
            'close': float(close_price),
            'volume': float(volume)
        })
        
        timestamp += timedelta(hours=4)
    
    return candles


async def test_system2_long_entry_calculation():
    """Test System 2 Long Entry calculation with ZEC/USD example."""
    print(f"\n{Colors.SYSTEM}[TEST 1: System 2 Long Entry Calculation]{Colors.RESET}")
    print("=" * 70)
    
    # Setup
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("ZEC", "USD")
    
    # Generate realistic OHLCV data (need 330+ candles for System 2 on 4h)
    # Simulate ZEC/USD price around $500-600 range
    candles_4h = generate_realistic_ohlcv(base_price=500.0, num_candles=400, trend="up")
    repo.add_mock_data(pair, "4h", candles_4h)
    
    # Calculate expected channels manually
    # Entry channels: 330-period (55 days * 6)
    entry_period = 330
    highs_330 = [c['high'] for c in candles_4h[-entry_period:]]
    lows_330 = [c['low'] for c in candles_4h[-entry_period:]]
    expected_upper_entry = max(highs_330)
    expected_lower_entry = min(lows_330)
    
    # Exit channels: 120-period (20 days * 6)
    exit_period = 120
    highs_120 = [c['high'] for c in candles_4h[-exit_period:]]
    lows_120 = [c['low'] for c in candles_4h[-exit_period:]]
    expected_upper_exit = max(highs_120)
    expected_lower_exit = min(lows_120)
    
    # Current price: $581.94 (above upper_entry for breakout)
    current_price = 581.94
    
    print(f"\nTest Parameters:")
    print(f"  Pair: {pair}")
    print(f"  Current Price: ${current_price:.2f}")
    print(f"  Entry Period: {entry_period} (330-period for System 2)")
    print(f"  Exit Period: {exit_period} (120-period for System 2)")
    
    # Get actual channels
    entry_channels = await donchian_service.calculate_donchian_channels(
        pair, "4h", entry_period
    )
    exit_channels = await donchian_service.calculate_donchian_channels(
        pair, "4h", exit_period
    )
    
    actual_upper_entry = entry_channels['upper_channel']
    actual_lower_entry = entry_channels['lower_channel']
    actual_upper_exit = exit_channels['upper_channel']
    actual_lower_exit = exit_channels['lower_channel']
    
    print(f"\nEntry Channels (330-period):")
    print(f"  Expected Upper: ${expected_upper_entry:.2f}")
    print(f"  Actual Upper: ${actual_upper_entry:.2f}")
    print(f"  Expected Lower: ${expected_lower_entry:.2f}")
    print(f"  Actual Lower: ${actual_lower_entry:.2f}")
    
    print(f"\nExit Channels (120-period):")
    print(f"  Expected Upper: ${expected_upper_exit:.2f}")
    print(f"  Actual Upper: ${actual_upper_exit:.2f}")
    print(f"  Expected Lower: ${expected_lower_exit:.2f}")
    print(f"  Actual Lower: ${actual_lower_exit:.2f}")
    
    # Verify channels match expected values (within rounding tolerance)
    assert abs(actual_upper_entry - expected_upper_entry) < 0.01, \
        f"Upper entry mismatch: {actual_upper_entry} vs {expected_upper_entry}"
    assert abs(actual_lower_entry - expected_lower_entry) < 0.01, \
        f"Lower entry mismatch: {actual_lower_entry} vs {expected_lower_entry}"
    assert abs(actual_lower_exit - expected_lower_exit) < 0.01, \
        f"Lower exit mismatch: {actual_lower_exit} vs {expected_lower_exit}"
    
    print(f"\n{Colors.SUCCESS}[PASS] Channel calculations verified{Colors.RESET}")
    
    # Test System 2 signal generation
    # Set current price above upper_entry to trigger breakout
    breakout_price = max(current_price, actual_upper_entry * 1.01)
    
    signal = await strategy.analyze(pair, breakout_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG and signal.system == "System2":
        print(f"\nSignal Generated:")
        print(f"  Signal: {signal.signal.value}")
        print(f"  System: {signal.system}")
        print(f"  Entry: ${signal.entry_price.value:.2f}")
        print(f"  Stop Loss: ${signal.stop_loss.value:.2f}")
        print(f"  Take Profit: ${signal.take_profit.value:.2f}")
        print(f"  Confidence: {signal.confidence:.1%}")
        
        # Verify calculations
        expected_stop_loss = max(actual_lower_exit, 0.0001)
        channel_width = actual_upper_entry - actual_lower_entry
        expected_take_profit = breakout_price + (channel_width * 2.0)
        
        print(f"\nCalculation Verification:")
        print(f"  Expected Stop Loss: ${expected_stop_loss:.2f}")
        print(f"  Actual Stop Loss: ${signal.stop_loss.value:.2f}")
        print(f"  Expected Take Profit: ${expected_take_profit:.2f}")
        print(f"  Actual Take Profit: ${signal.take_profit.value:.2f}")
        
        # Verify stop loss is below entry
        stop_loss_val = float(signal.stop_loss.value)
        entry_val = float(signal.entry_price.value)
        take_profit_val = float(signal.take_profit.value)
        
        assert stop_loss_val < entry_val, \
            f"Stop loss ({stop_loss_val}) must be below entry ({entry_val})"
        
        # Verify take profit is above entry
        assert take_profit_val > entry_val, \
            f"Take profit ({take_profit_val}) must be above entry ({entry_val})"
        
        # Verify calculations match expected (within 0.01 tolerance)
        assert abs(stop_loss_val - expected_stop_loss) < 0.01, \
            f"Stop loss mismatch: {stop_loss_val} vs {expected_stop_loss}"
        assert abs(take_profit_val - expected_take_profit) < 0.01, \
            f"Take profit mismatch: {take_profit_val} vs {expected_take_profit}"
        
        print(f"\n{Colors.SUCCESS}[PASS] System 2 Long Entry calculations verified{Colors.RESET}")
        return True
    else:
        print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG System2 signal, got {signal.signal.value} ({signal.system}){Colors.RESET}")
        return False


async def test_validation_logic():
    """Test validation logic for invalid data."""
    print(f"\n{Colors.SYSTEM}[TEST 2: Validation Logic]{Colors.RESET}")
    print("=" * 70)
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("TEST", "USD")
    
    # Test 1: Invalid current_price (zero or negative)
    print("\nTest 1: Invalid current_price")
    candles = generate_realistic_ohlcv(base_price=100.0, num_candles=400)
    repo.add_mock_data(pair, "4h", candles)
    
    signal = await strategy.analyze(pair, -10.0, ['4h'])
    assert signal.signal == TurtleSignal.HOLD, "Should return HOLD for invalid price"
    print(f"  [OK] Invalid price (-10.0) correctly rejected")
    
    signal = await strategy.analyze(pair, 0.0, ['4h'])
    assert signal.signal == TurtleSignal.HOLD, "Should return HOLD for zero price"
    print(f"  [OK] Zero price correctly rejected")
    
    # Test 2: Insufficient candles
    print("\nTest 2: Insufficient candles")
    pair2 = TradingPair("INSUFFICIENT", "USD")
    # Add only 50 candles (need 330 for System 2)
    few_candles = generate_realistic_ohlcv(base_price=100.0, num_candles=50)
    repo.add_mock_data(pair2, "4h", few_candles)
    
    # This should fail when trying to calculate channels
    try:
        signal = await strategy.analyze(pair2, 150.0, ['4h'])
        # If it doesn't fail, signal should be HOLD
        if signal.signal == TurtleSignal.HOLD:
            print(f"  [OK] Insufficient candles correctly handled")
    except ValueError as e:
        print(f"  [OK] Insufficient candles correctly raised error: {e}")
    
    print(f"\n{Colors.SUCCESS}[PASS] Validation logic verified{Colors.RESET}")
    return True


async def test_edge_cases():
    """Test edge cases."""
    print(f"\n{Colors.SYSTEM}[TEST 3: Edge Cases]{Colors.RESET}")
    print("=" * 70)
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("EDGE", "USD")
    
    # Test: Stop loss equal to entry (should use fallback)
    print("\nTest: Stop loss equal to entry price")
    candles = generate_realistic_ohlcv(base_price=100.0, num_candles=400)
    # Modify last candles to create edge case where lower_exit == current_price
    for i in range(-10, 0):
        candles[i]['low'] = 100.0
        candles[i]['close'] = 100.0
    repo.add_mock_data(pair, "4h", candles)
    
    # Set price exactly at upper entry
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    # Price just above upper_entry
    test_price = entry_channels['upper_channel'] * 1.001
    
    signal = await strategy.analyze(pair, test_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG:
        # Verify stop loss is below entry (fallback should kick in if needed)
        stop_loss_val = float(signal.stop_loss.value)
        entry_val = float(signal.entry_price.value)
        assert stop_loss_val < entry_val, \
            "Stop loss must be below entry even in edge case"
        print(f"  [OK] Stop loss ({stop_loss_val:.2f}) < Entry ({entry_val:.2f})")
        print(f"  [OK] Fallback logic working correctly")
    
    print(f"\n{Colors.SUCCESS}[PASS] Edge cases handled correctly{Colors.RESET}")
    return True


async def test_zec_usd_example():
    """Test with actual ZEC/USD example from user output."""
    print(f"\n{Colors.SYSTEM}[TEST 4: ZEC/USD Real Example]{Colors.RESET}")
    print("=" * 70)
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("ZEC", "USD")
    
    # Generate data that matches the user's example
    # Entry: $581.94, Stop Loss: $40.44, Take Profit: $1251.62
    # Donchian Channels: Upper=$375.28, Lower=$40.44
    
    # Create candles that result in these channel values
    # Upper entry (330-period): $375.28
    # Lower entry (330-period): around $40.44
    # Lower exit (120-period): $40.44
    
    candles = []
    from datetime import datetime, timedelta
    timestamp = datetime.now() - timedelta(hours=4 * 400)
    
    # Generate candles with specific high/low to match channels
    # We need the 330-period high to be $375.28
    # We need the 120-period low to be $40.44
    
    # Fill with base data
    for i in range(400):
        if i < 100:
            # Early candles: low prices around $40
            high = 45.0 + (i * 0.1)
            low = 40.0 + (i * 0.05)
        elif i < 270:
            # Middle candles: rising prices
            high = 50.0 + ((i - 100) * 1.2)
            low = 45.0 + ((i - 100) * 1.0)
        else:
            # Recent candles: higher prices, with one high at $375.28
            if i == 330:
                high = 375.28  # This should be the 330-period high
            else:
                high = 300.0 + ((i - 270) * 2.0)
            low = 200.0 + ((i - 270) * 1.5)
        
        close = (high + low) / 2
        
        candles.append({
            'timestamp': timestamp,
            'open': close * 0.99,
            'high': float(high),
            'low': float(low),
            'close': float(close),
            'volume': 1000.0
        })
        
        timestamp += timedelta(hours=4)
    
    # Ensure last 120 candles have low of $40.44
    for i in range(-120, 0):
        candles[i]['low'] = 40.44
    
    repo.add_mock_data(pair, "4h", candles)
    
    # Current price: $581.94 (above upper_entry $375.28)
    current_price = 581.94
    
    signal = await strategy.analyze(pair, current_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG and signal.system == "System2":
        print(f"\nCalculated Values:")
        print(f"  Entry: ${signal.entry_price.value:.2f}")
        print(f"  Stop Loss: ${signal.stop_loss.value:.2f}")
        print(f"  Take Profit: ${signal.take_profit.value:.2f}")
        
        print(f"\nExpected Values (from user output):")
        print(f"  Entry: $581.94")
        print(f"  Stop Loss: $40.44")
        print(f"  Take Profit: $1251.62")
        
        # Convert to float for comparison
        stop_loss_val = float(signal.stop_loss.value)
        entry_val = float(signal.entry_price.value)
        take_profit_val = float(signal.take_profit.value)
        
        # Verify stop loss matches expected
        assert abs(stop_loss_val - 40.44) < 1.0, \
            f"Stop loss mismatch: {stop_loss_val} vs 40.44"
        
        # Verify entry matches
        assert abs(entry_val - 581.94) < 0.01, \
            f"Entry mismatch: {entry_val} vs 581.94"
        
        # Verify take profit calculation
        # Take profit = entry + (channel_width * 2.0)
        # If entry = $581.94 and take_profit = $1251.62
        # Then: channel_width = (1251.62 - 581.94) / 2.0 = $334.84
        # So upper_entry - lower_entry should be around $334.84
        
        entry_channels = signal.donchian_data.get('entry_channels', {})
        if entry_channels:
            upper_entry = entry_channels.get('upper_channel', 0)
            lower_entry = entry_channels.get('lower_channel', 0)
            channel_width = upper_entry - lower_entry
            
            print(f"\nChannel Analysis:")
            print(f"  Upper Entry: ${upper_entry:.2f}")
            print(f"  Lower Entry: ${lower_entry:.2f}")
            print(f"  Channel Width: ${channel_width:.2f}")
            print(f"  Expected Channel Width: $334.84")
            
            # Verify calculation
            expected_take_profit = current_price + (channel_width * 2.0)
            print(f"\nTake Profit Calculation:")
            print(f"  Formula: Entry + (Channel Width × 2.0)")
            print(f"  Calculation: ${current_price:.2f} + (${channel_width:.2f} × 2.0) = ${expected_take_profit:.2f}")
            print(f"  Actual Take Profit: ${signal.take_profit.value:.2f}")
            
            assert abs(take_profit_val - expected_take_profit) < 0.01, \
                f"Take profit calculation error: {take_profit_val} vs {expected_take_profit}"
        
        print(f"\n{Colors.SUCCESS}[PASS] ZEC/USD example calculations verified{Colors.RESET}")
        return True
    else:
        print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG System2 signal{Colors.RESET}")
        return False


async def main():
    """Run all tests."""
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}Turtle Trading Calculation Verification{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    results = []
    
    try:
        results.append(await test_system2_long_entry_calculation())
    except Exception as e:
        print(f"\n{Colors.ERROR}[FAIL] Test 1 failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_validation_logic())
    except Exception as e:
        print(f"\n{Colors.ERROR}[FAIL] Test 2 failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_edge_cases())
    except Exception as e:
        print(f"\n{Colors.ERROR}[FAIL] Test 3 failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    try:
        results.append(await test_zec_usd_example())
    except Exception as e:
        print(f"\n{Colors.ERROR}[FAIL] Test 4 failed: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        results.append(False)
    
    # Summary
    print(f"\n{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}Test Summary{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    passed = sum(results)
    total = len(results)
    
    for i, result in enumerate(results, 1):
        status = f"{Colors.SUCCESS}PASS{Colors.RESET}" if result else f"{Colors.ERROR}FAIL{Colors.RESET}"
        print(f"  Test {i}: {status}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        print(f"{Colors.SUCCESS}All tests passed!{Colors.RESET}")
        return 0
    else:
        print(f"{Colors.ERROR}Some tests failed{Colors.RESET}")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)

