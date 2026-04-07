# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[0.4.1]: https://github.com/eternal-roman/GodzillaBot/compare/v0.4.0...v0.4.1

## [0.4.0] - 2026-04-06

### Added (Agentic Platform Infrastructure)

- **ParameterStore** (`services/parameter_store.py`): centralized store for all ~35 hardcoded trading parameters with DB persistence, audit trail, get/set/rollback, and snapshot export — foundation for learning agents
- **KellySizer** (`services/kelly_sizer.py`): per-strategy Kelly criterion position sizing replacing crude Gate 8 win-rate halving — uses half-Kelly with sample-size discount and max-fraction clamping
- **SignalEnsemble** (`services/signal_ensemble.py`): Sharpe-weighted blending of signal sources (technical, AI, sentiment) — sources with negative rolling Sharpe get zero weight, accurate sources upweighted via softmax
- **Learning Agents** (`services/learning_agents.py`): four agents (IndicatorLearning, StrategyAdaptation, RegimeLearning, RiskFramework) that audit trade outcomes and propose ParameterStore updates — auto-apply at >=85% confidence, human review at 65-85%
- **ContinuousRegimeDetector** (`services/strategy_engine.py`): probability-based regime detection replacing 6 discrete labels — enables strategy blending based on regime probabilities instead of binary routing
- **Dashboard APIs**: 3 new router files (learning proposals, parameter management, strategy performance) with 10 new REST endpoints for the agentic system
- **Database**: 4 new tables (`parameter_store`, `parameter_audit`, `signal_ensemble_history`, `learning_proposals`) + `strategy` column on `decision_journal`
- **Tests**: 26 new tests covering ParameterStore CRUD/rollback/history, Kelly formula edge cases, SignalEnsemble Sharpe weighting, and ContinuousRegimeDetector probabilities

### Changed

- `services/technical_analysis.py`: `analyze_pair()` and `multi_timeframe_analysis()` accept optional `params` dict to read indicator periods, thresholds, and signal weights from ParameterStore instead of hardcoded constants
- `services/mean_reversion_strategy.py`: constructor accepts `param_store`, all entry thresholds (RSI, BB%B, volume ratio) read from store with fallback to compiled defaults
- `services/grid_strategy.py`: constructor accepts `param_store`, grid spacing/levels read from store
- `services/risk_manager.py`: `set_param_store()` setter for late injection, `update_strategy_stats()` for Kelly-based sizing, hardcoded R:R minimum and fee viability threshold read from store
- `services/strategy_engine.py`: constructor accepts `param_store`, volatility threshold read from store, new `select_strategy_v2()` returns `(strategy, allocation, regime_probs)` tuple
- `services/trade_journal.py`: `record_decision()` accepts `strategy` parameter, new `get_per_strategy_stats()` method for Kelly sizing
- `bot/orchestrator.py`: creates ParameterStore, KellySizer, SignalEnsemble, LearningAgentOrchestrator; passes param snapshot to technical analysis; runs learning agents in daily reset loop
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

[0.4.0]: https://github.com/eternal-roman/GodzillaBot/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/eternal-roman/GodzillaBot/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/eternal-roman/GodzillaBot/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/eternal-roman/GodzillaBot/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/eternal-roman/GodzillaBot/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/eternal-roman/GodzillaBot/releases/tag/v0.1.0
