# GodzillaBot - Claude Code Instructions

## Project Overview

GodzillaBot v0.2.0 is an AI-powered cryptocurrency trading bot using xAI Grok for trading decisions on Kraken. Python 3.11+, async architecture, DDD layered design.

## Repository Structure

```
core/           -- entities.py, value_objects.py, enums.py (domain layer, immutable VOs)
services/       -- 16 modules: AI, TA, risk, portfolio, fees, strategies, WebSocket, etc.
exchange/       -- kraken_adapter.py (CCXT-based, nonce management)
persistence/    -- database.py (SQLite/WAL), repositories.py (Trade, Position, MarketData)
bot/            -- orchestrator.py (dual-speed trading loop: 15min analysis + 60s monitoring)
ui/             -- console_app.py (initialization, banner, shutdown)
config.py       -- Settings dataclasses loaded from config.json
constants.py    -- ANSI color codes
logging_setup.py
main.py         -- CLI entry point (--dry-run, --live, --backtest, --optimize)
config.json     -- Single source of truth for all settings
```

## Key Technical Decisions

- **DDD architecture**: Core domain (entities, value objects) has no external dependencies
- **CCXT for exchange**: Standard symbols (BTC/USD not XXBTZUSD), handles Kraken quirks
- **Async throughout**: All I/O is async (aiosqlite, aiohttp, ccxt async)
- **Dual-speed loop**: Fast position monitoring (60s) + slow trading analysis (15min)
- **WebSocket + REST**: Kraken WS v2 for real-time data, REST fallback
- **FIFO cost basis**: Sells applied to oldest purchases first
- **No Unicode emoji**: Console output avoids emoji (Windows charmap issues)

## Build & Run

```bash
# Install
pip install -r requirements.txt

# Dry run (paper trading)
python main.py --dry-run

# Live trading
python main.py --live

# Backtest
python main.py --backtest --pair BTC/USD --bars 720 --capital 600

# Walk-forward optimization
python main.py --backtest --optimize --pair ETH/USD --bars 2000

# Tests (233 tests)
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

## Fee Calculator

Kraken Pro Spot 9-tier schedule. Tier 0: maker 0.25%, taker 0.40%.
Never inflate fees. See fee_calculator.py for all tiers.
Fee recording is single-leg: BUY trades store entry fee, SELL trades store exit fee (not round-trip).

## Naming Conventions

- **Portfolio value**: Always `portfolio_value_usd` when passing across service boundaries (risk_manager, MarketContext)
- **ATR**: `compute_atr()` returns `IndicatorResult`, not `float`. Use `result.value` to get the numeric ATR
- **Unrealized P&L**: `current_unrealized_pnl_pct` in MarketContext (not `current_pnl_pct`)
- **Config keys**: Use modern names (`cycle_interval`, `max_position_pct`, `max_daily_loss_pct`). Legacy names (`query_interval`, `max_position_size`, `max_daily_loss`) still work via fallback
- **Pair/symbol/asset**: `pair` = full symbol string like `BTC/USD`, `asset` = base currency like `BTC`, `symbol` = CCXT exchange symbol
- **Method prefixes**: `get_` = cached/state access, `fetch_` = external API call, `compute_` = TA math, `calculate_` = business logic math

## Common Pitfalls

- CCXT uses standard symbols: `BTC/USD` not `XXBTZUSD` or `XBT/USD`
- Kraken asset mapping: XBT->BTC, XXBT->BTC, ZUSD->USD (handled in adapter)
- Nonce conflicts: Auto-retried up to 3 attempts with backoff
- `Price.__sub__` returns Decimal (not Price) — intentional for negative deltas
- config.json `cycle_interval` (not `query_interval`) — code handles both for backwards compat
- Tests use `python -m pytest` (not pytest directly) to ensure correct path resolution
- `TradingPair.from_symbol()` is the only factory method — `from_string()` was removed as dead code
- Strategy engine routes downtrend -> mean_reversion unconditionally; MR strategy enforces its own RSI<25 gate
- Circuit breaker halt is permanent by design — requires bot restart (no auto-recovery)

## Platform Notes

- Windows/WSL environment
- UTF-8 auto-configured on Windows
- Console avoids Unicode emoji (cp1252 encoding issues)
- SQLite WAL mode for concurrent writes

## Versioning & Changelog

This project follows [Semantic Versioning](https://semver.org/). The current version must stay consistent across all files:

**Version sources (update all together):**
- `pyproject.toml` — `version = "X.Y.Z"` (canonical source)
- `main.py` — docstring and argparse description
- `ui/console_app.py` — banner and startup log message
- `README.md` — title heading
- `CLAUDE.md` — Project Overview line
- `.cursorrules` — title and Architecture Overview line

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

## Known Audit Findings

See AUDIT_REPORT.md for the full zero-skip audit (2026-04-04). Key findings (F-01 through F-27)
were fixed in PR #14. The audit report remains as reference documentation.

A second audit (2026-04-06) identified and fixed:
- 5 dead code items removed (from_string, set_ws_feed, register_callback, reset_circuit_breaker, dead fee line)
- 3 bugs fixed (stale cache fallback, SELL fee overcalculation, donchian_55 signal not wired)
- 1 redundant gate removed (strategy_engine RSI pre-filter duplicated MR's own gate)
- 3 naming standardizations (portfolio_value_usd, ATR IndicatorResult, current_unrealized_pnl_pct)
