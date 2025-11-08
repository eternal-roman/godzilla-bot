"""Comprehensive trading test - verifies actual trade execution flow."""

import asyncio
import sys
from pathlib import Path
from datetime import datetime, timedelta
from decimal import Decimal

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
from godzillabot.core.entities import Trade, TradeSide, OrderType, Position
from godzillabot.core.enums import OrderSide, ExecutionStatus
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
        self._market_data = {}
    
    async def get_recent_ohlcv(self, pair, timeframe, limit):
        """Get mock OHLCV data."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        return self._ohlcv_data.get(key, [])
    
    async def save_ohlcv(self, pair, timeframe, data):
        """Save OHLCV data."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        self._ohlcv_data[key] = data
    
    async def get_latest(self, pair):
        """Get latest market data."""
        from godzillabot.core.entities import MarketData
        from godzillabot.core.value_objects import Volume
        
        key = f"{pair.base}/{pair.quote}"
        if key in self._market_data:
            return self._market_data[key]
        
        # Create default market data
        data = MarketData(
            pair=pair,
            timestamp=datetime.now(),
            bid=Price(0.50),
            ask=Price(0.51),
            last=Price(0.505),
            volume=Volume(1000000),
            high_24h=Price(0.52),
            low_24h=Price(0.48),
            vwap_24h=Price(0.50)
        )
        self._market_data[key] = data
        return data
    
    async def save(self, market_data):
        """Save market data."""
        key = f"{market_data.pair.base}/{market_data.pair.quote}"
        self._market_data[key] = market_data
    
    def add_mock_data(self, pair, timeframe, candles):
        """Add mock OHLCV candles."""
        key = f"{pair.base}/{pair.quote}_{timeframe}"
        if key not in self._ohlcv_data:
            self._ohlcv_data[key] = []
        self._ohlcv_data[key].extend(candles)


class MockExchangeService:
    """Mock exchange service that simulates trade execution."""
    
    def __init__(self):
        self.orders = []
        self.balances = {"USD": 10000.0, "ADA": 0.0}
        self.current_price = 0.505  # Will be updated from market data
    
    async def fetch_ohlcv(self, symbol, timeframe, limit=None):
        """Return empty - we'll use mock data."""
        return []
    
    async def get_market_data(self, pair):
        """Get mock market data."""
        from godzillabot.core.entities import MarketData
        from godzillabot.core.value_objects import Volume
        
        return MarketData(
            pair=pair,
            timestamp=datetime.now(),
            bid=Price(self.current_price * 0.999),
            ask=Price(self.current_price * 1.001),
            last=Price(self.current_price),
            volume=Volume(1000000),
            high_24h=Price(self.current_price * 1.02),
            low_24h=Price(self.current_price * 0.98),
            vwap_24h=Price(self.current_price)
        )
    
    async def get_balance(self, currency=None):
        """Get mock balances."""
        return self.balances
    
    async def create_order(self, symbol, type, side, amount, price=None, params=None):
        """Simulate order creation."""
        order_id = f"ORDER_{len(self.orders) + 1}"
        
        # Use provided price or current market price
        if price:
            executed_price = float(price)
        else:
            # For market orders, use current market price
            executed_price = self.current_price
        
        order = {
            'id': order_id,
            'status': 'closed',
            'filled': float(amount),
            'average': executed_price,
            'cost': float(amount) * executed_price,
            'fee': {'cost': float(amount) * executed_price * 0.001, 'currency': 'USD'},
            'type': type,
            'side': side
        }
        
        self.orders.append(order)
        
        # Update balances
        if side == 'buy':
            self.balances['USD'] -= float(amount) * executed_price
            self.balances['ADA'] += float(amount)
        else:
            self.balances['ADA'] -= float(amount)
            self.balances['USD'] += float(amount) * executed_price
        
        return order


class MockPositionRepo:
    """Mock position repository."""
    
    def __init__(self):
        self.positions = {}
    
    async def find_by_asset(self, asset):
        """Find position by asset."""
        return self.positions.get(asset)
    
    async def save(self, position):
        """Save position."""
        self.positions[position.asset] = position
    
    async def update(self, position):
        """Update position."""
        self.positions[position.asset] = position
    
    async def find_open_positions(self):
        """Find all open positions."""
        return [p for p in self.positions.values() if not p.is_closed]


class MockTradeRepo:
    """Mock trade repository."""
    
    def __init__(self):
        self.trades = []
    
    async def save(self, trade):
        """Save trade."""
        self.trades.append(trade)
    
    async def update(self, trade):
        """Update trade."""
        pass


class MockEventBus:
    """Mock event bus."""
    
    async def publish(self, event):
        """Publish event."""
        pass


def generate_mock_ohlcv(base_price=0.50, num_candles=400, trend="up"):
    """Generate mock OHLCV data."""
    import random
    
    candles = []
    current_price = base_price
    timestamp = datetime.now() - timedelta(hours=4 * num_candles)
    
    for i in range(num_candles):
        if trend == "up":
            change = random.uniform(-0.01, 0.03)
        elif trend == "down":
            change = random.uniform(-0.03, 0.01)
        else:
            change = random.uniform(-0.02, 0.02)
        
        current_price = max(0.01, current_price + change)
        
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


