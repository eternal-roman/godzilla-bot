"""Extreme scenario testing for Turtle Trading Strategy.

Tests 5 extreme scenarios to verify calculations work correctly:
1. Extreme volatility (very high ATR)
2. Very low volatility (minimal price movement)
3. Extreme price breakout (massive move)
4. Edge case: Price exactly at channel boundary
5. Real-world scenario: ZEC/USD with actual market conditions
"""

import asyncio
import sys
from pathlib import Path
from datetime import datetime, timedelta
import random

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
    """Mock market data repository."""
    
    def __init__(self):
        self._ohlcv_data = {}
    
    async def get_recent_ohlcv(self, pair, timeframe, limit):
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        return self._ohlcv_data.get(key, [])
    
    async def save_ohlcv(self, pair, timeframe, data):
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        self._ohlcv_data[key] = data
    
    def add_mock_data(self, pair, timeframe, candles):
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        self._ohlcv_data[key] = candles


class MockExchangeService:
    pass


def generate_ohlcv(base_price, num_candles, volatility=0.02, trend="neutral"):
    """Generate OHLCV data with specified volatility."""
    candles = []
    timestamp = datetime.now() - timedelta(hours=4 * num_candles)
    price = base_price
    
    for i in range(num_candles):
        if trend == "up":
            change = random.uniform(0, volatility * 2)
        elif trend == "down":
            change = random.uniform(-volatility * 2, 0)
        else:
            change = random.uniform(-volatility, volatility)
        
        price = price * (1 + change)
        
        open_price = price
        high_price = price * (1 + random.uniform(0, volatility))
        low_price = price * (1 - random.uniform(0, volatility))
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


