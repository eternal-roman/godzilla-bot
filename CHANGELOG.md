# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.2] - 2026-07-10

### Fixed
- Shadow ledger lot economics: open basis includes entry fee; dispose proceeds net exit fee (parity with PortfolioTracker FIFO)
- Dashboard `TradeResponse.fee_cost` missing `Decimal` import (blocked `create_app` schema load)

### Changed
- Single vendored ledger path: root `ledger/` only via `kernel_import` (docs/CI/agent notes aligned)
- Backtester calls `RiskManager.assess_trade` directly (no intermediate pipeline module)
- Learning agents: plain base class (no ABC ceremony)

### Removed
- Duplicate vendored trees `third_party/ledger` and `ledger_kernel/`
- Dead `services/financial_kernel.py`, `services/trade_risk_pipeline.py`
- Unused `Percentage` / `ConfidenceScore` VOs, `managed_kraken_adapter`, unused `circuit_breaker_recovery_pct`
- Archived `AUDIT_REPORT.md` / `LEDGER_AUDIT_REPORT.md`

### Added
- `tests/test_accounting_integrity.py` — fee/basis parity, realized PnL, circuit-breaker halt, admin halt auth
- Portfolio SoT tests for shadow preference and FIFO fallback

## [0.5.1] - 2026-07-10

### Changed
- Repository renamed **GodzillaBot → godzilla-bot** (kebab-case); distribution name `godzilla-bot`; CLI remains `godzillabot`
- CI: Dependabot (pip/npm/Actions), frontend production build job, concurrency + pip cache, Actions checkout@v7 / setup-python@v6 / setup-node@v6
- Frontend deps: react/react-dom 19.2.7, react-router-dom 7.18.1, vite 8.1.4, typescript-eslint 8.63, eslint-plugin-react-refresh 0.5.3 (`npm audit` clean)
- Docs: accuracy pass (fees 0.16%/0.26%, ~300 tests, React 19, grid→trades); compressed README/CLAUDE/`.cursorrules`; archived stale audit/plan banners

### Fixed
- `frontend/src/components/Logs/LogsPage.tsx` was ignored by bare `logs` gitignore (broke Linux CI typecheck); scoped to `/logs`

### Removed
- Stale remote branches (Dependabot noise, merged prep/fix/research branches)

## [0.5.0] - 2026-07-10

### Added (Accounting system Phases 1–7)
- `services/accounting/` ShadowLedger, FillEvent, recon, lifecycle, books snapshot API
- Vendored/path ledger kernel posts for fills; grid fills unified into `trades` + shadow
- `GET /api/accounting/snapshot`; `scripts/accounting_snapshot.py`
- Order lifecycle INTENT → SUBMITTED → FILLED; funding deposit/withdrawal ledger sync
- TradeVolume fee refresh; kraken-cli-aligned starter fees (0.16% maker / 0.26% taker)

### Fixed (Accounting / Fees)
- **fee_calculator:** starter tiers + `parse_trade_volume_payload` + live rate override
- **position_monitor:** FIFO realized P&L before persisting sell (A-02)
- **portfolio_tracker:** shadow open lots preferred for basis; `under_relieved` fail-closed (A-08)
- **history sync:** dedupe by `venue_trade_id` (A-01)
- **trades schema:** `fee_currency`, venue/client order ids

## [0.4.5] - 2026-06-22

### Added (Ledger Kernel + Exact Money Standards)
- Vendored canonical Python ledger reference under `ledger/` / kernel helpers
- `services/financial_kernel.py` double-entry proofs for fills
- `Money.from_()` strict constructor; monetary dataclasses prefer Decimal

### Changed (Precision & Hygiene)
- portfolio_tracker, risk_manager, fee paths, backtester: Decimal for value math
- CLAUDE.md documents ledger standards

### Fixed
- Float-for-money audit sites reduced; kernel proofs for buy/sell scenarios

## [0.4.4] - 2026-04-11

### Fixed (Orchestrator)
- `.STAKED` case bug: lowercase Kraken suffixes (`BTC.staked`, `.margin`, `.funding`, `.bonus`) are now excluded from portfolio peak seeding and reconciliation (were previously treated as tradeable, inflating the starting peak)
- Rolling win-rate update switched from `get_performance_summary()` (returns str) to `_compute_snapshot()` — previously failed silently with AttributeError every 3 stop-loss exits, so the risk manager's rolling win rate never updated
- Portfolio peak is now seeded AFTER trade-history sync + reconciliation so FIFO cost basis is populated before the first peak observation
- Exit action `pair_symbol` fallback now consults the position's quote currency instead of hardcoding `/USD` (USDC/USDT-quoted exits now journal correctly)
- Stop-loss / take-profit outcome recording skips rows with missing `pnl_usd` instead of recording $0 WINs
- Unknown trade side during Kraken history sync now skips loudly instead of defaulting to BUY (prevents cost-basis corruption)
- Reconciliation sums suffix variants (spot + `.staked` + `.margin` + ...) so staked assets no longer trigger false-positive CRITICAL logs
- MR-constructed `AIDecision` no longer hardcodes 10% sizing; reads `max_position_pct` from risk config and clamps SL/TP distances to sane positive bounds
- Grid allocation percentage is now a tunable ParameterStore key (`strategy.grid.allocation_pct`, default 0.30) instead of a hardcoded literal
- Fee break-even trade-size estimate now uses `max_position_pct` instead of hardcoded 10%
- `AIDecision` imported once at module top (deduped from two in-method imports)

