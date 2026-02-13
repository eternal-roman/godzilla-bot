# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[unreleased]: https://github.com/eternal-roman/GodzillaBot/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/eternal-roman/GodzillaBot/releases/tag/v0.1.0