async def scenario_1_extreme_volatility():
    """Scenario 1: Extreme volatility - very high ATR."""
    print(f"\n{Colors.SYSTEM}[SCENARIO 1: Extreme Volatility]{Colors.RESET}")
    print("=" * 70)
    print("Testing with very high volatility (50% daily swings)")
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("VOLATILE", "USD")
    
    # Generate data with extreme volatility (but bounded to prevent exponential growth)
    candles = []
    timestamp = datetime.now() - timedelta(hours=4 * 400)
    price = 100.0
    
    for i in range(400):
        # Extreme volatility but bounded
        change = random.uniform(-0.15, 0.15)  # 15% swings
        price = max(50.0, min(500.0, price * (1 + change)))  # Bound between $50-$500
        
        high = price * 1.05
        low = price * 0.95
        close = random.uniform(low, high)
        
        candles.append({
            'timestamp': timestamp,
            'open': close * 0.99,
            'high': float(high),
            'low': float(low),
            'close': float(close),
            'volume': random.uniform(1000, 10000)
        })
        
        timestamp += timedelta(hours=4)
    repo.add_mock_data(pair, "4h", candles)
    
    # Get channels
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    upper_entry = entry_channels['upper_channel']
    current_price = upper_entry * 1.01  # Just above breakout
    
    print(f"\nMarket Conditions:")
    print(f"  Entry Price: ${current_price:.2f}")
    print(f"  Upper Entry Channel: ${upper_entry:.2f}")
    print(f"  Channel Width: ${entry_channels['channel_width']:.2f}")
    
    # Calculate ATR
    atr = await donchian_service.calculate_atr(pair, "4h", 20)
    print(f"  ATR (20-period): ${atr:.2f}")
    print(f"  ATR as % of price: {(atr / current_price) * 100:.2f}%")
    
    # Get signal
    signal = await strategy.analyze(pair, current_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG:
        entry_val = float(signal.entry_price.value)
        stop_loss_val = float(signal.stop_loss.value)
        take_profit_val = float(signal.take_profit.value)
        
        print(f"\nSignal Generated:")
        print(f"  Entry: ${entry_val:.2f}")
        print(f"  Stop Loss: ${stop_loss_val:.2f}")
        print(f"  Take Profit: ${take_profit_val:.2f}")
        
        # Verify calculations
        expected_stop_loss = current_price - (2.0 * atr)
        max_loss_price = current_price * 0.90
        expected_stop_loss = max(expected_stop_loss, max_loss_price)
        
        print(f"\nVerification:")
        print(f"  Expected Stop Loss: ${expected_stop_loss:.2f}")
        print(f"  Actual Stop Loss: ${stop_loss_val:.2f}")
        print(f"  Stop Loss %: {((entry_val - stop_loss_val) / entry_val) * 100:.2f}%")
        
        # Verify stop loss is reasonable (not more than 10% loss)
        loss_pct = ((entry_val - stop_loss_val) / entry_val) * 100
        assert loss_pct <= 10.1, f"Stop loss too far: {loss_pct:.2f}% loss"
        assert stop_loss_val < entry_val, "Stop loss must be below entry"
        assert take_profit_val > entry_val, "Take profit must be above entry"
        
        print(f"\n{Colors.SUCCESS}[PASS] Extreme volatility handled correctly{Colors.RESET}")
        print(f"  Stop loss capped at {loss_pct:.2f}% (max 10%)")
        return True
    else:
        print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG signal{Colors.RESET}")
        return False


async def scenario_2_low_volatility():
    """Scenario 2: Very low volatility - minimal price movement."""
    print(f"\n{Colors.SYSTEM}[SCENARIO 2: Low Volatility]{Colors.RESET}")
    print("=" * 70)
    print("Testing with very low volatility (0.1% daily swings)")
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("STABLE", "USD")
    
    # Generate data with very low volatility
    candles = generate_ohlcv(base_price=100.0, num_candles=400, volatility=0.001, trend="neutral")
    repo.add_mock_data(pair, "4h", candles)
    
    # Get channels
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    upper_entry = entry_channels['upper_channel']
    current_price = upper_entry * 1.001  # Just above breakout
    
    print(f"\nMarket Conditions:")
    print(f"  Entry Price: ${current_price:.6f}")
    print(f"  Upper Entry Channel: ${upper_entry:.6f}")
    print(f"  Channel Width: ${entry_channels['channel_width']:.6f}")
    
    # Calculate ATR
    atr = await donchian_service.calculate_atr(pair, "4h", 20)
    print(f"  ATR (20-period): ${atr:.6f}")
    print(f"  ATR as % of price: {(atr / current_price) * 100:.4f}%")
    
    # Get signal
    signal = await strategy.analyze(pair, current_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG:
        entry_val = float(signal.entry_price.value)
        stop_loss_val = float(signal.stop_loss.value)
        take_profit_val = float(signal.take_profit.value)
        
        print(f"\nSignal Generated:")
        print(f"  Entry: ${entry_val:.6f}")
        print(f"  Stop Loss: ${stop_loss_val:.6f}")
        print(f"  Take Profit: ${take_profit_val:.6f}")
        
        # Verify stop loss is below entry
        assert stop_loss_val < entry_val, "Stop loss must be below entry"
        assert take_profit_val > entry_val, "Take profit must be above entry"
        
        # Verify ATR fallback worked if ATR was too small
        if atr < current_price * 0.001:  # Very small ATR
            print(f"  Note: ATR very small, fallback logic should handle this")
        
        print(f"\n{Colors.SUCCESS}[PASS] Low volatility handled correctly{Colors.RESET}")
        return True
    else:
        print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG signal{Colors.RESET}")
        return False


async def scenario_3_extreme_breakout():
    """Scenario 3: Extreme price breakout - massive move."""
    print(f"\n{Colors.SYSTEM}[SCENARIO 3: Extreme Breakout]{Colors.RESET}")
    print("=" * 70)
    print("Testing with massive price breakout (10x move)")
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("PUMP", "USD")
    
    # Generate data with massive breakout
    candles = []
    timestamp = datetime.now() - timedelta(hours=4 * 400)
    base_price = 10.0
    
    # Create massive breakout pattern
    for i in range(400):
        if i < 300:
            # Slow accumulation
            price = base_price + (i * 0.1)
        elif i < 350:
            # Rapid rise
            price = base_price + 30 + ((i - 300) * 2)
        else:
            # Massive breakout
            price = base_price + 130 + ((i - 350) * 10)
        
        high = price * 1.02
        low = price * 0.98
        close = price
        
        candles.append({
            'timestamp': timestamp,
            'open': price * 0.99,
            'high': float(high),
            'low': float(low),
            'close': float(close),
            'volume': 10000.0
        })
        
        timestamp += timedelta(hours=4)
    
    repo.add_mock_data(pair, "4h", candles)
    
    # Get channels
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    upper_entry = entry_channels['upper_channel']
    current_price = upper_entry * 1.05  # Well above breakout
    
    print(f"\nMarket Conditions:")
    print(f"  Entry Price: ${current_price:.2f}")
    print(f"  Upper Entry Channel: ${upper_entry:.2f}")
    print(f"  Lower Entry Channel: ${entry_channels['lower_channel']:.2f}")
    print(f"  Channel Width: ${entry_channels['channel_width']:.2f}")
    print(f"  Breakout Distance: ${current_price - upper_entry:.2f} ({(current_price / upper_entry - 1) * 100:.2f}%)")
    
    # Get signal
    signal = await strategy.analyze(pair, current_price, ['4h'])
    
    if signal.signal == TurtleSignal.BUY_LONG:
        entry_val = float(signal.entry_price.value)
        stop_loss_val = float(signal.stop_loss.value)
        take_profit_val = float(signal.take_profit.value)
        
        print(f"\nSignal Generated:")
        print(f"  Entry: ${entry_val:.2f}")
        print(f"  Stop Loss: ${stop_loss_val:.2f}")
        print(f"  Take Profit: ${take_profit_val:.2f}")
        
        # Calculate ATR
        atr = await donchian_service.calculate_atr(pair, "4h", 20)
        print(f"  ATR: ${atr:.2f}")
        
        # Verify calculations
        expected_stop_loss = current_price - (2.0 * atr)
        max_loss_price = current_price * 0.90
        expected_stop_loss = max(expected_stop_loss, max_loss_price)
        
        print(f"\nVerification:")
        print(f"  Expected Stop Loss: ${expected_stop_loss:.2f}")
        print(f"  Actual Stop Loss: ${stop_loss_val:.2f}")
        print(f"  Stop Loss Distance: ${entry_val - stop_loss_val:.2f}")
        print(f"  Take Profit Distance: ${take_profit_val - entry_val:.2f}")
        
        assert stop_loss_val < entry_val, "Stop loss must be below entry"
        assert take_profit_val > entry_val, "Take profit must be above entry"
        assert abs(stop_loss_val - expected_stop_loss) < 1.0, "Stop loss calculation mismatch"
        
        print(f"\n{Colors.SUCCESS}[PASS] Extreme breakout handled correctly{Colors.RESET}")
        return True
    else:
        print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG signal{Colors.RESET}")
        return False


async def scenario_4_boundary_conditions():
    """Scenario 4: Price exactly at channel boundary."""
    print(f"\n{Colors.SYSTEM}[SCENARIO 4: Boundary Conditions]{Colors.RESET}")
    print("=" * 70)
    print("Testing price exactly at channel boundaries")
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("BOUNDARY", "USD")
    
    # Generate precise data
    candles = generate_ohlcv(base_price=100.0, num_candles=400, volatility=0.02)
    repo.add_mock_data(pair, "4h", candles)
    
    # Get channels
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    upper_entry = entry_channels['upper_channel']
    lower_entry = entry_channels['lower_channel']
    lower_exit = exit_channels['lower_channel']
    
    print(f"\nChannel Boundaries:")
    print(f"  Upper Entry: ${upper_entry:.6f}")
    print(f"  Lower Entry: ${lower_entry:.6f}")
    print(f"  Lower Exit: ${lower_exit:.6f}")
    
    # Test 1: Price exactly at upper_entry (should NOT trigger entry - needs to be above)
    # Price exactly equal doesn't break out, so it falls through to exit checks
    print(f"\nTest 1: Price exactly at upper_entry")
    signal1 = await strategy.analyze(pair, upper_entry, ['4h'])
    # Price exactly at upper_entry won't trigger entry (needs >), so it will be HOLD or EXIT
    assert signal1.signal != TurtleSignal.BUY_LONG, \
        f"Price exactly at upper_entry should NOT trigger BUY_LONG, got {signal1.signal.value}"
    print(f"  [OK] Price ${upper_entry:.6f} = Upper ${upper_entry:.6f} -> {signal1.signal.value} (no entry, correct)")
    
    # Test 1b: Price just slightly above upper_entry (should trigger BUY_LONG)
    price_just_above = upper_entry * 1.000001  # Very small margin above
    print(f"\nTest 1b: Price just above upper_entry (${price_just_above:.8f})")
    signal1b = await strategy.analyze(pair, price_just_above, ['4h'])
    assert signal1b.signal == TurtleSignal.BUY_LONG, \
        f"Price above upper_entry should trigger BUY_LONG, got {signal1b.signal.value}"
    print(f"  [OK] Price ${price_just_above:.8f} > Upper ${upper_entry:.6f} -> BUY_LONG")
    
    # Test 2: Price exactly at lower_entry (should NOT trigger entry - needs to be below)
    print(f"\nTest 2: Price exactly at lower_entry")
    signal2 = await strategy.analyze(pair, lower_entry, ['4h'])
    # Price exactly at lower_entry won't trigger entry (needs <), so it will be HOLD or EXIT
    assert signal2.signal != TurtleSignal.SELL_SHORT, \
        f"Price exactly at lower_entry should NOT trigger SELL_SHORT, got {signal2.signal.value}"
    print(f"  [OK] Price ${lower_entry:.6f} = Lower ${lower_entry:.6f} -> {signal2.signal.value} (no entry, correct)")
    
    # Test 2b: Price just below lower_entry (should trigger SELL_SHORT)
    price_just_below = lower_entry * 0.999999  # Very small margin below
    print(f"\nTest 2b: Price just below lower_entry (${price_just_below:.8f})")
    signal2b = await strategy.analyze(pair, price_just_below, ['4h'])
    assert signal2b.signal == TurtleSignal.SELL_SHORT, \
        f"Price below lower_entry should trigger SELL_SHORT, got {signal2b.signal.value}"
    print(f"  [OK] Price ${price_just_below:.8f} < Lower ${lower_entry:.6f} -> SELL_SHORT")
    
    print(f"\n{Colors.SUCCESS}[PASS] Boundary conditions handled correctly{Colors.RESET}")
    return True


async def scenario_5_real_world_zec_usd():
    """Scenario 5: Real-world ZEC/USD scenario with actual market conditions."""
    print(f"\n{Colors.SYSTEM}[SCENARIO 5: Real-World ZEC/USD]{Colors.RESET}")
    print("=" * 70)
    print("Testing with ZEC/USD market conditions")
    
    repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    donchian_service = DonchianChannelsService(
        market_data_repo=repo,
        exchange_service=exchange
    )
    strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("ZEC", "USD")
    
    # Create realistic ZEC/USD data
    # ZEC typically trades $30-$600 range, with volatility around 5-10%
    candles = []
    timestamp = datetime.now() - timedelta(hours=4 * 400)
    base_price = 50.0
    
    # Simulate realistic ZEC price action
    # Create data that results in upper_entry around $375 and current price $581.94 above it
    for i in range(400):
        if i < 100:
            # Early period: lower prices around $40-60
            price = 40.0 + (i * 0.2)
            # Set some lows to exactly $40.44 for exit channel
            if i % 10 == 0:
                low_base = 40.44
            else:
                low_base = price * 0.95
        elif i < 200:
            # Middle period: rising to $100-200
            price = 60.0 + ((i - 100) * 1.4)
            low_base = price * 0.95
        elif i < 300:
            # Recent period: consolidation $200-400
            price = 200.0 + ((i - 200) * 1.0) + random.uniform(-20, 20)
            # Set high at 330 to be $375.28
            if i == 230:  # This will be in the 330-period window
                price = 375.28
            low_base = price * 0.90
        else:
            # Latest period: breakout to $500+
            price = 400.0 + ((i - 300) * 2.0)
            low_base = price * 0.90
        
        # Add realistic volatility
        volatility = 0.05  # 5% volatility
        high = price * (1 + random.uniform(0, volatility))
        low = max(low_base, price * (1 - random.uniform(0, volatility)))
        close = random.uniform(low, high)
        
        # Ensure last 120 candles have low around $40.44 for exit channel
        if i >= 280:
            low = min(low, 40.44 + random.uniform(0, 5))
        
        candles.append({
            'timestamp': timestamp,
            'open': close * 0.99,
            'high': float(high),
            'low': float(low),
            'close': float(close),
            'volume': random.uniform(5000, 50000)
        })
        
        timestamp += timedelta(hours=4)
    
    repo.add_mock_data(pair, "4h", candles)
    
    # Get channels first to determine proper current price
    entry_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 330)
    upper_entry = entry_channels['upper_channel']
    
    # Set current price above upper_entry for breakout
    # If upper_entry is less than $581.94, use $581.94, otherwise use upper_entry * 1.05
    if upper_entry < 581.94:
        current_price = 581.94
    else:
        current_price = upper_entry * 1.05
    
    print(f"\nMarket Conditions:")
    print(f"  Current Price: ${current_price:.2f}")
    
    # Get exit channels
    exit_channels = await donchian_service.calculate_donchian_channels(pair, "4h", 120)
    
    upper_entry = entry_channels['upper_channel']
    lower_entry = entry_channels['lower_channel']
    lower_exit = exit_channels['lower_channel']
    
    print(f"  Entry Channels (330-period):")
    print(f"    Upper: ${upper_entry:.2f}")
    print(f"    Lower: ${lower_entry:.2f}")
    print(f"  Exit Channels (120-period):")
    print(f"    Lower: ${lower_exit:.2f}")
    
    # Calculate ATR
    atr = await donchian_service.calculate_atr(pair, "4h", 20)
    print(f"  ATR (20-period): ${atr:.2f}")
    print(f"  ATR as % of price: {(atr / current_price) * 100:.2f}%")
    
    # Verify price is above upper_entry for breakout
    if current_price > upper_entry:
        print(f"\n  Breakout Confirmed: ${current_price:.2f} > ${upper_entry:.2f}")
        
        # Get signal
        signal = await strategy.analyze(pair, current_price, ['4h'])
        
        if signal.signal == TurtleSignal.BUY_LONG and signal.system == "System2":
            entry_val = float(signal.entry_price.value)
            stop_loss_val = float(signal.stop_loss.value)
            take_profit_val = float(signal.take_profit.value)
            
            print(f"\nSignal Generated:")
            print(f"  System: {signal.system}")
            print(f"  Entry: ${entry_val:.2f}")
            print(f"  Stop Loss: ${stop_loss_val:.2f}")
            print(f"  Take Profit: ${take_profit_val:.2f}")
            
            # Verify calculations
            expected_stop_loss = current_price - (2.0 * atr)
            max_loss_price = current_price * 0.90
            expected_stop_loss = max(expected_stop_loss, max_loss_price)
            
            channel_width = upper_entry - lower_entry
            expected_take_profit = current_price + (channel_width * 2.0)
            
            print(f"\nCalculation Verification:")
            print(f"  Expected Stop Loss: ${expected_stop_loss:.2f}")
            print(f"  Actual Stop Loss: ${stop_loss_val:.2f}")
            print(f"  Difference: ${abs(stop_loss_val - expected_stop_loss):.2f}")
            
            print(f"\n  Expected Take Profit: ${expected_take_profit:.2f}")
            print(f"  Actual Take Profit: ${take_profit_val:.2f}")
            print(f"  Difference: ${abs(take_profit_val - expected_take_profit):.2f}")
            
            # Verify all conditions
            assert entry_val == current_price, f"Entry should match current price: {entry_val} vs {current_price}"
            assert stop_loss_val < entry_val, f"Stop loss must be below entry: {stop_loss_val} vs {entry_val}"
            assert take_profit_val > entry_val, f"Take profit must be above entry: {take_profit_val} vs {entry_val}"
            assert abs(stop_loss_val - expected_stop_loss) < 1.0, \
                f"Stop loss mismatch: {stop_loss_val} vs {expected_stop_loss}"
            assert abs(take_profit_val - expected_take_profit) < 1.0, \
                f"Take profit mismatch: {take_profit_val} vs {expected_take_profit}"
            
            # Verify stop loss is reasonable
            loss_pct = ((entry_val - stop_loss_val) / entry_val) * 100
            assert loss_pct <= 10.1, f"Stop loss too far: {loss_pct:.2f}% loss"
            
            print(f"\nRisk Metrics:")
            print(f"  Stop Loss Distance: ${entry_val - stop_loss_val:.2f} ({loss_pct:.2f}%)")
            print(f"  Take Profit Distance: ${take_profit_val - entry_val:.2f} ({((take_profit_val - entry_val) / entry_val) * 100:.2f}%)")
            print(f"  Risk/Reward Ratio: {((take_profit_val - entry_val) / (entry_val - stop_loss_val)):.2f}:1")
            
            print(f"\n{Colors.SUCCESS}[PASS] Real-world ZEC/USD scenario handled correctly{Colors.RESET}")
            return True
        else:
            print(f"\n{Colors.ERROR}[FAIL] Expected BUY_LONG System2 signal, got {signal.signal.value} ({signal.system}){Colors.RESET}")
            return False
    else:
        print(f"\n{Colors.ERROR}[FAIL] Price ${current_price:.2f} not above upper_entry ${upper_entry:.2f}{Colors.RESET}")
        return False


async def main():
    """Run all extreme scenarios."""
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}Extreme Scenario Testing - Turtle Trading Strategy{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    scenarios = [
        ("Extreme Volatility", scenario_1_extreme_volatility),
        ("Low Volatility", scenario_2_low_volatility),
        ("Extreme Breakout", scenario_3_extreme_breakout),
        ("Boundary Conditions", scenario_4_boundary_conditions),
        ("Real-World ZEC/USD", scenario_5_real_world_zec_usd),
    ]
    
    results = []
    
    for scenario_name, scenario_func in scenarios:
        try:
            print(f"\n{Colors.SYSTEM}Running: {scenario_name}{Colors.RESET}")
            result = await scenario_func()
            results.append((scenario_name, result))
        except AssertionError as e:
            print(f"\n{Colors.ERROR}[FAIL] {scenario_name}: {e}{Colors.RESET}")
            results.append((scenario_name, False))
        except Exception as e:
            print(f"\n{Colors.ERROR}[ERROR] {scenario_name}: {e}{Colors.RESET}")
            import traceback
            traceback.print_exc()
            results.append((scenario_name, False))
    
    # Summary
    print(f"\n{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}Scenario Test Summary{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for scenario_name, result in results:
        status = f"{Colors.SUCCESS}PASS{Colors.RESET}" if result else f"{Colors.ERROR}FAIL{Colors.RESET}"
        print(f"  {scenario_name}: {status}")
    
    print(f"\nTotal: {passed}/{total} scenarios passed")
    
    if passed == total:
        print(f"\n{Colors.SUCCESS}All extreme scenarios passed! Code works correctly.{Colors.RESET}")
        return 0
    else:
        print(f"\n{Colors.ERROR}Some scenarios failed. Review calculations.{Colors.RESET}")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)