### Fixed (Services)
- **ai_decision_engine:** `risk_score` clamp band corrected from `0.0–10.0` to `0.0–1.0` to match the system prompt contract and `AIDecision.risk_score` docstring; invalid-action fallback to HOLD now zeroes `suggested_size_pct`, `stop_loss_pct`, and `take_profit_pct`
- **pair_scanner:** MACD crossover bonus now checks signal direction — bearish histogram crossovers no longer receive the +12 opportunity bonus (was inflating scanner scores exactly the wrong way for a long-only bot); bearish signal alignment now scores `-15` instead of `+15`; scanner reads RSI/MACD/ATR periods from ParameterStore (previously bypassed learning tuning); `technical.macd.fast/slow/signal_period` and `technical.atr.period` loadable via `get_float(key, default)`
- **portfolio_tracker:** aggregate `unrealized_pnl_pct` no longer inflated by unknown-basis holdings — positions without a FIFO cost basis are now excluded from `total_invested`/`total_current` while still contributing their full market value to `total_value_usd` (single source of truth for portfolio value)
- **portfolio_tracker:** `.STAKED` exclusion case-fixed to match Kraken's lowercase suffix convention
- **backtester:** walk-forward test sets no longer count warm-up overlap bars as tradeable — `run()` accepts `trade_start_index` so the test loop skips the `MIN_LOOKBACK` bars pulled in from the training region (previously contaminated out-of-sample Sharpe with in-sample trades)
- **backtester:** grid simulation no longer filters out losing fills (`if net_pnl > 0` removed) — live grids commit at placement time, so the backtest must not retro-filter on profitability; grid spacing now reads `strategy.grid.spacing_atr_mult` from the ParameterStore (default 0.5) matching live behaviour; grid triggers on intraday bar range instead of bar-to-bar closes
- **backtester:** per-trade `pnl_usd` is now net of BOTH entry and exit fees (was only exit fee, overstating individual trade P&L); MR backtest replicates the live `bb_middle <= entry` guard so guaranteed-loss setups are skipped
- **learning_agents:** indicator hit-rate formula corrected for long-only — bearish signals that precede a losing trade are NO LONGER counted as "correct" (was a backwards inversion that drifted weights in the wrong direction)
- **learning_agents:** proposals are now saved BEFORE apply, so the audit trail survives apply failures
- **learning_agents:** `IndicatorLearningAgent` no longer adds phantom keys to `technical.signal_weights` that were never registered in the original dict
- **learning_agents:** regime agent guards against non-string regime values (prevents unhashable dict key)
- **position_monitor:** trailing-stop `_high_watermarks` entry is now only removed on SUCCESSFUL exit (or dry run) — transient exit failures used to drop the watermark, re-baselining the trail to the current lower price
- **position_monitor:** circuit-breaker portfolio value uses exchange balance where available (was DB `pos.quantity` only, diverging from portfolio_tracker)
- **websocket_feed:** `get_bid_ask_imbalance` is now symmetric — zero volume on either side returns 1.0 neutral (was asymmetric: zero-ask → 1.0, zero-bid → 0.0)