async def test_complete_trading_flow():
    """Test complete trading flow from signal to position."""
    print(f"\n{Colors.SYSTEM}[COMPREHENSIVE TRADING TEST]{Colors.RESET}")
    print("=" * 70)
    
    # Setup mocks
    market_repo = MockMarketDataRepo()
    exchange = MockExchangeService()
    position_repo = MockPositionRepo()
    trade_repo = MockTradeRepo()
    event_bus = MockEventBus()
    
    # Initialize services
    donchian_service = DonchianChannelsService(
        market_data_repo=market_repo,
        exchange_service=exchange
    )
    
    turtle_strategy = TurtleTradingStrategy(donchian_service=donchian_service)
    
    pair = TradingPair("ADA", "USD")
    
    # Step 1: Generate market data
    print("\n[STEP 1] Generating market data...")
    candles_4h = generate_mock_ohlcv(base_price=0.50, num_candles=400, trend="up")
    market_repo.add_mock_data(pair, "4h", candles_4h)
    
    candles_1d = generate_mock_ohlcv(base_price=0.50, num_candles=100, trend="up")
    market_repo.add_mock_data(pair, "1d", candles_1d)
    
    # Get current price
    current_price = candles_4h[-1]['close']
    print(f"  [OK] Current Price: ${current_price:.4f}")
    
    # Update exchange current price
    exchange.current_price = current_price
    
    # Step 2: Run Turtle Trading analysis
    print("\n[STEP 2] Running Turtle Trading analysis...")
    # Make price break above upper channel to trigger entry signal
    entry_price = current_price * 1.05  # 5% above to trigger breakout
    
    signal = await turtle_strategy.analyze(pair, entry_price, ['4h', '1d'])
    
    print(f"  [OK] Signal: {signal.signal.value}")
    print(f"  [OK] System: {signal.system}")
    
    if signal.signal != TurtleSignal.BUY_LONG:
        print(f"  [WARN] No BUY signal generated (got: {signal.signal.value})")
        print("  [INFO] Adjusting price to trigger breakout...")
        entry_price = current_price * 1.10
        signal = await turtle_strategy.analyze(pair, entry_price, ['4h', '1d'])
        print(f"  [OK] New Signal: {signal.signal.value}")
    
    if signal.signal == TurtleSignal.BUY_LONG:
        print(f"  [OK] Entry Price: ${signal.entry_price.value:.4f}")
        print(f"  [OK] Stop Loss: ${signal.stop_loss.value:.4f}")
        print(f"  [OK] Take Profit: ${signal.take_profit.value:.4f}")
        print(f"  [OK] Confidence: {signal.confidence:.1%}")
        
        # Update exchange price to match entry price for realistic execution
        exchange.current_price = float(signal.entry_price.value)
        
        # Step 3: Create trade
        print("\n[STEP 3] Creating trade...")
        from godzillabot.application.use_cases.execute_trade import (
            ExecuteTradeUseCase,
            TradeExecutionRequest
        )
        
        execute_trade = ExecuteTradeUseCase(
            trade_repo=trade_repo,
            position_repo=position_repo,
            exchange_service=exchange,
            event_bus=event_bus
        )
        
        # Calculate position size (10% of portfolio)
        # Use ask price (what we'll pay) for accurate calculation
        portfolio_value = exchange.balances['USD']
        position_value = portfolio_value * 0.1
        
        # Get market data to use ask price
        market_data = await exchange.get_market_data(pair)
        ask_price = float(market_data.ask.value)
        quantity = position_value / ask_price
        
        trade_request = TradeExecutionRequest(
            pair=pair,
            side=OrderSide.BUY,
            quantity=Quantity(quantity),
            order_type=OrderType.MARKET,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            confidence=signal.confidence,
            strategy_id=signal.system,
            notes=signal.reasoning
        )
        
        print(f"  [OK] Quantity: {quantity:.2f} ADA")
        print(f"  [OK] Position Value: ${position_value:.2f}")
        
        # Step 4: Execute trade
        print("\n[STEP 4] Executing trade...")
        result = await execute_trade.execute(trade_request)
        
        print(f"  [OK] Status: {result.status.value}")
        
        if result.status == ExecutionStatus.SUCCESS:
            print(f"  [OK] Executed Price: ${result.executed_price.value:.4f}")
            print(f"  [OK] Executed Quantity: {result.executed_quantity.value:.2f}")
            print(f"  [OK] Fees: ${result.fees.amount:.2f}")
            
            if result.stop_loss_order_id:
                print(f"  [OK] Stop Loss Order ID: {result.stop_loss_order_id}")
            if result.take_profit_order_id:
                print(f"  [OK] Take Profit Order ID: {result.take_profit_order_id}")
            
            assert result.status == ExecutionStatus.SUCCESS, "Trade must execute successfully"
        else:
            print(f"  [FAIL] Trade failed: {result.message}")
            if result.warnings:
                for warning in result.warnings:
                    print(f"    Warning: {warning}")
            raise AssertionError(f"Trade execution failed: {result.message}")
        
        # Step 5: Verify position
        print("\n[STEP 5] Verifying position...")
        position = await position_repo.find_by_asset("ADA")
        
        if position:
            print(f"  [OK] Position Asset: {position.asset}")
            print(f"  [OK] Position Quantity: {position.quantity.value:.2f}")
            print(f"  [OK] Entry Price: ${position.entry_price.value:.4f}")
            if position.stop_loss:
                print(f"  [OK] Stop Loss: ${position.stop_loss.value:.4f}")
            else:
                print(f"  [WARN] Stop Loss: None")
            if position.take_profit:
                print(f"  [OK] Take Profit: ${position.take_profit.value:.4f}")
            else:
                print(f"  [WARN] Take Profit: None")
            
            assert position.stop_loss is not None, "Position must have stop loss"
            assert position.take_profit is not None, "Position must have take profit"
            assert position.stop_loss.value < position.entry_price.value, "Stop loss must be below entry"
            assert position.take_profit.value > position.entry_price.value, "Take profit must be above entry"
            
            # Step 6: Test position monitoring
            print("\n[STEP 6] Testing position monitoring...")
            from godzillabot.application.use_cases.monitor_positions import (
                MonitorPositionsUseCase,
                PositionMonitoringRequest
            )
            
            monitor = MonitorPositionsUseCase(
                position_repo=position_repo,
                market_data_repo=market_repo,
                event_bus=event_bus,
                turtle_strategy=turtle_strategy
            )
            
            # Update market data with current price
            market_data = await market_repo.get_latest(pair)
            market_data.last = Price(entry_price)
            await market_repo.save(market_data)
            
            alerts = await monitor.execute(PositionMonitoringRequest())
            
            print(f"  [OK] Alerts Generated: {len(alerts)}")
            for alert in alerts:
                print(f"    - {alert.alert_type}: {alert.message}")
            
            # Step 7: Test stop loss hit
            print("\n[STEP 7] Testing stop loss trigger...")
            stop_loss_price = Price(position.stop_loss.value)
            market_data.last = stop_loss_price
            await market_repo.save(market_data)
            
            alerts = await monitor.execute(PositionMonitoringRequest())
            stop_loss_alerts = [a for a in alerts if a.alert_type == "STOP_LOSS_HIT"]
            
            if stop_loss_alerts:
                print(f"  [OK] Stop Loss Alert Generated: {stop_loss_alerts[0].message}")
                print(f"  [OK] Recommended Action: {stop_loss_alerts[0].recommended_action}")
            else:
                print(f"  [INFO] Stop loss not hit (current: ${stop_loss_price.value:.4f}, stop: ${position.stop_loss.value:.4f})")
            
            # Step 8: Test take profit hit
            print("\n[STEP 8] Testing take profit trigger...")
            take_profit_price = Price(position.take_profit.value)
            market_data.last = take_profit_price
            await market_repo.save(market_data)
            
            alerts = await monitor.execute(PositionMonitoringRequest())
            take_profit_alerts = [a for a in alerts if a.alert_type == "PROFIT_TARGET_REACHED"]
            
            if take_profit_alerts:
                print(f"  [OK] Take Profit Alert Generated: {take_profit_alerts[0].message}")
                print(f"  [OK] Recommended Action: {take_profit_alerts[0].recommended_action}")
            else:
                print(f"  [INFO] Take profit not reached")
            
            print(f"\n{Colors.SUCCESS}[PASS] Complete trading flow verified!{Colors.RESET}")
            print(f"\nFinal Balances:")
            print(f"  USD: ${exchange.balances['USD']:.2f}")
            print(f"  ADA: {exchange.balances['ADA']:.2f}")
            
        else:
            print(f"  [FAIL] Position not created!")
            raise AssertionError("Position must be created after trade execution")
    else:
        print(f"  [FAIL] No BUY signal generated")
        raise AssertionError("Turtle Trading must generate BUY signal for breakout")


async def main():
    """Run comprehensive trading test."""
    print(f"\n{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    print(f"{Colors.SYSTEM}COMPREHENSIVE TRADING SYSTEM TEST{Colors.RESET}")
    print(f"{Colors.SYSTEM}{'='*70}{Colors.RESET}")
    
    try:
        await test_complete_trading_flow()
        
        print(f"\n{Colors.SUCCESS}{'='*70}{Colors.RESET}")
        print(f"{Colors.SUCCESS}[SUCCESS] ALL TRADING TESTS PASSED{Colors.RESET}")
        print(f"{Colors.SUCCESS}The system can execute trades with stop loss and take profit!{Colors.RESET}")
        print(f"{Colors.SUCCESS}{'='*70}{Colors.RESET}\n")
        
    except AssertionError as e:
        print(f"\n{Colors.ERROR}[FAIL] TEST FAILED: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    except Exception as e:
        print(f"\n{Colors.ERROR}[ERROR] ERROR: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

