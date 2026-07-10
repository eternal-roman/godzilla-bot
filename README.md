# GodzillaBot v0.5.0 - AI-Enhanced Cryptocurrency Trading Bot

Algorithmic cryptocurrency trading bot on **Kraken** with **xAI Grok** AI signal generation, multi-strategy regime routing, and 10-gate risk management.

**Repository:** [eternal-roman/godzilla-bot](https://github.com/eternal-roman/godzilla-bot)  
**Package name:** `godzilla-bot` (CLI entry point: `godzillabot`)

## Quick Start

```bash
# 0. Clone (kebab-case repo name)
git clone https://github.com/eternal-roman/godzilla-bot.git
cd godzilla-bot

# 1. Install dependencies
pip install -r requirements.txt
# or: pip install -e ".[dev]"

# 2. Set environment variables in .env
KRAKEN_API_KEY=your_key
KRAKEN_SECRET_KEY=your_secret
XAI_API_KEY=your_xai_key

# 3a. Web dashboard (recommended)
python main.py --dashboard --dry-run --port 8080
# Or double-click: start_all.bat

# 3b. Headless console mode
python main.py --dry-run
```

## How It Works

```
Fetch Market Data --> Technical Analysis --> Regime Detection --> Strategy Routing --> Risk Gate --> Execute
                                                                      |
                                                          AI Signal (Grok) for trend-following
                                                          Hard rules for grid/MR/cash preservation
```

1. **Market Data**: Fetches real-time prices and OHLCV candlesticks from Kraken via CCXT, with WebSocket v2 for live ticker and L2 order book
2. **Technical Analysis**: Computes RSI, MACD, ATR, Bollinger Bands, EMA (9/21/55), Donchian Channels (20, 55), OBV, and trend strength from price data. Multi-timeframe aggregation (1h + 4h)
3. **Regime Detection & Strategy Routing**: Market regime (uptrend/ranging/downtrend) deterministically routes to strategy — trend following, grid trading, mean reversion, or cash preservation
4. **AI Signal Generation**: For trend-following entries, xAI Grok evaluates indicators + portfolio context via multi-agent debate (Bull/Bear/Sentiment analysts + Risk Reviewer). Returns structured BUY/SELL/HOLD with confidence, reasoning, and targets. Fallback: safe HOLD on AI failure
5. **Risk Management**: Discretionary BUYs and **grid deployments** pass through shared pre-trade gates (session, daily loss, max positions / invested capital, cash reserve, drawdown, R:R, fees, win-rate/session scaling). Mean reversion can skip AI after HOLD when `mean_reversion_exclusive` is true (default).
6. **Execution**: Places limit orders (maker fee) with market fallback on timeout. Records trades, updates positions, tracks P&L with FIFO cost basis

## Architecture

```
core/                          # Domain layer
  entities.py                  # Trade, Position, MarketData
  value_objects.py             # Price, Quantity, Money, TradingPair
  enums.py                     # OrderSide, TradeSide, TradeStatus, etc.

services/                      # Business logic
  ai_decision_engine.py        # xAI Grok integration (single-agent + multi-agent debate)
  technical_analysis.py        # RSI, MACD, ATR, Bollinger, EMA, Donchian, OBV
  risk_manager.py              # ATR position sizing, 10 risk gates, daily limits
  portfolio_tracker.py         # FIFO cost basis, P&L calculation
  fee_calculator.py            # Kraken 12-tier fee structure (accurate, no inflation)
  market_data_service.py       # REST + WebSocket hybrid price fetching
  websocket_feed.py            # Kraken WebSocket v2 (real-time ticker + order book)
  position_monitor.py          # SL/TP checks, trailing stops, circuit breaker
  trade_journal.py             # AI decision recording + performance learning
  sentiment_service.py         # Fear & Greed Index (contrarian signals)
  backtester.py                # Walk-forward optimization, performance metrics
  pair_scanner.py              # Dynamic USD pair discovery + ranking
  strategy_engine.py           # Market regime detection, strategy routing
  grid_strategy.py             # Adaptive grid trading for ranging markets
  mean_reversion_strategy.py   # Oversold bounce scalping (RSI + Bollinger)
  parameter_store.py           # Centralized trading parameters with DB persistence
  learning_agents.py           # Parameter tuning agents (indicator, strategy, regime, risk)
  trade_risk_pipeline.py       # Shared risk assessment for live and backtest

exchange/                      # External integrations
  kraken_adapter.py            # CCXT-based Kraken API with nonce management

persistence/                   # Data storage
  database.py                  # SQLite with WAL mode, auto-reconnect
  repositories.py              # Trade, Position, MarketData repos

bot/                           # Orchestration
  orchestrator.py              # Dual-speed trading loop (analysis + monitoring)

ui/                            # Headless console mode
  console_app.py               # App initialization, banner, shutdown

dashboard/                     # Web dashboard backend
  app.py                       # FastAPI app factory, lifespan-managed engine
  event_bus.py                 # EventBus + StateStore for real-time updates
  ws_manager.py                # WebSocket connection manager (broadcast)
  log_handler.py               # Bridges Python logging to dashboard
  schemas.py                   # Pydantic response models
  routers/                     # Multiple REST routers under /api (portfolio, trades, journal, learning, emergency-stop, etc.)

frontend/                      # Web dashboard frontend (React + TypeScript + Vite)
  src/components/              # Dashboard, Positions, Journal, Backtest, Config, Logs pages
  src/store/                   # Zustand state management
  src/hooks/                   # WebSocket + API hooks

config.py                      # Settings from config.json + env vars
constants.py                   # Colors, display constants
logging_setup.py               # Logging configuration

main.py                          # Entry point (--dry-run, --live, --backtest, --optimize)
config.json                      # All configuration in one place
```

## Configuration

All settings in `config.json`:

```json
{
  "trading": {
    "mode": "dry_run",                  // "dry_run" or "live"
    "pairs": ["BTC/USD", "ETH/USD", "ADA/USD", "SOL/USD"],
    "excluded_pairs": [],
    "intervals": ["1h", "4h"],
    "confidence_threshold": 0.65,       // minimum AI confidence to act
    "cycle_interval": 900,              // seconds between trading cycles
    "position_check_interval": 60,
    "min_trade_size_usd": 10,
    "max_trade_size_usd": 5000,
    "scanner_enabled": true,
    "scanner_top_n": 5,
    "db_path": "data/godzillabot.db"
  },
  "exchange": {
    "name": "kraken",
    "rate_limit_per_minute": 20,
    "timeout": 30,
    "retry_attempts": 3,
    "retry_delay": 1
  },
  "risk": {
    "max_position_pct": 0.10,           // max 10% per position
    "max_daily_loss_pct": 0.05,         // 5% daily loss limit
    "max_open_positions": 5,
    "stop_loss_atr_multiplier": 2.0,
    "trailing_stop_enabled": true,
    "trailing_stop_atr_multiplier": 1.5,
    "emergency_drawdown_pct": 0.10      // 10% circuit breaker
  },
  "ai": {
    "enabled": true,
    "provider": "xai",
    "model": "grok-4-1-fast-reasoning",
    "temperature": 0.2
  },
  "reconciliation": {
    "enabled": true,
    "auto_repair": false
  },
  "backtest": {
    "slippage_pct": 0.0,
    "half_spread_pct": 0.0
  },
  "logging": {
    "level": "INFO",
    "file_enabled": true,
    "console_enabled": true,
    "log_file": "logs/godzillabot.log"
  }
}
```

Optional `trading` keys (see `config.py` for defaults): `max_market_slippage_pct`, `max_emergency_slippage_pct`, `mean_reversion_exclusive`, `grid_min_confidence`, `grid_fee_edge_multiplier`, `admin_bind` (e.g. `127.0.0.1:9099` for headless halt server).

## Trading Modes

| Mode | Command | Behavior |
|------|---------|----------|
| Dashboard (dry run) | `python main.py --dashboard --dry-run` | Web UI + simulated execution |
| Dashboard (live) | `python main.py --dashboard --live` | Web UI + real Kraken orders |
| Headless dry run | `python main.py --dry-run` | Console only, no orders |
| Headless live | `python main.py --live` | Console only, real orders |
| Backtest | `python main.py --backtest --pair BTC/USD` | Historical simulation |
| Walk-forward | `python main.py --backtest --optimize` | Parameter optimization |

**Windows shutdown:** Use Ctrl+Break (Ctrl+C is reserved for copy/paste).

## Fee Structure

Uses Kraken's actual 12-tier fee schedule with NO artificial inflation ([source](https://www.kraken.com/features/fee-schedule), verified 2026-04-06):

| 30-day Volume | Maker | Taker | Round-trip |
|--------------|-------|-------|------------|
| $0 - $10K | 0.25% | 0.40% | 0.65% |
| $10K - $50K | 0.20% | 0.35% | 0.55% |
| $50K - $100K | 0.14% | 0.24% | 0.38% |
| $100K - $250K | 0.12% | 0.22% | 0.34% |
| $250K - $500K | 0.10% | 0.20% | 0.30% |
| $500K - $1M | 0.08% | 0.18% | 0.26% |
| $1M - $2.5M | 0.06% | 0.16% | 0.22% |
| $2.5M - $5M | 0.04% | 0.14% | 0.18% |
| $5M - $10M | 0.02% | 0.12% | 0.14% |
| $10M - $100M | 0.00% | 0.10% | 0.10% |
| $100M - $500M | 0.00% | 0.08% | 0.08% |
| $500M+ | 0.00% | 0.05% | 0.05% |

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

Test coverage (257 tests):
- **test_core.py**: Value objects, entities, domain invariants
- **test_services.py**: Fee calculator, technical analysis, risk manager (10 gates), strategies, regime detection
- **test_integration.py**: Database, portfolio tracking, FIFO cost basis, trade journal formulas, position monitor SL/TP
- **test_kraken_adapter.py**: Nonce monotonicity, asset mapping, base64 padding
- **test_pair_scanner.py**: Scoring formula, pair discovery filters
- **test_parameter_store.py**: ParameterStore CRUD, rollback, audit history
- **test_session_context.py**: FOREX session awareness, volatility bias
- **test_sentiment.py**: Fear & Greed classification boundaries, API fallback
- **test_websocket.py**: Order book updates, bid/ask imbalance, spread, depth truncation
- **test_gate9_session_scaling.py**: Session-based position size scaling multipliers
- **test_backtester_friction.py**: Slippage/spread friction, equity curve consistency
- **test_trade_risk_pipeline.py**: Backtest/live risk gate parity
- **test_admin_server.py**: Admin bind address parsing

## Requirements

- Python >= 3.11
- Kraken API key with trading permissions
- xAI API key for Grok access
- Dependencies: ccxt, numpy, aiosqlite, openai, python-dotenv, python-kraken-sdk, fastapi, uvicorn
- Frontend: Node.js 18+ (for building the React dashboard)

## Troubleshooting

**"Missing KRAKEN_API_KEY"**: Ensure `.env` file exists with `KRAKEN_API_KEY` and `KRAKEN_SECRET_KEY`.

**"AI key not set"**: Set `XAI_API_KEY` in `.env`. Bot will run in HOLD-only mode without it.

**"Invalid nonce"**: Kraken nonce conflicts are auto-retried (up to 3 attempts with backoff). Uses nanosecond precision. If persistent: generate a new API key in Kraken Settings > API.

**"Cost Basis: UNKNOWN"**: Exchange holds assets without trade history in the database (e.g., transferred in). Record a manual transfer trade (see below) to establish cost basis.

**Windows encoding errors**: The bot auto-configures UTF-8 on Windows. Avoid unicode emoji in console output.

## Recording incoming transfers (cost basis)

When you **transfer funds into this Kraken account** from another (e.g. Gemini), record one cost-basis lot so FIFO and P&L stay correct.

**Rule:** One transfer = one row in `trades`. Run the recording **once** per transfer (if the row already exists, skip insert).

**Cost basis vs value (do not reverse):**

- **Cost basis** = USD **per unit** (e.g. USD per BTC). This is the `price` and `executed_price` in the row.
- **Quantity** = amount of asset transferred (e.g. 0.01013 BTC).
- **Value** (total) = **cost basis × quantity** (e.g. 78,172.56 × 0.01013 = 791.89 USD). Stored only implicitly; FIFO uses `price × quantity` per row.

**Table:** `trades` (same as Kraken-executed trades).

**Conventions (must match `TradeRepository` and portfolio FIFO):**

| Field | Value |
|-------|--------|
| `id` | `transfer-{ASSET}-{YYYYMMDD-HHMMSS}` (e.g. `transfer-BTC-20260212-232319`). Unique; used to avoid duplicate inserts. |
| `pair_base` | Asset symbol **uppercase** (e.g. `BTC`, `ADA`) — matches `TradingPair` and config. |
| `pair_quote` | `USD` |
| `side` | `BUY` |
| `order_type` | `MARKET` |
| `quantity` | Amount of asset transferred (REAL), e.g. 0.01013 BTC. |
| `price` | **Cost basis per unit** in USD (REAL), e.g. 78172.56 USD per BTC. Not total value. |
| `status` | `EXECUTED` |
| `created_at`, `executed_at` | Transfer timestamp in **ISO 8601** (e.g. `2026-02-12T23:23:19`). Naive datetime; use same for both. |
| `executed_price` | Same as cost basis per unit (REAL). Total value = price × quantity. |
| `stop_loss`, `take_profit`, `cancel_reason` | NULL |

**Steps for an agent:**

1. Resolve asset, **quantity** (amount transferred), **cost basis** (USD per unit), and transfer timestamp. If only total value is given: `cost_basis_per_unit = total_value_usd / quantity`.
2. **Do not** set price = total value; set `price` = cost basis per unit. Value = cost basis × quantity.
3. Build `trade_id = f"transfer-{asset.upper()}-{ts.strftime('%Y%m%d-%H%M%S')}"` from transfer datetime.
4. **Check:** `SELECT id FROM trades WHERE id = ?` with `trade_id`. If a row exists, do **not** insert; exit.
5. **Insert:** One `INSERT INTO trades (...)` with the values above. Use `load_settings()` for `db_path` (e.g. `config.json` → `settings.trading.db_path`).
6. Source (e.g. "Gemini") is not stored in DB; document externally if needed.

**Confirmation:** After insert, run `SELECT * FROM trades WHERE id = 'transfer-{ASSET}-{suffix}';` and verify: `quantity` = amount transferred, `price` = `executed_price` = cost basis per unit, and value = price × quantity.

## Known Limitations

**AI Role**: Strategy selection (regime routing) is fully deterministic. AI (xAI Grok) generates signals for trend-following entries only (~30% of decisions). The system prompt is static — "learning" injects past performance into context but does not adapt AI behavior or trading parameters.

**Stop-Losses**: SL/TP are application-level (position monitor polls every 10-60s (adaptive) and submits market exits). No exchange-side stop orders are placed. In fast-moving markets, execution price can gap through the intended SL level.

**Exchange Reconciliation**: Trade history sync on startup fills FIFO cost basis. Optional `reconciliation.enabled` runs a balance vs open-position check and logs CRITICAL on large mismatches; it does not auto-close exchange positions.

**Backtest vs Live**: The backtester does not call xAI/Grok. When you run `main.py --backtest`, trend and mean-reversion entries are also evaluated with the same `RiskManager.assess_trade` path as live (via `services/trade_risk_pipeline.py`). Optional friction: `backtest.slippage_pct` and `backtest.half_spread_pct` in `config.json`. Grid simulation remains a simplified model. WebSocket latency, partial fills, and live order-book behavior are not replicated.

**Dashboard**: No mobile-responsive CSS. Config page is a raw JSON textarea (values are validated and clamped server-side with warnings shown to the user).

**Single Exchange**: Designed for Kraken only. No cross-exchange arbitrage or price comparison.

## Security

- API keys loaded from `.env` (never committed to git)
- `.env` is in `.gitignore`
- Database stored locally in `data/godzillabot.db`
- No external data sharing beyond Kraken API and xAI API
- Emergency stop (kill switch) via dashboard button and `POST /api/emergency-stop`
- Optional headless halt: set `GODZILLABOT_ADMIN_TOKEN` in `.env`, set `trading.admin_bind` (e.g. `127.0.0.1:9099`), then `POST /halt` with header `X-Admin-Token: <token>`
- Circuit breaker halts trading at 10% portfolio drawdown (requires restart to resume)
- Config changes return clamping warnings when values are adjusted to safe ranges
- See [SECURITY.md](SECURITY.md) for vulnerability reporting policy