### Fixed (Persistence + Core + Config)
- **logging_setup:** `ConsoleFormatter` no longer strips the `[LEVEL]` prefix for messages starting with `[` — `[DB]`, `[Exchange]`, `[Order]`, etc. WARNING/ERROR lines now render with their severity (unknown level strings also warn loudly to stderr instead of silent INFO fallback)
- **repositories:** `PositionRepository.save` now archives existing CLOSED rows for the same asset (key suffixed with `#closed@<timestamp>`) before inserting a new OPEN position — realized_pnl history is no longer clobbered by ON CONFLICT UPDATE
- **database:** new `execute_insert(sql, params) -> int` helper returns rowid inside a context-managed cursor — callers that need `lastrowid` (parameter_store, learning_agents, trade_journal) no longer leak a cursor per insert
- **database:** `validate_on_startup` commits after each retention purge and defensively reads `cursor.rowcount` (aiosqlite returns `None` on some builds)
- **config:** `_clamp` helper now surfaces `null` substitutions as clamping warnings (previously silent); unknown log-level strings warn to stderr instead of silent INFO fallback
- **core/value_objects:** `Percentage.allow_extended_range` is no longer a dataclass field — two `Percentage(5)` instances with different construction flags now compare equal; `TradingPair.from_symbol` regex rejects all-digit tickers like `123/456`
- **exchange/kraken_adapter:** timeout path now uses CCXT-standard `'closed'`/`'canceled'` status vocabulary (not the non-standard `'partial'`) with `partial_fill: bool` as a companion flag; error path preserves last-known partial fills via a best-effort `fetch_order` instead of silently discarding them
- **main:** dashboard now binds to `127.0.0.1` by default (new `--host` flag); binding to `0.0.0.0`/`::` requires `GODZILLABOT_DASHBOARD_TOKEN` to be set — refuses to expose the kill switch on the LAN without auth
- **parameter_store:** `get()` returns deep copies for mutable container types (dict/list) so callers cannot mutate the cache and bypass the audit trail; `get_float/get_int` accept optional defaults; new `strategy.grid.allocation_pct` key

