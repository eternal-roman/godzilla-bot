# Changelog

All notable changes to this project are documented in this file.

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).  
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Git history was reset to a single clean root at **v0.5.2**.

---

## [0.5.5] - 2026-07-10

### Fixed
- Headless dry-run no longer requires Kraken keys (public market data only; live still requires keys)
- Backtest with fewer than 210 bars fails with a clear error instead of empty “completed” results
- Config PUT unwraps accidental `{ "config": … }` wrappers and rejects bodies without `trading`
- Config UI reports restart required (no longer “saved and applied”)
- Emergency / admin halt no longer kills orchestrator loops — prices keep updating; resume still requires process restart
- Portfolio peak seeds to 0 when balances unavailable (no-key dry-run)
- Immediate + halted-cycle price publish so market ticker is not stuck empty
- Book checksum mismatches logged at debug (less Logs-page spam)

### Added
- Agent-only demo seed (`GODZILLABOT_AGENT_DEMO=1`) + `scripts/agent_ui_eval.py` for automated UI/API probes (not a user product mode)
- UI empty-state copy (portfolio, journal, prices, halt status)
- Backtest UI enforces minimum bars (210)

### Changed
- README: dry-run without keys documented

---

## [0.5.4] - 2026-07-10

### Fixed
- SQLite startup on pre-v0.5 databases: `venue_trade_id` index after column migrations
- Length-safe constant-time auth token compares

### Security
- Headless admin refuses non-loopback binds
- Dashboard CORS includes 127.0.0.1 Vite ports
- Documented public-safe defaults

### Added
- `.env.example`, migration/security tests, README risk disclaimer

---

## [0.5.3] - 2026-07-10

### Fixed
- Static Kraken fee fallback aligned to Spot Crypto tiers effective **2026-07-09**

### Changed
- Docs compacted post-baseline

---

## [0.5.2] - 2026-07-10 — clean baseline

Product state at the history squash.

---

[0.5.5]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.4...v0.5.5
[0.5.4]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/eternal-roman/godzilla-bot/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/eternal-roman/godzilla-bot/releases/tag/v0.5.2
