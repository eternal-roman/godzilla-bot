# Building and Running GodzillaBot

## Table of Contents

1. [Development Setup](#development-setup)
2. [Running Tests](#running-tests)
3. [Building the Application](#building-the-application)
4. [Running GodzillaBot](#running-godzillabot)
5. [Configuration](#configuration)
6. [Console Interface](#console-interface)
7. [Monitoring](#monitoring)

## Development Setup

### Prerequisites

- Python 3.11 or higher
- pip package manager
- TA-Lib library (for technical analysis)
- Git

### Setting Up Development Environment

```bash
# Clone the repository
git clone <repository-url>
cd GodzillaBot

# Create virtual environment
python3 -m venv venv

# Activate virtual environment
# On Linux/Mac:
source venv/bin/activate
# On Windows:
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install -r requirements-dev.txt

# Install pre-commit hooks
pre-commit install
```

### Installing TA-Lib

TA-Lib requires system-level installation:

```bash
# On Ubuntu/Debian
sudo apt-get update
sudo apt-get install ta-lib

# On macOS
brew install ta-lib

# On Windows
# Download ta-lib from http://ta-lib.org/hdr_dw.html
# Extract and follow installation instructions
```

## Running Tests

### Test Structure

GodzillaBot follows Test-Driven Development (TDD) with comprehensive test coverage:

```
tests/
├── unit/           # Fast, isolated unit tests
├── integration/    # Component integration tests
├── e2e/           # End-to-end scenario tests
├── performance/   # Performance benchmarks
└── security/      # Security validation tests
```

### Running Different Test Suites

```bash
# Run all tests
pytest

# Run unit tests only
pytest tests/unit

# Run with coverage report
pytest --cov=godzillabot --cov-report=html

# Run specific test file
pytest tests/unit/core/test_entities.py

# Run tests matching pattern
pytest -k "test_trading"

# Run with verbose output
pytest -v

# Run integration tests
pytest tests/integration -m integration

# Run performance tests
pytest tests/performance -m performance
```

### Test Coverage Goals

- Unit Tests: >90% coverage
- Integration Tests: Critical paths covered
- E2E Tests: Main user scenarios
- Overall: >85% total coverage

## Building the Application

### Development Build

For development, you can run directly from source:

```bash
# Ensure virtual environment is activated
source venv/bin/activate

# Run from source
python -m godzillabot
```

### Production Build

For production deployment:

```bash
# Build wheel package
python -m build

# Install built package
pip install dist/godzillabot-2.0.0-py3-none-any.whl
```

### Docker Build (Optional)

```bash
# Build Docker image
docker build -t godzillabot:latest .

# Run Docker container
docker run -it --rm \
  -v $(pwd)/config:/app/config \
  -v $(pwd)/logs:/app/logs \
  godzillabot:latest
```

## Running GodzillaBot

### Basic Usage

```bash
# Run with default configuration
godzillabot

# Run with custom config file
godzillabot --config config/production.json

# Run in specific mode
godzillabot --mode dry_run
godzillabot --mode backtest
godzillabot --mode live

# Run with increased verbosity
godzillabot -v        # INFO level
godzillabot -vv       # DEBUG level
```

### Trading Modes

1. **Dry Run Mode** (Default)
   - Uses real market data
   - Makes real AI decisions
   - Simulates trades without executing
   - Perfect for testing strategies

2. **Backtest Mode**
   - Uses historical data
   - Simulates AI decisions
   - Tests strategy performance
   - Generates performance reports

3. **Live Mode**
   - Real money trading
   - Requires API keys
   - Use with caution
   - Start with small amounts

### Command Line Options

```bash
godzillabot --help

Options:
  --config PATH         Configuration file path
  --mode MODE          Trading mode: dry_run, backtest, live
  --pairs PAIRS        Comma-separated trading pairs
  --log-level LEVEL    Logging level: DEBUG, INFO, WARNING, ERROR
  -v, --verbose        Increase verbosity
  --no-console         Disable console interface
  --version           Show version and exit
```

## Configuration

### Configuration File

Create a `config.json` file:

```json
{
  "trading": {
    "pairs": ["BTC/USD", "ETH/USD", "ADA/USD"],
    "intervals": ["1h", "4h", "1d"],
    "mode": "dry_run",
    "confidence_threshold": 0.75,
    "min_trade_size_usd": 50,
    "max_trade_size_usd": 5000
  },
  "risk": {
    "max_position_size": 0.1,
    "stop_loss_percentage": 0.02,
    "take_profit_percentage": 0.05,
    "max_daily_loss": 0.1,
    "portfolio_allocation": {
      "BTC": 0.4,
      "ETH": 0.3,
      "ADA": 0.2,
      "CASH": 0.1
    }
  },
  "exchange": {
    "name": "kraken",
    "rate_limit_per_minute": 60,
    "timeout": 30
  },
  "ai": {
    "provider": "xai",
    "model": "grok-4-0709",
    "temperature": 0.0,
    "max_tokens": 8192
  }
}
```

### Environment Variables

Create a `.env` file for sensitive data:

```bash
# Exchange API Keys
KRAKEN_API_KEY=your_kraken_api_key
KRAKEN_SECRET_KEY=your_kraken_secret_key

# AI Service
XAI_API_KEY=your_xai_api_key

# Override config values
GODZILLABOT_TRADING_MODE=live
GODZILLABOT_TRADING_CONFIDENCE_THRESHOLD=0.8
GODZILLABOT_RISK_MAX_POSITION_SIZE=0.15
```

### Configuration Priority

1. Command line arguments (highest priority)
2. Environment variables
3. Configuration file
4. Default values (lowest priority)

## Console Interface

GodzillaBot features a clean, minimal console interface:

### Portfolio Display

```
CURRENT PORTFOLIO:
PORTFOLIO VALUE: $32,600.58 ($6,364.18 cash)

HOLDINGS BREAKDOWN:
• BTC: 0.5 ($25,000.00 USD @ $50,000.00)
  └─ Cost Basis: $45,000.00 | Total Invested: $22,500.00
  └─ Current Value: $25,000.00 | P&L: +11.1% ($2,500.00) ✓ PROFITABLE
• ETH: 10.0 ($35,000.00 USD @ $3,500.00)
  └─ Cost Basis: $3,000.00 | Total Invested: $30,000.00
  └─ Current Value: $35,000.00 | P&L: +16.7% ($5,000.00) ✓ PROFITABLE

UNREALIZED P&L: $7,500.00 ✓ IN PROFIT
```

### Market Status

```
MARKET STATUS:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

BTC/USD: $50,000.00 | 24h: +2.3% | Vol: $1.2B
ETH/USD: $3,500.00 | 24h: +3.5% | Vol: $800M
ADA/USD: $0.95 | 24h: -1.2% | Vol: $400M

TECHNICAL INDICATORS:
• RSI: 52.3 (Neutral)
• MACD: Bullish crossover
• ADX: 28.5 (Trending)
```

### Trading Activity

```
RECENT TRADES:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

[12:34:56] BUY 0.1 BTC @ $49,950.00 | Status: FILLED ✓
[12:33:21] SELL 2.0 ETH @ $3,520.00 | Status: FILLED ✓
[12:31:44] BUY 100 ADA @ $0.94 | Status: PENDING ⏳
```

### Color Coding

- **System Messages**: Purple
- **Success/Profit**: Green
- **Errors/Losses**: Red
- **Warnings**: Yellow
- **Info**: Blue
- **Cleanup**: Light Blue

## Monitoring

### Health Checks

GodzillaBot includes comprehensive health monitoring:

```bash
# Check system health
godzillabot health

# Output:
System Health Check:
✓ Exchange Connection: OK (15ms)
✓ AI Service: OK (230ms)
✓ Database: OK (2ms)
✓ Memory Usage: 245MB / 1GB
✓ Event Queue: 12 events (healthy)
```

### Performance Metrics

Monitor key performance indicators:

```bash
# View performance metrics
godzillabot metrics

# Output:
Performance Metrics:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Total Return: +15.3%
Sharpe Ratio: 1.85
Max Drawdown: -8.2%
Win Rate: 68%
Avg Trade Duration: 4.2 hours
```

### Log Files

Logs are stored in the `logs/` directory:

- `godzillabot.log` - Main application log
- `trades.log` - Trade execution log
- `errors.log` - Error log for debugging
- `performance.log` - Performance metrics

### Real-time Monitoring

```bash
# Follow logs in real-time
tail -f logs/godzillabot.log

# Monitor trade execution
tail -f logs/trades.log | grep EXECUTED

# Watch for errors
tail -f logs/errors.log
```

## Troubleshooting

### Common Issues

1. **Import Errors**
   ```bash
   # Ensure virtual environment is activated
   which python  # Should show venv path
   ```

2. **TA-Lib Not Found**
   ```bash
   # Reinstall TA-Lib
   pip uninstall TA-Lib
   pip install --no-cache-dir TA-Lib
   ```

3. **API Connection Failed**
   - Check API keys in .env file
   - Verify network connectivity
   - Check rate limits

4. **Insufficient Permissions**
   ```bash
   # Ensure log directory is writable
   chmod 755 logs/
   ```

### Debug Mode

Run in debug mode for detailed information:

```bash
# Enable debug logging
godzillabot --log-level DEBUG

# Enable verbose console output
godzillabot -vv

# Save debug output to file
godzillabot -vv 2>&1 | tee debug.log
```

## Best Practices

1. **Start Small**: Begin with dry run mode
2. **Monitor Closely**: Watch logs and metrics
3. **Set Limits**: Use conservative risk settings
4. **Regular Backups**: Backup configuration and data
5. **Stay Updated**: Keep dependencies current
6. **Test Changes**: Always test in dry run first

## Next Steps

1. Configure your API keys
2. Set up your trading pairs
3. Run in dry run mode
4. Monitor performance
5. Adjust configuration
6. Consider live trading (with caution)

For more information, see:
- [Architecture Design](ARCHITECTURE_DESIGN.md)
- [Testing Strategy](TESTING_STRATEGY.md)
- [Risk Analysis](RISK_ANALYSIS.md)