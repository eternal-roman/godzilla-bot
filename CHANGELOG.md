# Changelog

All notable changes to this project are documented in this file.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).  
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Git history was reset to a single clean root at **v0.5.2**. Entries below that version are the product baseline; entries above it are post-baseline deltas.

---

## [0.5.3] - 2026-07-10

### Fixed
- Static Kraken fee fallback aligned to Spot Crypto tiers effective **2026-07-09** (Tier 1 offline: maker **0.40%** / taker **0.80%**; live TradeVolume still preferred)
- Docs and fixtures that still cited the pre-2026-07 schedule (0.16%/0.26%)

### Changed
- README, CLAUDE.md, `.cursorrules`, SECURITY, frontend/ledger READMEs compacted; marketing and pre-baseline plan dumps removed
- CHANGELOG truncated to baseline divider (pre-0.5.2 narrative not retained)

### Removed
- `docs/plans/`, `docs/superpowers/` (historical remediation plans; product behavior is in code + tests)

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

[0.5.3]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/eternal-roman/godzilla-bot/releases/tag/v0.5.2