### Fixed (Dashboard backend)
- `routers/performance.py`, `routers/decisions.py`, `routers/trades.py`: NULL DB columns are now coerced to sane defaults before pydantic validation — previously, any NULL in `decision_journal` or `performance_metrics` raised a 500 because `dict.get(key, default)` only returns the default for MISSING keys, not present-but-NULL values
- `ws_manager.broadcast`: iterates a snapshot of `_connections` to prevent "list changed size during iteration" when a concurrent disconnect mutates the list mid-broadcast
- `event_bus.set_ws_manager`: replaced deprecated `asyncio.get_event_loop()` with `get_running_loop()` (was fragile on Python 3.12+)
- `app.lifespan`: engine task now has a `done_callback` so startup exceptions are logged loudly instead of silently leaving the dashboard running against a dead engine; shutdown sequence hardened against partial failures
- `routers/config.py`: all file I/O is UTF-8 explicit (previously used Windows cp1252 default); new 256 KiB payload limit blocks memory-exhaustion via `body: dict`; response now includes `restart_required: true`
- `routers/backtest.py`: new `_safe_number` helper caps `float('inf')`/`NaN` from `profit_factor`/`sharpe_ratio`/etc. so the JSON response is valid (previously emitted literal `Infinity` tokens, breaking `JSON.parse` on the frontend); job eviction now skips in-flight jobs (preventing eviction-and-resurrect dict growth); overfit detection fixed for negative train Sharpe
- `auth.py`: `/api/config/` (trailing slash) no longer bypasses the GET auth check; removed dead WebSocket middleware branch (BaseHTTPMiddleware doesn't intercept WS scopes)
- `schemas.py`: `ConfigWarning.original` is now `Optional[float]` so null-substitution warnings serialize; `ConfigResponse.restart_required` added

### Fixed (Frontend)
- `PositionsPage`: column header "Entry Price" → "Cost Basis" (was actually rendering FIFO cost basis)
- `SessionCard`: neutral F&G boundary fixed (`> 50` → `>= 50`) so exactly-neutral no longer renders as loss
- `BacktestPage`: polling switched from `setInterval` to chained `setTimeout` to prevent overlapping in-flight requests when a poll takes longer than the interval; `profit_factor` display now uses `isFinite(...)` check that also catches the >=999 cap from the backend safe-number helper
- `StatusBar`: guards against malformed `startedAt` (renders `--` instead of `NaN m`)
- `useDashboardStore`: removed dead setters (`setPortfolio`, `addLog`) that were defined but never called
- `formatters.formatPct`: fixed `-0.0%` display (rounded-to-zero values now render as `+0.0%`)
- `eslint.config.js`: bumped `ecmaVersion` from 2020 to 2023 to match `tsconfig.app.json` target

### Fixed (Tests + CI + Docs)
- `test_kraken_adapter.test_missing_one_pad_fixed` — fixture was a 15-byte input whose base64 encoding had no padding, so the test body was silently skipped since it was written; fixture corrected to a 16-byte input that guarantees padding
- `test_kraken_adapter.test_nonce_based_on_time_ns` — margin tolerance 1ms → 100ms to tolerate Windows timer jitter under CI load
- `test_websocket.test_missing_qty_field_treated_as_zero` — expectation updated to match symmetric zero-volume handling in production
- `scripts/lint_param_store.py` — paths are now anchored to repo root (works from any cwd) and missing scan targets fail loudly instead of silent-passing CI
- `pyproject.toml`: dashboard dependencies (`fastapi`, `uvicorn`, `pydantic`) moved into core `[project.dependencies]` with upper caps so `pip install godzillabot` gives a working install; new `[tool.setuptools] py-modules` lists top-level `main`/`config`/`constants`/`logging_setup` modules so the wheel install actually finds them
- `requirements.txt` — added upper caps on `fastapi/uvicorn/pydantic` to match pyproject.toml
- `.gitignore` — added `*.db`, `*.sqlite*`, `*.db-wal`, `*.db-shm` patterns
- `start_dev.bat` — activates `.venv` before launching the API (matches `start_all.bat`)
- `.github/workflows/ci.yml` — new advisory ruff step runs the full rule set from `pyproject.toml` (previously only `F401` was exercised)

### Known limitations (deferred)
- The 4 items deliberately deferred in PR #31 (frontend package.json version pins, EMA default periods, `compute_volume_analysis` direction, `compute_donchian` return type) remain deferred. They require coordinated multi-file test updates and are tracked separately.

## [0.4.3] - 2026-04-10

### Fixed (Risk Manager)
- Wired 6 ParameterStore bypasses: `risk.rr_min`, `risk.fee_viability_pct`, `risk.win_rate_halve_threshold`, `risk.profit_lock_floor_low/high`, `risk.boost_thresholds`, `risk.session_multipliers`
- Gate 1 confidence threshold fallback corrected from 0.6 to 0.65
- Reject trades with post-gate position size below `MIN_TRADE_SIZE_USD` instead of approving zero-sized trades
- `parameter_store.set()` and `bulk_set()` are now atomic (single transaction)

### Fixed (Exchange)
- Nonce precision now uses `time.time_ns()` (no float-precision loss)
- OHLCV pagination walks backward from computed start timestamp (was broken — returned only first batch)
- Auth retry count consistent with other methods (3 attempts)
- Retry backoff is now exponential (was linear)
- IOC limit prices rounded via `price_to_precision` (was raw float)
- Fee currency reconciliation in limit-with-timeout fallback
- `fetch_ohlcv` returns `[]` instead of `None`

### Fixed (Persistence)
- Retention purges (48h orphan journal, 7d market_data, 90d ohlcv) use Python-computed UTC ISO thresholds — timezone/format mismatch with SQLite `datetime('now', ...)` resolved
- Cursor leaks removed via `async with connection.execute(...)` pattern
- `write_transaction` no longer collides with aiosqlite implicit transactions
- Truthy-zero data loss fixed: `realized_pnl=0`, `executed_price=0`, etc. no longer coerced to `None`
- `get_usd_trades` guards against empty quote lists
- `infer_open_position_quotes_from_trades` is now atomic
- Non-stablecoin quote assertion added to `get_implicit_quote_trades`

### Fixed (Orchestrator)
- Cooldown on AI exception now uses `cycle_count + cooldown_rejected` instead of literal `2`
- `_last_portfolio_value` attribute now set every cycle (admin halt no longer records peak=0.0)
- Zero-fill BUY and unrecognized-action branches now record journal outcomes (no more orphaned decisions)
- Admin server uses `hmac.compare_digest` for token comparison
- Admin server warns on non-loopback bind

### Fixed (Position Monitor + Grid)
- Circuit breaker halt is now permanent (auto-reset removed) — matches documented behavior
- Trailing stop base percent and ATR multiplier now read via ParameterStore
- Exit P&L optionally uses FIFO cost basis from PortfolioTracker (setter injection)
- Grid strategy now reloads active grids from `grid_orders` on restart (paired_buy_price, total_profit_usd restored)
- Grid counter-order uses actual fill average (not limit price)
- Removed dead `_cash_reserve_pct` field

### Fixed (Core + Config)
- `TradingPair` regex accepts digit-containing tickers (e.g., 1INCH/USD)
- `config._clamp` now handles `None` values without silently defaulting to lower bound
- `max_open_positions` clamping now records warnings
- Backtest mode honors `settings.logging` configuration
- SIGBREAK handler raises `KeyboardInterrupt` for graceful shutdown (instead of `sys.exit`)
- `logging_setup.setup_logging` closes file handlers on reinvocation

### Fixed (Dashboard backend)
- `/api/config` GET now requires auth (was exposing config contents)
- `/ws` WebSocket auth check moved into handler (middleware does not reliably intercept WS scopes)
- `event_bus.add_log` uses `run_coroutine_threadsafe` for thread safety
- `ws_manager.disconnect` calls `ws.close()`
- `strategy_perf.py` awaits `param_store.snapshot()` correctly
- Learning router returns consistent response shape; exception text no longer leaked

### Fixed (Frontend)
- `useApi` sends `Authorization: Bearer <token>` (from localStorage) on all requests
- `useWebSocket` reconnect timer is tracked and cleared on unmount
- `useDashboardStore` now handles `performance_updated` and `ws_status` WS events
- `JournalPage` uses `AbortController` to prevent stale-response races
- Emergency stop POST now includes auth header
- Dead code removed (`colors.ts`, `DinoAscii.tsx` placeholder)

### Fixed (CI + Docs)
- CI ruff lint step now propagates failures (was silently swallowed)
- README config.json example updated to include SOL/USD pair and logging section
- Bumped version to 0.4.3 across all 10 canonical sources

## [0.4.2] - 2026-04-06

### Fixed

- **ParameterStore bypass**: mean reversion strategy now uses `_sl_pct` / `_size_mult` properties instead of hardcoded constants; grid strategy uses `_eff_*` properties for levels/spacing — learning agent parameter tuning now takes effect
- **Sharpe annualization**: trade journal `_compute_snapshot` now SELECTs `closed_at` column; annualization uses actual trade timestamps instead of always falling back to 365 trades/year
- **IOC fill misreport**: Kraken adapter market fallback uses explicit `None` check instead of falsy-or, preventing `filled: 0` from being treated as `remaining`
- **Config write-before-validate**: config router now writes to temp file, validates, then atomically replaces original — corrupted JSON no longer persists on validation failure
- **Pair normalization**: market router handles variable-length tickers (DOGE, MATIC, AVAX) using known quote currency suffix matching instead of 3-char assumption
- **OHLCV ordering**: `get_recent_ohlcv` returns most recent N candles in chronological (ASC) order via subquery, preventing silent indicator inversion
- **WebSocket auth**: `/ws` endpoint now requires `?token=` when dashboard auth is enabled; token comparison uses `hmac.compare_digest` (constant-time)
- **Emergency/admin halt**: uses new `monitor.halt(portfolio_value)` method that sets `_halt_peak`, preventing immediate auto-un-halt when recovery mode is enabled
- **Version strings**: fixed stale `v0.2.0` in `ui/console_app.py` log message and `frontend/Sidebar.tsx`
- **Grid batch truncation**: incomplete batch responses from exchange now fall back to sequential placement instead of silently dropping unplaced levels
- **WebSocket feed locks**: `get_bid_ask_imbalance()` and `get_spread()` now use async lock, consistent with `get_price()`
- **Cooldown on AI error**: orchestrator sets 2-cycle cooldown when `_analyze_and_trade` raises, preventing rapid API credit burn
- **Test fixes**: integration test asserts correct method (`execute_slippage_capped_remainder`), `RiskManager` constructed with `TradingConfig`, `session_phase='middle'` corrected to `'mid'`, session context test includes failure details

### Added

- `PositionMonitor.halt(portfolio_value)` public method for safe circuit breaker activation with peak tracking
- `setup_logging()` `console_enabled` parameter — `logging.console_enabled` config now works
- `config.py` loads `trailing_stop_base_pct` from config.json (was stuck at default 0.03)
- Slippage config fields (`max_market_slippage_pct`, `max_emergency_slippage_pct`, `backtest_slippage_pct`, `backtest_half_spread_pct`) now emit clamping warnings via `_clamp()`
- `Price.__rmul__` and `Quantity.__rmul__` — scalar-first multiplication (`3 * Price('5')`) now works
- Backtest job store eviction at 50 entries to prevent unbounded memory growth
- Emergency stop defaults to 2% slippage when no slippage config is set (was 0%, causing market order failures)
- Learning proposals API filters by `agent` parameter for non-pending statuses
- `.gitignore`: `.env.*` pattern covers `.env.production`, `.env.local`, etc.
- `pydantic` added to `pyproject.toml` dashboard optional dependencies
- CI version check now covers `CLAUDE.md` and `.cursorrules`

### Changed

- **USD-equivalent stablecoin support**: USDC and USDT balances now count toward portfolio cash total (previously only USD); trade history sync imports `/USDT` trades; FIFO cost basis queries include USDT; market router normalizes USDC-quoted pairs
- Dashboard singleton guards use `RuntimeError` instead of bare `assert` (safe under `python -O`)
- `SECURITY.md` directs vulnerability reports to GitHub Security Advisories (was public issues)
- `fee_cost` comment on `Trade` entity corrected from "round-trip" to "single-leg"
- CLAUDE.md nonce documentation corrected from microsecond to nanosecond precision
- Backtester grid fee calculation uses proper Decimal arithmetic (`Decimal(str(a)) * Decimal(str(b))`)
- Grid strategy `base_asset` extraction uses slash-split only (removed fragile `.replace('USD', '')` fallback)
- SQLite busy timeout set to 30s (was default 5s)
- `frontend/package.json` version synced to 0.4.2
- `frontend/index.html` uses inline data URI favicon (was 404 for missing `/favicon.svg`)

### Removed

- Unused imports: `Set` (pair_scanner), `Position` (portfolio_tracker), `Decimal` (market_data_service), `asyncio` (sentiment_service), `sys` (dashboard/app), `os` (dashboard/auth)
- Dead `get_logger()` function from `logging_setup.py`

[0.4.3]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.1...v0.4.2

## [0.4.1] - 2026-04-06

### Added

- `Position.quote_currency` / `trading_pair_symbol` with persistence and emergency/position-monitor exits using stored quote (no hardcoded `/USD`)
- `RiskManager.assess_grid_deployment` and orchestrator wiring so grid deploy shares economic gates with discretionary entries
- Configurable max slippage on market/IOC legs (`max_market_slippage_pct`, `max_emergency_slippage_pct`) in Kraken adapter, orchestrator, emergency router, and position monitor
- `strategy.mean_reversion_exclusive` (default true): MR HOLD skips Grok
- `Database.write_transaction` + atomic trade/position/journal writes in `_execute_trade`
- Startup reconciliation pass (`reconciliation.enabled`): logs CRITICAL when exchange balance is far below DB open qty
- `GET /api/status`: `kraken_market_ws_connected`, `trading_halted`; dashboard status bar labels Dashboard vs Kraken WS
- Optional headless admin halt: `trading.admin_bind` + `GODZILLABOT_ADMIN_TOKEN`, `POST /halt`
- `services/trade_risk_pipeline.py`; backtester uses `RiskManager` + optional `backtest.slippage_pct` / `half_spread_pct` when run via `main.py --backtest`
- Tests: trade-risk pipeline parity, backtester friction; integration mocks for slippage exit path

### Changed

- Parameter audit history ordering uses `id DESC` for stable newest-first rows when timestamps collide
- README: accurate REST description, backtest limitations, reconciliation and admin halt documentation

### Fixed

- SELL realized P&L path uses `Decimal` for fee subtraction at the journal boundary

[0.4.1]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.0...v0.4.1

## [0.4.0] - 2026-04-06

### Added (Agentic Platform Infrastructure)

- **ParameterStore** (`services/parameter_store.py`): centralized store for all ~35 hardcoded trading parameters with DB persistence, audit trail, get/set/rollback, and snapshot export — foundation for learning agents
- **Learning Agents** (`services/learning_agents.py`): four agents (IndicatorLearning, StrategyAdaptation, RegimeLearning, RiskFramework) that audit trade outcomes and propose ParameterStore updates — auto-apply at >=85% confidence, human review at 65-85%
- **Dashboard APIs**: 3 new router files (learning proposals, parameter management, strategy performance) with REST endpoints for the agentic system
- **Database**: 3 new tables (`parameter_store`, `parameter_audit`, `learning_proposals`) + `strategy` column on `decision_journal`
- **Tests**: ParameterStore CRUD/rollback/history tests

### Changed

- `services/technical_analysis.py`: `analyze_pair()` and `multi_timeframe_analysis()` accept optional `params` dict to read indicator periods, thresholds, and signal weights from ParameterStore instead of hardcoded constants
- `services/mean_reversion_strategy.py`: constructor accepts `param_store`, all entry thresholds (RSI, BB%B, volume ratio) read from store with fallback to compiled defaults
- `services/grid_strategy.py`: constructor accepts `param_store`, grid spacing/levels read from store
- `services/risk_manager.py`: `set_param_store()` setter for late injection, hardcoded R:R minimum and fee viability threshold read from store
- `services/strategy_engine.py`: constructor accepts `param_store`, volatility threshold read from store
- `services/trade_journal.py`: `record_decision()` accepts `strategy` parameter, new `get_per_strategy_stats()` method for per-strategy performance
- `bot/orchestrator.py`: creates ParameterStore and LearningAgentOrchestrator; passes param snapshot to technical analysis; runs learning agents in daily reset loop
- `dashboard/app.py`: registers 3 new routers (learning, parameters, strategy_perf), stores param_store and learning on app.state

## [0.3.0] - 2026-04-06

### Added

- orchestrator: adaptive cycle interval — adjusts trading loop speed based on market volatility (5min fast / 15min normal / 30min slow), configurable thresholds via `volatility_fast_threshold` and `volatility_slow_threshold`
- orchestrator: per-pair cooldown after HOLD (1 cycle), risk rejection (2 cycles), and stop-loss exit (4 cycles) to prevent churn and whipsaw re-entry
- orchestrator: scanner frequency decoupling — full pair scanner runs every N cycles (default 4, ~1hr), cached pair list reused between scans
- orchestrator: Kraken trade history sync on startup — fetches all historical trades from exchange and imports missing records into local DB, populating FIFO cost basis for all positions (fixes "Cost Basis: UNKNOWN" for externally-acquired holdings)
- orchestrator: position-first analysis ordering — pairs with existing positions are analyzed before new opportunities (exit timing is more urgent than entry discovery)
- orchestrator: rolling win-rate updates every 3 completed trades instead of only at midnight UTC
- strategy_engine: regime stability filter — requires 2+ consecutive regime observations before switching strategy, preventing grid deploy/cancel oscillation on regime boundaries
- config: 14 new TradingConfig fields for adaptive cycle, scanner caching, cooldowns, regime stability, limit order timeout, and trade history sync

### Changed

- orchestrator: limit order fill timeout increased from 30s to 120s (configurable via `limit_order_timeout`) to improve maker fee capture rate (0.25% vs 0.40%)
- strategy_engine: `StrategyEngine` now accepts `regime_stability_required` constructor parameter and tracks regime history per pair

## [0.2.2] - 2026-04-06

### Added

- dashboard: emergency stop (kill switch) endpoint `POST /api/emergency-stop` with optional position liquidation, confirmation dialogs, and red STOP button in status bar
- config: validation feedback — PUT `/api/config` now returns `warnings[]` listing any values that were clamped to safe ranges (previously silent)
- backtester: round-trip fee accounting — all P&L calculations now deduct maker entry + taker exit fees via `fee_calculator` (previously zero-fee, inflating results by 0.4-0.8%)
- backtester: automatic Sharpe ratio timeframe detection — derives `periods_per_year` from OHLCV candle intervals instead of hardcoding hourly (fixes incorrect annualization for 4h/1d backtests)
- frontend: config warnings panel showing clamped field names, original values, safe ranges, and applied values
- frontend: emergency stop button CSS with hover glow and disabled state for halted bots

### Fixed

- dashboard positions: shows current market price and value instead of zero cost basis (was displaying `@ $0.0000` and `$0.00` for positions without trade history)
- dashboard positions: P&L displays "N/A" and entry price shows "Unknown" when cost basis is indeterminate (previously showed misleading `+0.0%` and `$0.0000`)
- backtester: walk-forward test set now includes lookback overlap — 720 bars yields ~216 test bars instead of ~6 (was `ohlcv[split:]` without indicator warm-up history)
- backtester: grid trading uses optimization parameters (`risk_per_trade_pct`, `stop_loss_atr_mult`) instead of hardcoded values; only counts upward fills; skips trades unprofitable after fees
- backtester: mean reversion uses ATR-based stop loss via `stop_loss_atr_mult` parameter instead of hardcoded 2% stop (walk-forward optimization now meaningfully affects MR trades)
- backtester: mean reversion logging suppressed during walk-forward parameter search (`_quiet` flag) — eliminates 27 identical BUY signal log lines per optimization run

### Changed

- README: updated AI description from "AI-Powered" to "AI-Enhanced" to accurately reflect that strategy routing is deterministic and AI generates signals for ~30% of decisions (trend-following only)
- README: added Known Limitations section covering: AI role, application-level stop-losses, exchange reconciliation gap, backtest vs live divergence, dashboard limitations
- README: updated architecture to show 10 REST endpoints (was 9) and regime-based strategy routing in pipeline diagram
- CLAUDE.md: added Known Limitations & Audit Findings section documenting functional audit results
- CLAUDE.md: updated dashboard description to include emergency stop and config warnings
- .cursorrules: updated architecture overview and added known limitations reference

## [0.2.1] - 2026-04-06

### Fixed

- orchestrator: dashboard now shows all available exchange assets, not just scanner top-N or configured pairs (fetches prices for all non-zero balances)
- backtester: walk-forward optimization no longer floods CLI with 29 repeated summary dumps (grid search runs suppressed, only final train/test results shown)
- backtest router: walk-forward results now return full structured metrics (equity curves, Sharpe, win rate, drawdown) instead of plain-text summary strings
- backtest router: walk-forward insufficient data now returns proper "failed" status instead of silent empty result
- BacktestPage: walk-forward results now render in dashboard — best params table, train vs test comparison, dual equity curves, parameter grid, overfitting warning
- BacktestPage: fixed polling interval memory leak on component unmount and rapid re-runs

### Changed

- frontend types: `BacktestResult.result` refactored to discriminated union (`SingleBacktestResult | WalkForwardResult`) with shared `BacktestMetrics` interface
- backtest router: extracted `_serialize_backtest_result()` helper to ensure consistent metric serialization between single and walk-forward modes

## [0.2.0] - 2026-04-06

### Added

- GitHub Actions CI/CD workflow (Python 3.11/3.12 matrix, import verification)
- SECURITY.md with vulnerability reporting policy and scope
- CODEOWNERS for review enforcement (@eternal-roman)
- LICENSE file (MIT)
- CLAUDE.md agent instructions for Claude Code

### Added (Tests)

- test_sentiment.py: Fear & Greed classification boundary tests, API fallback chain, cache behavior (11 tests)
- test_websocket.py: Order book update merge logic, bid/ask imbalance, spread calculation, depth truncation (20 tests)
- test_pair_scanner.py: Scoring formula validation, pair discovery filters, stablecoin/wrapped asset exclusion (18 tests)
- test_kraken_adapter.py: Nonce monotonicity (1000 rapid calls), asset mapping roundtrips, base64 padding fix (27 tests)
- test_services.py: Deep MACD crossover/histogram tests, ATR Wilder's smoothing/gap detection, Donchian channel edge cases (24 new tests)

### Fixed

- market_data_service: stale cache now returned as last resort when REST also fails (previously returned None, losing available data)
- orchestrator: SELL trades now record single-leg exit fee instead of full round-trip fee (was overstating SELL costs)
- orchestrator: removed dead `entry_fee = ... * 0` calculation that always evaluated to zero
- strategy_engine: removed redundant RSI>30 gate that blocked mean reversion selection (MeanReversionStrategy already enforces its own RSI<25 entry threshold)
- technical_analysis: donchian_55 signal now extracted and weighted in aggregation (was computed but never contributed to signal scoring)
- risk_manager: replaced `base_risk = base_risk` no-op with explicit `pass` and comment

### Removed

- value_objects: dead `TradingPair.from_string()` method (zero callers, identical to `from_symbol()`)
- market_data_service: dead `set_ws_feed()` method (zero callers, WS feed always injected via constructor)
- websocket_feed: dead `register_callback()` method (zero callers, callback list always empty)
- position_monitor: dead `reset_circuit_breaker()` method (zero callers, circuit breaker halt is intentionally permanent and requires restart)
- godzillabot/__init__.py: removed (version already in pyproject.toml)

### Changed (Naming Standardization)

- risk_manager: renamed `portfolio_value` parameter to `portfolio_value_usd` across all methods and callers for cross-service consistency with MarketContext
- technical_analysis: `compute_atr()` now returns `IndicatorResult` (like all other indicators) instead of raw `float`; all consumers updated to use `.value`
- ai_decision_engine: renamed `current_pnl_pct` to `current_unrealized_pnl_pct` in MarketContext dataclass for consistency with PortfolioSummary naming

### Changed

- Flattened `godzillabot/` package into project root (bot/, core/, exchange/, persistence/, services/, ui/, config.py, constants.py, logging_setup.py now at top level)
- All imports updated from `from godzillabot.X` to `from X`
- README.md: corrected test count (233), fixed config key names, added missing services to architecture
- .gitignore: replaced GitHub template boilerplate with focused project-specific patterns
- pyproject.toml: removed unused dev dependencies (factory-boy, hypothesis, pytest-benchmark, pre-commit), removed unused pytest markers (e2e, performance, security)
- config.json example in README now matches actual keys (cycle_interval, max_position_pct, etc.)

## [0.1.0] - 2026-02-13

### Added

- Backtesting framework with CLI arguments (--backtest, --capital, --pair, --optimize)
- Grid strategy with multi-level batch order placement
- WebSocket real-time market data feed with REST API fallback
- FOREX session-aware trading (session-based position sizing and time context)
- AI decision journal with JSON-safe serialization for learning
- Dynamic USD pair discovery via PairScanner
- Position monitor with WebSocket-driven price tracking
- Dual-speed concurrent trading and monitoring loops
- Order book imbalance data integrated into AI decision context
- Mean reversion and strategy engine services
- Sentiment service for market sentiment analysis
- Expanded technical analysis (new indicators, session context support)
- Comprehensive test coverage (test_services, test_integration, test_session_context)

### Changed

- AI model upgraded to grok-4-1-fast-reasoning (2048 tokens, 60s timeout)
- Trading pairs focused to BTC/USD, ETH/USD, ADA/USD
- Risk manager adapts position sizing based on win rate and portfolio performance
- Drawdown calculation uses effective peak value for accuracy
- Portfolio peak initialization includes cash and asset market values
- Fee calculator updated to current Kraken Pro Spot fee tiers
- OHLCV fetch limits increased for deeper technical analysis
- PairScanner uses cached ticker data to reduce API calls

### Fixed

- SELL order handling for partial fills and full position exits
- Float-precision issues in position size calculations (20%/10% caps)
- Quantity calculation accuracy in position updates
- Daily reset logic for performance metrics

### Removed

- Deprecated sentiment formatting method

[0.5.2]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.5...v0.5.0
[0.4.5]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/eternal-roman/godzilla-bot/compare/v0.4.3...v0.4.4
[0.4.0]: https://github.com/eternal-roman/godzilla-bot/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/eternal-roman/godzilla-bot/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/eternal-roman/godzilla-bot/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/eternal-roman/godzilla-bot/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/eternal-roman/godzilla-bot/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/eternal-roman/godzilla-bot/releases/tag/v0.1.0
