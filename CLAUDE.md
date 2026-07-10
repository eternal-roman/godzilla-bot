# GodzillaBot - Claude Code Instructions

## Project Overview

GodzillaBot v0.5.0 is an AI-enhanced cryptocurrency trading bot on Kraken with xAI Grok signal generation for trend-following, deterministic multi-strategy regime routing, and 10-gate risk management. Python 3.11+, async architecture, DDD layered design. (Ledger kernel standards applied.)

**Repository / packaging:** GitHub repo and local checkout use kebab-case `godzilla-bot` (`https://github.com/eternal-roman/godzilla-bot`). PyPI/distribution name is `godzilla-bot`; CLI entry point remains `godzillabot`. Product titles/branding stay "GodzillaBot".

## Repository Structure

```
core/           -- entities.py, value_objects.py, enums.py (domain layer, immutable VOs)
services/       -- 18 modules: AI, TA, risk, portfolio, fees, strategies, WebSocket, learning, etc.
exchange/       -- kraken_adapter.py (CCXT-based, nonce management)
persistence/    -- database.py (SQLite/WAL), repositories.py (Trade, Position, MarketData)
bot/            -- orchestrator.py (adaptive dual-speed trading loop: 5-30min analysis + 10-60s monitoring)
ui/             -- console_app.py (headless console initialization, banner, shutdown)
dashboard/      -- FastAPI backend: app.py, event_bus.py, ws_manager.py, routers/ (13 REST routers)
frontend/       -- React + TypeScript + Vite SPA (retro terminal theme, 6 pages)
config.py       -- Settings dataclasses loaded from config.json
constants.py    -- ANSI color codes
logging_setup.py
main.py         -- CLI entry point (--dry-run, --live, --backtest, --optimize, --dashboard)
config.json     -- Single source of truth for all settings
start_all.bat   -- One-click production dashboard launch (Windows)
start_dev.bat   -- Development mode with Vite hot-reload (Windows)
```

## Key Technical Decisions

- **DDD architecture**: Core domain (entities, value objects) has no external dependencies
- **CCXT for exchange**: Standard symbols (BTC/USD not XXBTZUSD), handles Kraken quirks
- **Async throughout**: All I/O is async (aiosqlite, aiohttp, ccxt async)
- **Adaptive dual-speed loop**: Fast position monitoring (10-60s) + adaptive trading analysis (5-30min based on volatility)
- **WebSocket + REST**: Kraken WS v2 for real-time data, REST fallback
- **Web dashboard**: FastAPI backend + React SPA, real-time WebSocket updates
- **Headless fallback**: Console mode still works via `--dry-run` / `--live` without dashboard
- **FIFO cost basis**: Sells applied to oldest purchases first; Kraken trade history auto-imported on startup
- **Anti-churn**: Per-pair cooldowns, regime stability filter, scanner caching reduce unnecessary analysis
- **No Unicode emoji**: Console output avoids emoji (Windows charmap issues)

## Build & Run

```bash
# Install
pip install -r requirements.txt

# Web dashboard (recommended)
python main.py --dashboard --dry-run --port 8080
# Or: start_all.bat

# Headless dry run (paper trading, console only)
python main.py --dry-run

# Live trading
python main.py --live

# Backtest
python main.py --backtest --pair BTC/USD --bars 720 --capital 600

# Walk-forward optimization
python main.py --backtest --optimize --pair ETH/USD --bars 2000

# Tests (257 tests)
python -m pytest tests/ -v
```

## Environment Variables (.env)

```
KRAKEN_API_KEY=...
KRAKEN_SECRET_KEY=...
XAI_API_KEY=...
```

## Trading Strategies

- **Trend Following** (AI-driven): Active in uptrend regimes, xAI Grok evaluates indicators + context
- **Grid Trading**: Active in ranging markets, adaptive levels using Donchian + ATR
- **Mean Reversion**: Active in downtrend/ranging, RSI<25 + BB%B<0.1 oversold scalping
- **Cash Preservation**: Active in strong downtrends, no new trades

## Risk Management (10 Gates)

