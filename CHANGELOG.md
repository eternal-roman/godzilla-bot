# Changelog

All notable changes to this project are documented in this file.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).  
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Git history was reset to a single clean root at **v0.5.2**. Entries at/above that version are the product line after the baseline.

---

## [0.5.4] - 2026-07-10

### Fixed
- SQLite startup on pre-v0.5 databases: `venue_trade_id` index created only after column migrations (was fatal: `no such column: venue_trade_id`)
- Auth token compares: length-safe constant-time equality (`security.tokens_equal`) so mismatched lengths do not raise

### Security
- Headless admin server refuses non-loopback binds (loopback only)
- Dashboard CORS origins include `127.0.0.1` Vite ports
- Documented public-safe defaults (dry-run, loopback, optional dashboard token)

### Added
- `.env.example` for operator onboarding
- `tests/test_db_migrations.py`, `tests/test_security.py`
- README financial-risk disclaimer

### Changed
- `SECURITY.md` expanded for public operators
- Package metadata author field cleaned for public listing

---

## [0.5.3] - 2026-07-10

### Fixed
- Static Kraken fee fallback aligned to Spot Crypto tiers effective **2026-07-09** (Tier 1 offline: maker **0.40%** / taker **0.80%**; live TradeVolume still preferred)
- Docs and fixtures that still cited the pre-2026-07 schedule (0.16%/0.26%)

### Changed
- README, CLAUDE.md, `.cursorrules`, SECURITY, frontend/ledger READMEs compacted
- CHANGELOG truncated to baseline divider

### Removed
- `docs/plans/`, `docs/superpowers/` historical remediation plans

---

## [0.5.2] - 2026-07-10 — clean baseline

Product state at the history squash (single signed root commit).

### Included
- Dual-speed orchestrator; regime strategies (trend / grid / mean reversion / cash)
- Risk gates 0–9; app-level stops and permanent drawdown circuit breaker
- Shadow ledger via root `ledger/` + fee-inclusive lot basis; grid fills → `trades` + shadow
- Live TradeVolume fee refresh with static volume fallback
- FastAPI dashboard + React 19 SPA; headless admin halt
- Accounting integrity tests; CI (Python 3.11/3.12 + frontend build); Dependabot

### Known limits (still true)
- AI does not choose regime; app-level SL only; orphan open orders logged not cancelled
- Backtest ≠ live AI / full book; Kraken spot only

---

[0.5.4]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/eternal-roman/godzilla-bot/releases/tag/v0.5.2
