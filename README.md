# 🦖 GodzillaBot - Next Generation Crypto Trading Bot

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Type Checked: mypy](https://img.shields.io/badge/type%20checked-mypy-blue)](http://mypy-lang.org/)
[![Test Coverage](https://img.shields.io/badge/coverage-90%25+-green.svg)]()

GodzillaBot is a complete architectural redesign of the crypto trading bot, featuring a clean domain-driven design, event-driven architecture, and comprehensive test coverage.

## 🏗️ Architecture

GodzillaBot follows Domain-Driven Design (DDD) principles with a hexagonal architecture:

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                              Console Interface                               │
│                         Clean, Minimal, Symmetrical                          │
└──────────────────────────────────────────────────────────────────────────────┘
                                   │
┌──────────────────────────────────────────────────────────────────────────────┐
│                             Event Bus (AsyncIO)                              │
│                       Pub/Sub Pattern for Decoupling                         │
└──────────────────────────────────────────────────────────────────────────────┘
                                   │
┌───────────────────────────┬───────────────────────────┬───────────────────────────┐
│        Core Domain        │      Application Layer    │       Infrastructure      │
├───────────────────────────┼───────────────────────────┼───────────────────────────┤
│ • Entities                │ • Use Cases               │ • Exchange Adapters       │
│ • Value Objects           │ • Commands / Queries      │ • DonchianChannelsService │
│ • Domain Events           │ • Event Handlers          │ • TurtleTradingStrategy   │
│ • Aggregates              │ • Orchestrators           │ • Database Repositories   │
│ • Repositories            │ • Decision Engine         │ • Logging Services        │
│                           │                           │ • Configuration Loader    │
└───────────────────────────┴───────────────────────────┴───────────────────────────┘
```

### Turtle Trading Strategy

GodzillaBot uses the proven Turtle Trading Strategy with Donchian Channels:

```
┌─────────────────────────────────────────────────────────────────┐
│              Turtle Trading Strategy                             │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  • Donchian Channels (20-day and 55-day periods)               │
│  • System 1: Short-term breakout (20-period entry, 10-period exit)│
│  • System 2: Long-term breakout (55-period entry, 20-period exit)│
│  • Rule-based entry/exit signals                                │
│  • Automatic stop-loss and take-profit placement                │
│  • Position monitoring with exit signal detection               │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

## ✨ Key Features

### Core Architecture
- **Clean Architecture**: Separation of concerns with clear boundaries
- **Event-Driven**: Loose coupling through event-based communication
- **Test-Driven**: >90% test coverage with TDD approach
- **Type Safe**: Full type hints with mypy validation
- **Modular**: Easy to extend and maintain

### Trading Strategy
- **Turtle Trading**: Proven trend-following strategy using Donchian Channels
- **Rule-Based Decisions**: Consistent, systematic trading signals
- **Multi-Timeframe Analysis**: 4-hour and daily timeframes for signal confirmation
- **Automatic Risk Management**: Stop-loss and take-profit levels calculated from strategy rules
- **Position Monitoring**: Continuous monitoring for exit signals and risk triggers

### Trading Features
- **Multi-mode Trading**: Live, dry run, and backtest modes
- **Cost Basis Tracking**: FIFO accounting with fee-inclusive calculations
- **Real-time Monitoring**: Comprehensive performance metrics
- **Risk Management**: Adaptive thresholds based on market volatility
- **Performance**: Optimized for low-latency trading (<100ms decision latency)

## 🚀 Quick Start

### Prerequisites

- Python 3.11 or higher
- TA-Lib library
- Kraken API account
- TA-Lib library for technical analysis

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd GodzillaBot

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install -r requirements-dev.txt

# Install pre-commit hooks
pre-commit install
```

### Installing TA-Lib

```bash
# On Ubuntu/Debian
sudo apt-get install ta-lib

# On macOS
brew install ta-lib

# On Windows
# Download ta-lib from http://ta-lib.org/hdr_dw.html
# Extract and follow installation instructions
```

### Configuration

Create a `.env` file in the project root:

```env
# Exchange Configuration
KRAKEN_API_KEY=your_kraken_api_key
KRAKEN_SECRET_KEY=your_kraken_secret_key

# Trading Configuration
# Using rule-based Turtle Trading Strategy - no AI API keys needed

# Application Settings
LOG_LEVEL=INFO
TRADING_MODE=dry_run
```

Create a `config.json` file:

```json
{
  "trading": {
    "pairs": ["ADA/USD"],
    "intervals": ["4h", "1d"],
    "mode": "dry_run",
    "confidence_threshold": 0.7,
    "min_trade_size_usd": 10,
    "max_trade_size_usd": 10000,
    "query_interval": 3600,
    "data_fetch_interval": 3600
  },
  "risk": {
    "max_position_size": 0.1,
    "stop_loss_percentage": 0.02,
    "take_profit_percentage": 0.05,
    "max_daily_loss": 0.1
  },
  "exchange": {
    "name": "kraken",
    "rate_limit_per_minute": 60,
    "timeout": 30
  },
}
```

### Running the Bot

```bash
# Run the console application
python main.py

# Run with specific config
python main.py --config config.json

# Run in different modes
python main.py --mode backtest
python main.py --mode dry_run
python main.py --mode live

# Run with increased verbosity
python main.py --log-level DEBUG
```

### Trading Modes

1. **Dry Run Mode** (Default)
   - Uses real market data from Kraken
   - Uses Turtle Trading Strategy for trading decisions
   - Simulates trades without executing real orders
   - Perfect for testing and validation

2. **Backtest Mode**
   - Uses historical OHLCV data
   - Simulates Turtle Trading signals on past data
   - Tests strategy performance over historical periods
   - Generates performance reports

3. **Live Mode**
   - Real money trading on Kraken
   - Requires valid Kraken API keys
   - Executes actual trades
   - **Use with extreme caution - start with small amounts**

## 🧪 Testing

### Running Tests

```bash
# Run all tests
pytest

# Run unit tests only
pytest tests/unit

# Run with coverage
pytest --cov=godzillabot --cov-report=html

# Run specific test categories
pytest -m "not integration"  # Skip integration tests
pytest -m performance        # Run performance tests only
```

### Test Categories

- **Unit Tests**: Fast, isolated tests for individual components
- **Integration Tests**: Test component interactions and external services
- **End-to-End Tests**: Full system tests with real scenarios
- **Performance Tests**: Benchmark and latency tests
- **Security Tests**: Security validation and penetration tests

## 📁 Project Structure

```
GodzillaBot/
├── godzillabot/               # Main package
│   ├── core/                  # Domain Layer
│   │   ├── entities.py         # Core business entities
│   │   ├── value_objects.py   # Immutable value objects
│   │   ├── events.py          # Domain events
│   │   ├── repositories.py    # Repository interfaces
│   │   ├── enums.py           # Centralized enums
│   │   └── services/          # Domain services
│   ├── application/           # Application Layer
│   │   ├── commands/          # Command handlers
│   │   ├── queries/           # Query handlers
│   │   ├── use_cases/         # Business use cases
│   │   ├── orchestration/     # Process orchestrators
│   │   ├── services/          # Application services
│   │   │   └── turtle_trading_strategy.py  # Turtle Trading Strategy
│   ├── infrastructure/        # Infrastructure Layer
│   │   ├── exchanges/         # Exchange adapters
│   │   ├── analysis/         # Technical analysis
│   │   │   └── donchian_service.py    # Donchian Channels calculation
│   │   ├── persistence/      # Data persistence
│   │   ├── messaging/        # Event bus implementation
│   │   └── logging/          # Logging infrastructure
│   ├── presentation/         # Presentation Layer
│   │   └── console/          # Console interface
│   └── shared/               # Shared Kernel
│       ├── config.py         # Configuration management
│       ├── constants.py      # Application constants
│       ├── container.py      # Dependency injection
│       └── trading_constants.py # Trading configuration
├── tests/                    # Test Suite
│   ├── unit/                 # Unit tests
│   ├── integration/          # Integration tests
│   └── e2e/                  # End-to-end tests
├── scripts/                  # Migration scripts
├── data/                     # Database files
├── main.py                   # Entry point
├── config.json              # Configuration
├── requirements.txt          # Dependencies
└── README.md                # This file
```

## 🔧 Development

### Code Style

The project uses:
- **Black** for code formatting
- **Ruff** for linting
- **mypy** for type checking
- **pre-commit** hooks for quality assurance

### Contributing

1. Create a feature branch
2. Write tests first (TDD)
3. Implement the feature
4. Ensure all tests pass
5. Submit a pull request

### Building the Application

```bash
# Development build
python main.py

# Production build
python -m build
pip install dist/godzillabot-2.0.0-py3-none-any.whl
```

## 📊 Console Interface

GodzillaBot features a clean, minimal console interface with professional formatting:

### Portfolio Display

```
CURRENT PORTFOLIO:
PORTFOLIO VALUE: $32,600.58 ($6,364.18 cash)

HOLDINGS BREAKDOWN:
• ADA.F: 15639.071936 ($14244.1606 USD @ $0.9108)
  └─ Cost Basis: $0.9265 | Total Invested: $14490.04
  └─ Current Value: $14244.16 | P&L: -1.7% ($-245.88) ⚠️ BELOW COST BASIS
• BTC.F: 0.102062 ($11992.2441 USD @ $117499.1000)
  └─ Cost Basis: $117702.3064 | Total Invested: $12012.98
  └─ Current Value: $11992.24 | P&L: -0.2% ($-20.74) ⚠️ BELOW COST BASIS

UNREALIZED P&L: $-266.62 ⚠️ AT LOSS
```

### Color Coding

- **System Messages**: Purple `[System]`
- **Success/Profit**: Green `[Success]`
- **Errors/Losses**: Red `[Error]`
- **Warnings**: Yellow `[Warning]`
- **Info**: Blue `[Info]`
- **Cleanup**: Light Blue `[Cleanup]`

### Interactive Commands

```bash
> help                    # Show available commands
> portfolio               # Display current portfolio
> status                  # Show system status
> market                  # Display market data
> trades                  # Show recent trades
> buy BTC/USD 0.1         # Place buy order
> sell ADA/USD 1000       # Place sell order
> exit                    # Exit application
```

## 📊 Performance

### Benchmarks

- Event processing: >10,000 events/second
- Decision latency: <100ms average
- Market data processing: <50ms
- Trade execution: <1s end-to-end

### Resource Usage

- Memory: <1GB steady state
- CPU: <50% average on 4-core system
- Disk I/O: <100 ops/second
- Network: <1MB/s average

## 🔒 Security

- API keys stored in environment variables
- All sensitive data encrypted at rest
- Comprehensive input validation
- Rate limiting on all external calls
- Audit logging for all trading operations

## 📊 Technical Analysis (Supporting Indicators)

While Turtle Trading Strategy is the primary decision maker, GodzillaBot also calculates supporting technical indicators:

### Implementation

GodzillaBot uses **TA-Lib** for all technical indicators, calculated from 200 candles of historical OHLCV data.

**Calculated Indicators**:
- RSI (14-period)
- MACD (12, 26, 9)
- Bollinger Bands (20, 2σ)
- ADX, Stochastic, ATR, OBV, MFI
- VWAP (volume-weighted)
- Volatility (standard deviation of returns)

**Mode Consistency**: Live trading, paper trading, and backtesting all use identical calculations.

**Fallback**: When < 30 candles available, uses current snapshot with `_snapshot_mode: True` flag.

### Trading Thresholds

Adaptive thresholds adjust to market volatility:

| Volatility | Asset Type | Moderate Signal | Strong Signal | Stop Loss |
|-----------|-----------|----------------|--------------|-----------|
| < 1.5% | BTC-like | ±0.8% | ±1.5% | 1.0x ATR |
| 1.5-3% | ETH-like | ±1.2% | ±2.0% | 1.2x ATR |
| 3-6% | Altcoins | ±1.8% | ±3.0% | 1.5x ATR |
| > 6% | High volatility | ±2.5% | ±4.5% | 2.0x ATR |

**RSI Thresholds**: 80/20 for crypto swing trading (vs traditional 70/30)

**Confidence Scoring**:
- Base: 30%
- VWAP deviation: +30%
- RSI alignment: +25%
- Volume confirmation: +10%
- Volatility adjustment: ±10%

### Code Examples

```python
# RSI
rsi = talib.RSI(close, timeperiod=14)

# MACD
macd, signal, hist = talib.MACD(close, 12, 26, 9)

# VWAP
typical_price = (high + low + close) / 3
vwap = (typical_price * volume).cumsum() / volume.cumsum()

# Volatility
returns = np.diff(close) / close[:-1]
volatility = np.std(returns)
```

## 📊 Trading Pairs & Asset Handling

### Supported Trading Pairs

GodzillaBot only processes assets that are explicitly configured in the `trading.pairs` configuration. This ensures:

- **Market Data Availability**: Only pairs with reliable market data are processed
- **Exchange Compatibility**: Only pairs supported by your exchange are included
- **Performance**: Avoids unnecessary API calls for unsupported assets

### Configuration Example

```json
{
  "trading": {
    "pairs": ["BTC/USD", "ADA/USD", "ADA/BTC"],
    "_comment_pairs": "Only assets in these trading pairs will be processed for virtual positions and market data"
  }
}
```

### Asset Processing Behavior

- **Supported Assets**: Assets in configured trading pairs are processed normally
- **Unsupported Assets**: Assets not in trading pairs are:
  - Logged as informational messages
  - Skipped for virtual position creation
  - Excluded from market data fetching
  - Still tracked in exchange balances for reference

## 📈 Monitoring

The bot includes comprehensive monitoring:
- Real-time position tracking
- Trade execution logging
- Structured logging with correlation IDs
- Error tracking and alerting
- Cost basis tracking with FIFO accounting
- Turtle Trading signal monitoring

## 🆘 Troubleshooting

### Common Issues

1. **TA-Lib Installation**
   ```bash
   # On Ubuntu/Debian
   sudo apt-get install ta-lib
   
   # On macOS
   brew install ta-lib
   ```

2. **Import Errors**
   ```bash
   # Ensure you're in the virtual environment
   which python  # Should show venv path
   ```

3. **API Connection Issues**
   - Check API keys in .env file
   - Verify network connectivity
   - Check rate limits

4. **Database Issues**
   ```bash
   # Reset database
   python scripts/purge_and_reload_database.py
   ```

### Debug Mode

```bash
# Enable debug logging
python main.py --log-level DEBUG

# Enable verbose console output
python main.py -vv

# Save debug output to file
python main.py -vv 2>&1 | tee debug.log
```

## 🚀 Migration from Legacy Systems

### Migration Scripts

1. **Complete Migration**: `python scripts/migrate_all.py`
2. **Database Only**: `python scripts/migrate_database.py`
3. **Configuration Only**: `python scripts/migrate_config.py`

### Migration Features

- Automatic backups before migration
- Validation of migrated data
- Comprehensive migration reports
- Step-by-step guidance

## 📝 License

This project is licensed under the MIT License - see the LICENSE file for details.

## ⚠️ Disclaimer

**IMPORTANT**: Cryptocurrency trading involves substantial risk of loss and is not suitable for all investors. This bot is provided as-is without any guarantees. Always test thoroughly with small amounts before using in production.

## 🙏 Acknowledgments

- Built on the foundation of the original crypto trading bot
- Inspired by clean architecture principles
- Thanks to the DDD and event-driven architecture communities