Gate 0: Session-based entry restrictions
Gate 1: AI confidence >= threshold (config: 0.65)
Gate 2: Daily loss limit (5%)
Gate 3: Max open positions (5)
Gate 4: Cash reserve (20%)
Gate 5: Portfolio drawdown circuit breaker (10%)
Gate 6: Reward/risk ratio >= 1.5:1
Gate 7: Fee viability (trade must exceed round-trip fees)
Gate 8: Win-rate adjusted sizing
Gate 9: Session-based position size scaling

## Technical Indicators

RSI (14), MACD, ATR, Bollinger Bands (20, 2σ), EMA stack (9/21/55), Donchian (20, 55), OBV, trend strength.
Multi-timeframe support (e.g., 1h + 4h weighted aggregation).
Both Donchian channels contribute weighted signals to the aggregation.
All indicators (including ATR) return `IndicatorResult(name, value, signal, details)`. Extract the float via `.value`.

## Kraken Exchange Integration

**Reference docs (always verify against these for changes):**
- REST API: https://docs.kraken.com/api/docs/guides/spot-rest-auth
- Rate limits: https://docs.kraken.com/api/docs/guides/spot-rest-ratelimits
- Fee schedule: https://www.kraken.com/features/fee-schedule
- Minimum orders: https://support.kraken.com/hc/en-us/articles/205893708
- WebSocket v2: https://docs.kraken.com/api/docs/websocket-v2/add_order

### Authentication & Nonces
- Nonce: unsigned 64-bit integer, **nanosecond precision** (`time.time() * 1_000_000_000`)
- Each nonce must be strictly greater than the previous one seen by the server for that API key
- Kraken offers a configurable "nonce window" per API key in account settings — increase it if seeing `EAPI:Invalid nonce` errors
- HMAC-SHA512 signature: `SHA256(nonce + POST data)` → prepend URI path → HMAC with base64-decoded secret
- Auto-retry: up to 3 attempts with exponential backoff on nonce errors

### REST Rate Limits (Pro tier)
- **Max counter: 20** | **Decay: 1 per second**
- Most calls: +1 to counter | Ledger/trade history: +2 to counter
- AddOrder/CancelOrder use a separate matching engine limiter
- CCXT `rateLimit: 1500` (1.5s between calls) provides safety margin
- Error codes: `EAPI:Rate limit exceeded`, `EService:Throttled:[timestamp]`

### Fee Schedule (12 tiers, verified 2026-04-06)
| 30-Day Volume | Maker | Taker |
|---|---|---|
| $0+ | 0.25% | 0.40% |
| $10K+ | 0.20% | 0.35% |
| $50K+ | 0.14% | 0.24% |
| $100K+ | 0.12% | 0.22% |
| $250K+ | 0.10% | 0.20% |
| $500K+ | 0.08% | 0.18% |
| $1M+ | 0.06% | 0.16% |
| $2.5M+ | 0.04% | 0.14% |
| $5M+ | 0.02% | 0.12% |
| $10M+ | 0.00% | 0.10% |
| $100M+ | 0.00% | 0.08% |
| $500M+ | 0.00% | 0.05% |

Never inflate fees. See `fee_calculator.py` for implementation.
Fee recording is single-leg: BUY stores entry fee, SELL stores exit fee (not round-trip).
Round-trip at tier 0 (maker entry + taker exit): 0.65%.

### OHLCV Data
- Max per request: **720 candles**
- Pagination via `since` parameter (unix timestamp ms)
- Available timeframes: 1m, 5m, 15m, 30m, 1h, 4h, 1d, 1w
- 1s courtesy sleep between paginated batches

### WebSocket v2 (python-kraken-sdk)
- Channels subscribed: `ticker` (bbo trigger), `book` (L2 depth)
- Book depth options: 10, 25, 100, 500, 1000 (default: 25)
- Reconnection: exponential backoff 5s→300s, max 50 attempts
- Falls back to REST-only after exhausting reconnection attempts

