# GodzillaBot v0.1.0 - AI-Powered Cryptocurrency Trading Bot

AI-driven cryptocurrency trading bot using **xAI Grok** for intelligent trading decisions on the **Kraken** exchange.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set environment variables in .env
KRAKEN_API_KEY=your_key
KRAKEN_SECRET_KEY=your_secret
XAI_API_KEY=your_xai_key

# 3. Run the bot
python main.py
```

## How It Works

```
Fetch Market Data --> Technical Analysis --> AI Decision (Grok) --> Risk Gate --> Execute
```

1. **Market Data**: Fetches real-time prices and OHLCV candlesticks from Kraken via CCXT
2. **Technical Analysis**: Computes RSI, MACD, ATR, and Donchian Channels from price data
3. **AI Decision Engine**: Feeds indicators + portfolio context to xAI Grok, which returns a structured BUY/SELL/HOLD decision with confidence, reasoning, position size, stop loss, and take profit
4. **Risk Management**: Validates every AI decision through 6 risk gates:
   - Confidence threshold (>= 60%)
   - Daily loss limit (5% of portfolio)
   - Max open positions (5)
   - Cash reserve requirement (20%)
   - Reward/risk ratio (>= 1.5:1)
   - Fee viability check
5. **Execution**: Places market orders on Kraken, records trades, updates positions

## Architecture

```
godzillabot/
  core/                          # Domain layer
    entities.py                  # Trade, Position, MarketData
    value_objects.py             # Price, Quantity, Money, TradingPair
    enums.py                     # OrderSide, TradeSide, TradeStatus, etc.

  services/                      # Business logic
    ai_decision_engine.py        # xAI Grok integration, prompt builder, response parser
    technical_analysis.py        # RSI, MACD, ATR, Donchian (numpy-based, no TA-Lib)
    risk_manager.py              # ATR position sizing, risk gates, daily limits
    portfolio_tracker.py         # FIFO cost basis, P&L calculation
    fee_calculator.py            # Kraken 9-tier fee structure (accurate, no inflation)
    market_data_service.py       # Price fetching, OHLCV caching

  exchange/                      # External integrations
    kraken_adapter.py            # CCXT-based Kraken API with nonce management

  persistence/                   # Data storage
    database.py                  # SQLite with WAL mode, auto-reconnect
    repositories.py              # Trade, Position, MarketData repos

  bot/                           # Orchestration
    orchestrator.py              # Main trading loop (~250 lines)

  ui/                            # Presentation
    console_app.py               # App initialization, banner, shutdown

  config.py                      # Settings from config.json + env vars
  constants.py                   # Colors, display constants
  logging_setup.py               # Logging configuration

main.py                          # Entry point
config.json                      # All configuration in one place
```

## Configuration

All settings in `config.json`:

```json
{
  "trading": {
    "mode": "dry_run",           // "dry_run" or "live"
    "pairs": ["ADA/USD"],        // trading pairs to analyze
    "excluded_pairs": ["BTC/USD"], // pairs to exclude
    "query_interval": 3600,      // seconds between cycles
    "db_path": "data/godzillabot.db"
  },
  "risk": {
    "max_position_size": 0.10,   // max 10% per position
    "max_daily_loss": 0.05,      // 5% daily loss limit
    "max_open_positions": 5,
    "stop_loss_atr_multiplier": 2.0
  },
  "ai": {
    "enabled": true,
    "provider": "xai",
    "model": "grok-4-1-fast-reasoning",
    "temperature": 0.2
  }
}
```

## Trading Modes

| Mode | Behavior |
|------|----------|
| `dry_run` | Real market data, simulated execution (logged but no orders placed) |
| `live` | Real market data, real order execution on Kraken |

## Fee Structure

Uses Kraken's actual 9-tier fee schedule with NO artificial inflation:

| 30-day Volume | Maker | Taker | Round-trip |
|--------------|-------|-------|------------|
| $0 - $50K | 0.16% | 0.26% | 0.52% |
| $50K - $100K | 0.14% | 0.24% | 0.48% |
| $100K - $250K | 0.12% | 0.22% | 0.44% |
| $10M+ | 0.00% | 0.10% | 0.20% |

## Position Sizing

Uses ATR-based volatility-normalized sizing:

```
position_size = risk_budget / (ATR * stop_loss_multiplier)
```

- Risk budget: 2% of portfolio per trade (configurable)
- Higher volatility = smaller positions (risk-adjusted)
- Capped by max position size (10% of portfolio) and available cash

## Testing

```bash
# Run all tests
python -m pytest tests/ -v

# Run specific test file
python -m pytest tests/test_services.py -v
```

Test coverage:
- **test_core.py**: Value objects, entities, domain logic (32 tests)
- **test_services.py**: Fee calculator, technical analysis, risk manager (27 tests)
- **test_integration.py**: Database, portfolio tracking, end-to-end flows (10 tests)

## Requirements

- Python >= 3.11
- Kraken API key with trading permissions
- xAI API key for Grok access
- Dependencies: ccxt, numpy, aiosqlite, openai, python-dotenv

## Troubleshooting

**"Missing KRAKEN_API_KEY"**: Ensure `.env` file exists with `KRAKEN_API_KEY` and `KRAKEN_SECRET_KEY`.

**"AI key not set"**: Set `XAI_API_KEY` in `.env`. Bot will run in HOLD-only mode without it.

**"Nonce error"**: Kraken API nonce conflicts are auto-retried (up to 3 attempts with backoff).

**Windows encoding errors**: The bot auto-configures UTF-8 on Windows. Avoid unicode emoji in console output.

## Security

- API keys loaded from `.env` (never committed to git)
- `.env` is in `.gitignore`
- Database stored locally in `data/godzillabot.db`
- No external data sharing beyond Kraken API and xAI API
