# GodzillaBot Testing Strategy

## Table of Contents

1. [Testing Philosophy](#testing-philosophy)
2. [Test Categories](#test-categories)
3. [Test-Driven Development Process](#test-driven-development-process)
4. [Unit Testing Strategy](#unit-testing-strategy)
5. [Integration Testing Strategy](#integration-testing-strategy)
6. [End-to-End Testing Strategy](#end-to-end-testing-strategy)
7. [Performance Testing](#performance-testing)
8. [Security Testing](#security-testing)
9. [Test Infrastructure](#test-infrastructure)
10. [Continuous Testing](#continuous-testing)

## Testing Philosophy

### Core Principles

1. **Test First**: Write tests before implementation
2. **Fast Feedback**: Tests should run quickly
3. **Isolation**: Tests should not depend on each other
4. **Clarity**: Tests document expected behavior
5. **Reliability**: No flaky tests allowed
6. **Coverage**: Aim for >90% code coverage

### Testing Pyramid

```
         ┌─────────────────┐
         │   E2E Tests     │ 5%
         │  (5-10 tests)   │
         ├─────────────────┤
         │   Integration   │ 20%
         │  (50-100 tests) │
         ├─────────────────┤
         │      Unit       │ 75%
         │ (500+ tests)    │
         └─────────────────┘
```

## Test Categories

### 1. Unit Tests
- Test individual functions and classes
- Mock all dependencies
- Should run in milliseconds
- Focus on business logic

### 2. Integration Tests
- Test component interactions
- Use real implementations where possible
- Test external service integrations
- Database operations

### 3. End-to-End Tests
- Test complete user scenarios
- Simulate real trading conditions
- Performance validation
- Full system validation

### 4. Property-Based Tests
- Test invariants with random data
- Find edge cases automatically
- Validate mathematical properties
- Stress test algorithms

## Test-Driven Development Process

### The TDD Cycle

```
┌─────────────┐
│   Red       │ Write failing test
└─────┬───────┘
      │
      ▼
┌─────────────┐
│   Green     │ Make test pass with minimal code
└─────┬───────┘
      │
      ▼
┌─────────────┐
│   Refactor  │ Improve code while keeping tests green
└─────┬───────┘
      │
      └────────────┐
                   │
                   ▼
              [Repeat]
```

### TDD Workflow Example

#### Step 1: Write Failing Test
```python
# tests/unit/core/test_trade.py
import pytest
from godzillabot.core.entities import Trade
from godzillabot.core.value_objects import Price, Quantity, TradingPair

class TestTrade:
    def test_trade_creation(self):
        # Given
        pair = TradingPair("BTC", "USD")
        quantity = Quantity(0.1)
        price = Price(50000.0)
        
        # When
        trade = Trade.create_market_buy(pair, quantity, price)
        
        # Then
        assert trade.pair == pair
        assert trade.quantity == quantity
        assert trade.side == TradeSide.BUY
        assert trade.status == TradeStatus.PENDING
```

#### Step 2: Implement Minimal Code
```python
# godzillabot/core/entities/trade.py
from dataclasses import dataclass
from typing import List
from ..value_objects import Price, Quantity, TradingPair
from ..events import DomainEvent, TradeCreatedEvent

@dataclass
class Trade:
    id: TradeId
    pair: TradingPair
    side: TradeSide
    quantity: Quantity
    price: Price
    status: TradeStatus
    
    @classmethod
    def create_market_buy(cls, pair: TradingPair, quantity: Quantity, price: Price) -> 'Trade':
        trade_id = TradeId.generate()
        return cls(
            id=trade_id,
            pair=pair,
            side=TradeSide.BUY,
            quantity=quantity,
            price=price,
            status=TradeStatus.PENDING
        )
```

#### Step 3: Add More Tests
```python
def test_trade_execution_success(self):
    # Given
    trade = Trade.create_market_buy(
        TradingPair("BTC", "USD"),
        Quantity(0.1),
        Price(50000.0)
    )
    
    # When
    events = trade.execute(Price(49950.0))
    
    # Then
    assert trade.status == TradeStatus.EXECUTED
    assert len(events) == 1
    assert isinstance(events[0], TradeExecutedEvent)
    assert events[0].executed_price == Price(49950.0)

def test_cannot_execute_cancelled_trade(self):
    # Given
    trade = Trade.create_market_buy(...)
    trade.cancel("User requested")
    
    # When/Then
    with pytest.raises(InvalidTradeStateError):
        trade.execute(Price(50000.0))
```

## Unit Testing Strategy

### Domain Layer Tests

#### Entity Tests
```python
# tests/unit/core/entities/test_portfolio.py
class TestPortfolio:
    def test_add_position_updates_total_value(self):
        # Given
        portfolio = Portfolio()
        position = Position(
            asset="BTC",
            quantity=Quantity(0.5),
            cost_basis=Price(45000.0)
        )
        
        # When
        events = portfolio.add_position(position)
        
        # Then
        assert portfolio.total_positions == 1
        assert position in portfolio.positions
        assert len(events) == 1
        assert isinstance(events[0], PositionAddedEvent)
    
    def test_calculate_total_value(self):
        # Given
        portfolio = Portfolio([
            Position("BTC", Quantity(0.5), Price(45000.0)),
            Position("ADA", Quantity(1000), Price(1.2))
        ])
        market_prices = {
            "BTC": Price(50000.0),
            "ADA": Price(1.5)
        }
        
        # When
        total_value = portfolio.calculate_value(market_prices)
        
        # Then
        assert total_value == Money(26500.0, "USD")  # (0.5 * 50000) + (1000 * 1.5)
    
    def test_risk_limit_validation(self):
        # Given
        portfolio = Portfolio()
        risk_config = RiskConfig(max_position_size=0.3)
        
        # When
        violations = portfolio.check_risk_limits(risk_config)
        
        # Then
        assert len(violations) == 0
```

#### Value Object Tests
```python
# tests/unit/core/value_objects/test_price.py
class TestPrice:
    def test_price_creation_validation(self):
        with pytest.raises(ValueError):
            Price(-100)  # Negative price
    
    def test_price_arithmetic(self):
        price1 = Price(100.0)
        price2 = Price(50.0)
        
        assert price1 + price2 == Price(150.0)
        assert price1 - price2 == Price(50.0)
        assert price1 * 2 == Price(200.0)
    
    def test_price_comparison(self):
        assert Price(100.0) > Price(50.0)
        assert Price(50.0) < Price(100.0)
        assert Price(100.0) == Price(100.0)
```

### Application Layer Tests

#### Use Case Tests
```python
# tests/unit/application/use_cases/test_execute_trade.py
class TestExecuteTradeUseCase:
    @pytest.fixture
    def use_case(self):
        exchange_port = Mock(ExchangePort)
        trade_repo = Mock(TradeRepository)
        event_bus = Mock(EventBus)
        
        return ExecuteTradeUseCase(exchange_port, trade_repo, event_bus)
    
    async def test_successful_trade_execution(self, use_case):
        # Given
        trade_request = TradeRequest(
            pair="BTC/USD",
            side="BUY",
            quantity=0.1,
            order_type="MARKET"
        )
        
        use_case._exchange_port.place_order.return_value = OrderResult(
            order_id="12345",
            status="FILLED",
            executed_price=49950.0
        )
        
        # When
        result = await use_case.execute(trade_request)
        
        # Then
        assert result.success is True
        assert result.order_id == "12345"
        use_case._trade_repo.save.assert_called_once()
        use_case._event_bus.publish.assert_called()
```

#### Command Handler Tests
```python
# tests/unit/application/commands/test_place_trade_command.py
class TestPlaceTradeCommandHandler:
    async def test_command_validation(self):
        # Given
        handler = PlaceTradeCommandHandler(...)
        invalid_command = PlaceTradeCommand(
            pair="INVALID",
            quantity=-1  # Invalid quantity
        )
        
        # When/Then
        with pytest.raises(ValidationError):
            await handler.handle(invalid_command)
```

### Infrastructure Layer Tests

#### Adapter Tests
```python
# tests/unit/infrastructure/adapters/test_kraken_adapter.py
class TestKrakenAdapter:
    @pytest.fixture
    def adapter(self):
        client = Mock(KrakenClient)
        mapper = KrakenMapper()
        return KrakenAdapter(client, mapper)
    
    async def test_get_market_data_mapping(self, adapter):
        # Given
        adapter._client.get_ticker.return_value = {
            'a': ['52000.00', '1', '1.000'],  # ask
            'b': ['51999.00', '1', '1.000'],  # bid
            'c': ['52000.00', '0.10000000'],   # last trade
            'v': ['1000.00', '5000.00'],       # volume
            'p': ['51000.00', '51500.00'],     # VWAP
            'h': ['53000.00', '53000.00'],     # high
            'l': ['50000.00', '50000.00']      # low
        }
        
        # When
        market_data = await adapter.get_market_data("BTC/USD")
        
        # Then
        assert market_data.ask == Price(52000.0)
        assert market_data.bid == Price(51999.0)
        assert market_data.last == Price(52000.0)
        assert isinstance(market_data, MarketData)
```

## Integration Testing Strategy

### Database Integration Tests
```python
# tests/integration/test_sqlite_repository.py
class TestSQLiteTradeRepository:
    @pytest.fixture
    async def repository(self, tmp_path):
        db_path = tmp_path / "test.db"
        repo = SQLiteTradeRepository(db_path)
        await repo.initialize()
        yield repo
        await repo.close()
    
    async def test_save_and_retrieve_trade(self, repository):
        # Given
        trade = Trade.create_market_buy(
            TradingPair("BTC", "USD"),
            Quantity(0.1),
            Price(50000.0)
        )
        
        # When
        await repository.save(trade)
        retrieved = await repository.get(trade.id)
        
        # Then
        assert retrieved == trade
        assert retrieved.id == trade.id
        assert retrieved.quantity == trade.quantity
    
    async def test_find_by_status(self, repository):
        # Given
        pending_trade = Trade.create_market_buy(...)
        executed_trade = Trade.create_market_buy(...)
        executed_trade.execute(Price(50000.0))
        
        await repository.save(pending_trade)
        await repository.save(executed_trade)
        
        # When
        pending_trades = await repository.find_by_status(TradeStatus.PENDING)
        
        # Then
        assert len(pending_trades) == 1
        assert pending_trades[0].id == pending_trade.id
```

### External Service Integration Tests
```python
# tests/integration/test_kraken_integration.py
@pytest.mark.integration
class TestKrakenIntegration:
    @pytest.fixture
    async def kraken_service(self):
        # Use test API keys
        api_key = os.getenv("KRAKEN_TEST_API_KEY")
        secret = os.getenv("KRAKEN_TEST_SECRET")
        
        if not api_key or not secret:
            pytest.skip("Kraken test credentials not available")
        
        service = KrakenService(api_key, secret, testnet=True)
        yield service
        await service.close()
    
    async def test_fetch_real_market_data(self, kraken_service):
        # When
        ticker = await kraken_service.get_ticker("BTC/USD")
        
        # Then
        assert ticker['ask'] > 0
        assert ticker['bid'] > 0
        assert ticker['ask'] > ticker['bid']  # Spread validation
```

## End-to-End Testing Strategy

### Trading Scenario Tests
```python
# tests/e2e/test_trading_scenarios.py
@pytest.mark.e2e
class TestTradingScenarios:
    async def test_complete_trading_cycle(self, godzillabot):
        # Given
        bot = godzillabot
        await bot.start()
        
        # When - Run one complete trading cycle
        cycle_result = await bot.run_trading_cycle()
        
        # Then
        assert cycle_result.status == "completed"
        assert cycle_result.market_data_fetched is True
        assert cycle_result.analysis_completed is True
        assert cycle_result.decisions_made >= 0
        
    async def test_stop_loss_trigger(self, godzillabot):
        # Given
        bot = godzillabot
        await bot.start()
        
        # Create a position
        await bot.execute_trade(
            TradeRequest("BTC/USD", "BUY", 0.1, "MARKET")
        )
        
        # Simulate price drop
        await bot._test_inject_price_update("BTC/USD", Price(45000.0))  # -10%
        
        # When
        await bot.monitor_positions()
        
        # Then
        trades = await bot.get_recent_trades()
        assert any(t.side == "SELL" and t.reason == "stop_loss" for t in trades)
```

### Console Interface Tests
```python
# tests/e2e/test_console_interface.py
@pytest.mark.e2e
class TestConsoleInterface:
    async def test_portfolio_display_format(self, console_app, capsys):
        # Given
        app = console_app
        test_portfolio = Portfolio([
            Position("BTC", Quantity(0.5), Price(45000.0)),
            Position("ADA", Quantity(1000), Price(1.2))
        ])
        
        # When
        await app.display_portfolio(test_portfolio)
        
        # Then
        captured = capsys.readouterr()
        assert "CURRENT PORTFOLIO:" in captured.out
        assert "PORTFOLIO VALUE:" in captured.out
        assert "HOLDINGS BREAKDOWN:" in captured.out
        assert "BTC:" in captured.out
        assert "ADA:" in captured.out
```

## Performance Testing

### Load Testing
```python
# tests/performance/test_load.py
@pytest.mark.performance
class TestLoadPerformance:
    async def test_event_bus_throughput(self):
        # Given
        event_bus = AsyncEventBus()
        events_processed = 0
        
        async def handler(event):
            nonlocal events_processed
            events_processed += 1
        
        event_bus.subscribe(TestEvent, handler)
        
        # When - Publish 10,000 events
        start_time = time.time()
        for i in range(10000):
            await event_bus.publish(TestEvent(i))
        
        # Wait for processing
        await asyncio.sleep(1)
        
        # Then
        elapsed = time.time() - start_time
        throughput = events_processed / elapsed
        
        assert throughput > 1000  # Should process >1000 events/second
        assert events_processed == 10000
```

### Latency Testing
```python
# tests/performance/test_latency.py
@pytest.mark.performance
class TestLatencyPerformance:
    async def test_trading_decision_latency(self):
        # Given
        decision_engine = DecisionEngine(...)
        market_data = create_test_market_data()
        
        # When
        latencies = []
        for _ in range(100):
            start = time.perf_counter()
            await decision_engine.make_decision(market_data)
            latencies.append(time.perf_counter() - start)
        
        # Then
        avg_latency = sum(latencies) / len(latencies)
        p99_latency = sorted(latencies)[99]
        
        assert avg_latency < 0.1  # 100ms average
        assert p99_latency < 0.2  # 200ms p99
```

## Security Testing

### API Key Security
```python
# tests/security/test_api_security.py
class TestAPISecurity:
    def test_api_keys_not_logged(self, caplog):
        # Given
        logger = SecureLogger()
        api_key = "sk_test_abcd1234"
        
        # When
        logger.info(f"Connecting with API key: {api_key}")
        
        # Then
        assert api_key not in caplog.text
        assert "***" in caplog.text
    
    def test_sanitize_error_messages(self):
        # Given
        error = APIError("Invalid API key: sk_live_xyz789")
        sanitizer = ErrorSanitizer()
        
        # When
        sanitized = sanitizer.sanitize(str(error))
        
        # Then
        assert "sk_live_xyz789" not in sanitized
        assert "***" in sanitized
```

### Input Validation
```python
# tests/security/test_input_validation.py
class TestInputValidation:
    @pytest.mark.parametrize("malicious_input", [
        "'; DROP TABLE trades; --",
        "<script>alert('xss')</script>",
        "../../../etc/passwd",
        "BTC/USD\x00MALICIOUS"
    ])
    def test_sql_injection_prevention(self, malicious_input):
        # Given
        repo = TradeRepository()
        
        # When/Then
        with pytest.raises(ValidationError):
            repo.find_by_pair(malicious_input)
```

## Test Infrastructure

### Fixtures
```python
# tests/conftest.py
import pytest
import asyncio
from godzillabot import GodzillaBot

@pytest.fixture
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()

@pytest.fixture
async def test_bot():
    """Create a test instance of GodzillaBot."""
    config = TestConfig()
    bot = GodzillaBot(config)
    await bot.initialize()
    yield bot
    await bot.shutdown()

@pytest.fixture
def mock_exchange():
    """Create a mock exchange for testing."""
    exchange = Mock(ExchangePort)
    exchange.get_balance.return_value = {
        "USD": Money(10000.0, "USD"),
        "BTC": Quantity(0.5),
        "ADA": Quantity(1000.0)
    }
    return exchange

@pytest.fixture
def test_market_data():
    """Create test market data."""
    return MarketData(
        pair="BTC/USD",
        bid=Price(49900.0),
        ask=Price(50100.0),
        last=Price(50000.0),
        volume=Quantity(1000.0),
        timestamp=datetime.now()
    )
```

### Test Utilities
```python
# tests/utils/builders.py
class TradeBuilder:
    """Builder pattern for creating test trades."""
    
    def __init__(self):
        self._pair = TradingPair("BTC", "USD")
        self._side = TradeSide.BUY
        self._quantity = Quantity(0.1)
        self._price = Price(50000.0)
    
    def with_pair(self, pair: TradingPair) -> 'TradeBuilder':
        self._pair = pair
        return self
    
    def with_quantity(self, quantity: float) -> 'TradeBuilder':
        self._quantity = Quantity(quantity)
        return self
    
    def as_sell(self) -> 'TradeBuilder':
        self._side = TradeSide.SELL
        return self
    
    def build(self) -> Trade:
        return Trade.create(
            pair=self._pair,
            side=self._side,
            quantity=self._quantity,
            price=self._price
        )

# Usage
trade = TradeBuilder().with_quantity(0.5).as_sell().build()
```

### Test Data Factories
```python
# tests/factories.py
import factory
from factory import Factory, Faker, SubFactory

class PriceFactory(Factory):
    class Meta:
        model = Price
    
    value = Faker('pyfloat', positive=True, min_value=0.01, max_value=100000)

class TradingPairFactory(Factory):
    class Meta:
        model = TradingPair
    
    base = Faker('random_element', elements=['BTC', 'ETH', 'ADA'])
    quote = 'USD'

class TradeFactory(Factory):
    class Meta:
        model = Trade
    
    id = Faker('uuid4')
    pair = SubFactory(TradingPairFactory)
    side = Faker('random_element', elements=[TradeSide.BUY, TradeSide.SELL])
    quantity = Faker('pyfloat', positive=True, min_value=0.001, max_value=10)
    price = SubFactory(PriceFactory)
    status = TradeStatus.PENDING
```

## Continuous Testing

### Pre-commit Hooks
```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: unit-tests
        name: Unit Tests
        entry: pytest tests/unit -x --tb=short
        language: system
        pass_filenames: false
        always_run: true
      
      - id: type-check
        name: Type Check
        entry: mypy godzillabot
        language: system
        pass_filenames: false
      
      - id: lint
        name: Lint
        entry: ruff check godzillabot
        language: system
        types: [python]
```

### CI/CD Pipeline
```yaml
# .github/workflows/test.yml
name: Test Suite

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    
    steps:
      - uses: actions/checkout@v3
      
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install -r requirements-dev.txt
      
      - name: Run unit tests
        run: pytest tests/unit --cov=godzillabot --cov-report=xml
      
      - name: Run integration tests
        run: pytest tests/integration -m "not e2e"
      
      - name: Upload coverage
        uses: codecov/codecov-action@v3
      
      - name: Run security tests
        run: pytest tests/security
      
      - name: Performance tests
        run: pytest tests/performance -m performance
```

### Test Monitoring
```python
# tests/monitoring/test_health.py
class TestHealthReporter:
    def __init__(self):
        self._results = []
    
    def add_result(self, test_name: str, duration: float, passed: bool):
        self._results.append({
            'test': test_name,
            'duration': duration,
            'passed': passed,
            'timestamp': datetime.now()
        })
    
    def generate_report(self) -> Dict[str, Any]:
        total = len(self._results)
        passed = sum(1 for r in self._results if r['passed'])
        avg_duration = sum(r['duration'] for r in self._results) / total
        
        return {
            'total_tests': total,
            'passed': passed,
            'failed': total - passed,
            'pass_rate': passed / total * 100,
            'avg_duration': avg_duration,
            'slowest_tests': sorted(
                self._results, 
                key=lambda x: x['duration'], 
                reverse=True
            )[:10]
        }
```

## Conclusion

This comprehensive testing strategy ensures:

1. **Quality**: Bugs caught early through TDD
2. **Confidence**: High test coverage gives deployment confidence
3. **Documentation**: Tests serve as living documentation
4. **Performance**: Performance regressions caught early
5. **Security**: Security issues identified before production
6. **Maintainability**: Easy to refactor with safety net

Key metrics to track:
- Code coverage: >90%
- Test execution time: <5 minutes for unit tests
- Test reliability: 0% flaky tests
- Performance benchmarks: Meet all latency requirements