### Asset Naming
- Kraken internal: XBT, XXBT, XETH, ZUSD, ZEUR
- CCXT standard: BTC, ETH, USD, EUR (always use these)
- Balance suffixes: `.staked` (S), `.margin` (M), `.funding` (F), `.bonus` (B)
- Mapping handled in `exchange/kraken_adapter.py` `KrakenAssetMapper`

### Minimum Order Sizes
- BTC: 0.0001 | ETH: 0.01 | Fiat: 5 EUR/USD equivalent
- Other assets: check Kraken support docs (changes without notice)
- Code uses `min_trade_size_usd: 10` as a safe floor

### API Key Environment Variables
```
KRAKEN_API_KEY=...       # Public API key
KRAKEN_SECRET_KEY=...    # Private key (base64 encoded)
XAI_API_KEY=...          # xAI Grok AI key
```
All read via `os.getenv()` after `load_dotenv()`. Never hardcode keys.

## Naming Conventions

- **Portfolio value**: Always `portfolio_value_usd` when passing across service boundaries (risk_manager, MarketContext)
- **ATR**: `compute_atr()` returns `IndicatorResult`, not `float`. Use `result.value` to get the numeric ATR
- **Unrealized P&L**: `current_unrealized_pnl_pct` in MarketContext (not `current_pnl_pct`)
- **Config keys**: Use modern names (`cycle_interval`, `max_position_pct`, `max_daily_loss_pct`). Legacy names (`query_interval`, `max_position_size`, `max_daily_loss`) still work via fallback
- **Pair/symbol/asset**: `pair` = full symbol string like `BTC/USD`, `asset` = base currency like `BTC`, `symbol` = CCXT exchange symbol
- **Method prefixes**: `get_` = cached/state access, `fetch_` = external API call, `compute_` = TA math, `calculate_` = business logic math

## Ledger / Exact Money Standards (post 2026-06 audit)

All monetary values, portfolio aggregates, PnL, fees, position sizing, and cost basis **MUST** use exact `Decimal` (via `core.value_objects.Money`, `Price`, `Quantity` or direct `Decimal`) .

- Never store or compute monetary amounts as native `float`.
- Core VOs now enforce `Money.from_(...)` style (rejects non-integer float at construction).
- Critical flows are modeled with vendored canonical ledger kernel (`ledger_kernel/`) via `services/financial_kernel.py` (JournalEntry, validate, Ledger.apply, run_trace proofs).
- FIFO, risk sizing, backtest equity, grid profits, and fills produce or are reconcilable to balanced entries + equation holds.
- SQLite still uses REAL for storage (practical); all reconstruction and math uses Decimal.
- Grid accounting remains separate for now but uses Decimal types.
- See `services/financial_kernel.py:reconcile_trade_fill`, `verify_financial_flow`, `prove_roundtrip_pnl`.
- New code touching value: run Zero-Skip mentally (kernel expressible? prove equation?).

## Common Pitfalls

- CCXT uses standard symbols: `BTC/USD` not `XXBTZUSD` or `XBT/USD`
- Kraken asset mapping: XBT->BTC, XXBT->BTC, ZUSD->USD (handled in adapter)
- Nonce: nanosecond precision (`time * 1_000_000_000`), auto-retried up to 3 attempts with backoff. If persistent "Invalid nonce" errors: generate a new API key in Kraken settings
- `Price.__sub__` returns Decimal (not Price) — intentional for negative deltas
- config.json `cycle_interval` (not `query_interval`) — code handles both for backwards compat
- Tests use `python -m pytest` (not pytest directly) to ensure correct path resolution
- `TradingPair.from_symbol()` is the only factory method — `from_string()` was removed as dead code
- Strategy engine routes downtrend -> mean_reversion unconditionally; MR strategy enforces its own RSI<25 gate
- Regime stability filter requires 2+ consecutive observations before switching strategies (configurable `regime_stability_required`)
- Circuit breaker halt is permanent by design — requires bot restart (no auto-recovery)
- Holdings without trade history show P&L as $0/0% (not phantom profit). Console shows "Cost Basis: UNKNOWN". Enable `sync_trade_history` (default true) to import Kraken history on startup.
- Per-pair cooldowns: HOLD=1 cycle, risk-rejected=2, stop-loss=4. Prevents whipsaw re-entry and churn.
- Scanner only runs full scan every N cycles (default 4, ~1hr at normal interval). Cached pair list used between scans.
- Limit order timeout is 120s (configurable) before market fallback, up from 30s.
- Windows shutdown: use Ctrl+Break (not Ctrl+C, which is reserved for copy/paste)

