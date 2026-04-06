# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[0.2.1]: https://github.com/eternal-roman/GodzillaBot/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/eternal-roman/GodzillaBot/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/eternal-roman/GodzillaBot/releases/tag/v0.1.0