## Platform Notes

- Windows/WSL environment
- UTF-8 auto-configured on Windows
- Console avoids Unicode emoji (cp1252 encoding issues)
- SQLite WAL mode for concurrent writes; WAL checkpoint on shutdown
- Ctrl+Break for graceful shutdown (Ctrl+C free for copy/paste)

## Database Persistence

- **Startup validation**: `Database.validate_on_startup()` runs on every launch
  - Closes orphaned OPEN journal entries older than 48h (marks SKIPPED)
  - Purges market_data older than 7 days
  - Purges ohlcv_data older than 90 days
  - Logs open position count for operator awareness
- **Shutdown**: commits pending writes, runs WAL checkpoint(TRUNCATE), closes connection
- **FIFO cost basis**: calculated from trade history, not position entity entry_price
- **Grid orders**: `paired_buy_price` persisted for profit tracking across restarts
- **Decision journal**: every AI decision recorded with indicators, risk assessment, and outcome linkage

## Web Dashboard

- **Backend**: `dashboard/` package — FastAPI app with multiple REST routers under `/api` + WebSocket
- **Frontend**: `frontend/` — React 18 + TypeScript + Vite + Zustand + Recharts
- **Pages**: Dashboard, Positions, Journal, Backtest, Config, Logs
- **Real-time**: WebSocket pushes portfolio, prices, decisions, logs to browser (all events include `ts` timestamp)
- **Emergency Stop**: `POST /api/emergency-stop` endpoint + red STOP button in status bar. Halts trading, optionally liquidates positions at market. Two-stage confirmation dialog.
- **Config Warnings**: PUT `/api/config` returns `warnings[]` listing any values clamped to safe ranges (field name, original value, applied value, valid range)
- **Engine coupling**: orchestrator has optional `event_callback` parameter — headless mode unaffected
- **Serving**: FastAPI serves React build as static files — single process, single port
- **Dev mode**: `start_dev.bat` runs Vite hot-reload on :5173 proxying API to :8080
- **Dependencies**: `fastapi`, `uvicorn[standard]` (in requirements.txt and pyproject.toml optional group)

## Versioning & Changelog

This project follows [Semantic Versioning](https://semver.org/). The current version must stay consistent across all files:

**Version sources (update all together):**
- `pyproject.toml` — `version = "X.Y.Z"` (canonical source)
- `main.py` — docstring and argparse description
- `ui/console_app.py` — banner and startup log message
- `README.md` — title heading
- `CLAUDE.md` — Project Overview line
- `.cursorrules` — title and Architecture Overview line
- `dashboard/app.py` — FastAPI app version
- `frontend/package.json` — npm package version
- `frontend/src/components/Layout/Sidebar.tsx` — sidebar brand display

**CHANGELOG.md rules:**
- Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
- Every release gets a dated `## [X.Y.Z] - YYYY-MM-DD` heading
- Categorize entries under: Added, Fixed, Changed, Removed, Deprecated, Security
- Use subcategories when helpful (e.g., "Added (Tests)", "Changed (Naming Standardization)")
- Footer links: each version gets a compare link (`[X.Y.Z]: https://github.com/.../compare/vPREV...vX.Y.Z`)
- No `[Unreleased]` section — changes go directly under the next version heading when released

**When to bump versions:**
- **Patch** (0.x.Y): Bug fixes, typo corrections, minor documentation updates
- **Minor** (0.X.0): New features, structural changes, significant test additions, breaking internal changes
- **Major** (X.0.0): Reserved for production-ready releases or breaking external API changes

## Known Limitations & Audit Findings

### Functional Audit (2026-04-06, v0.2.2)

A full functional and product audit identified and addressed these items:

**Fixed in v0.2.2:**
- Backtester P&L now deducts round-trip fees (was zero-fee, inflating results by 0.4-0.8%)
- Backtester Sharpe ratio now auto-detects candle timeframe (was hardcoded to hourly)
- Emergency stop (kill switch) added — `POST /api/emergency-stop` + dashboard button
- Config validation now returns clamping warnings instead of silently adjusting values
- Dashboard positions now show current market price and value (was showing $0 for positions without trade history)
- Walk-forward test set includes lookback overlap for indicator warm-up (was testing only ~6 bars out of ~216)
- Grid trading backtest uses optimization parameters and fee-viability filter (was hardcoded with arbitrary 0.3x capture)
- Mean reversion backtest uses ATR-based stops from optimization grid (was hardcoded 2% stop)
- Mean reversion logging suppressed during walk-forward optimization (`_quiet` flag)

**Known limitations (by design or awaiting future work):**
- **AI Role**: Strategy routing is 100% deterministic (regime-based). AI (Grok) generates signals for trend-following entries only (~30% of decisions). The system prompt is static. Learning agents propose parameter changes but do not retrain or fine-tune the model.
- **Agentic Tier**: Tier 1 (Scripted Automation). The bot reacts to signals but does not plan multi-step actions, adapt its own strategy, or reason about portfolio-level tradeoffs.
- **Stop-Losses**: Application-level only (position_monitor polls every 10-60s). No exchange-side stop orders. Fast markets can gap through SL levels.
- **Exchange Reconciliation**: Trade history synced on startup. Open-order reconciliation logs orphaned orders but does not auto-cancel them. Crash between order submission and DB write can still leave orphaned positions.
- **Backtest ≠ Live**: Backtester runs risk gates when RiskManager is provided (`main.py --backtest`) but does not exercise the AI path. Walk-forward optimization uses simplified sizing. Configurable slippage/spread friction available.
- **Dashboard**: No mobile-responsive CSS. Config page is JSON textarea (validated server-side). Config changes require restart. Optional bearer-token auth via `GODZILLABOT_DASHBOARD_TOKEN`.
- **Grid Portfolio Integration**: Grid fills persist to `grid_orders` table but do not write to `trades`/`positions`. Portfolio P&L and FIFO cost basis only reflect trend-following and mean-reversion trades. Grid profit is tracked separately via `grid.total_profit_usd`.
- **Single Exchange**: Kraken only. No cross-exchange price comparison or arbitrage.

### Prior Audits

See AUDIT_REPORT.md for the full zero-skip code audit (2026-04-04). Key findings (F-01 through F-27)
were fixed in PR #14. The audit report remains as reference documentation.

A second audit (2026-04-06) identified and fixed (PR #17):
- 5 dead code items removed (from_string, set_ws_feed, register_callback, reset_circuit_breaker, dead fee line)
- 3 bugs fixed (stale cache fallback, SELL fee overcalculation, donchian_55 signal not wired)
- 1 redundant gate removed (strategy_engine RSI pre-filter duplicated MR's own gate)
- 3 naming standardizations (portfolio_value_usd, ATR IndicatorResult, current_unrealized_pnl_pct)

A third zero-skip audit (2026-04-06, 123 files / 24,658 lines) identified 72 findings. Fixed in v0.4.2:
- 7 HIGH: ParameterStore bypass in MR/grid strategies, Sharpe annualization broken, IOC fill misreport, config write-before-validate, pair normalization for 4+ char tickers
- 12 MEDIUM: OHLCV DESC ordering, WebSocket auth bypass, emergency halt without peak, version mismatches, trailing_stop_base_pct not loadable, grid batch truncation, WS lock inconsistency, CI version check incomplete, SECURITY.md public disclosure
- 20 LOW: missing __rmul__, stale docs, Decimal precision, cooldown on AI exception, console_enabled wiring, singleton asserts, job eviction, slippage fallback, .env.* gitignore, pydantic dep, favicon 404
- 6 dead code items removed, 5 test issues fixed
- USD-equivalent stablecoin support: USDC/USDT added to trade sync, FIFO cost basis, cash balance consolidation, and market router normalization
