# GodzillaBot — Codebase Audit Report

**Branch:** `claude/codebase-audit-h2oeQ`
**Date:** 2026-04-04
**Protocol:** Zero-Skip, every file read top-to-bottom, no sampling.

This audit is a READ-ONLY inventory of defects, stubs, wiring issues,
calculation errors, security concerns, and structural problems. It makes
NO code changes — the user requested the report only, then will merge
fixes separately.

Tags: **BUG** (incorrect behavior), **CALC** (math/accounting),
**WIRING** (config/call-site mismatch), **STUB** (incomplete),
**DANGLING** (unused/unreachable), **STRUCTURAL** (design smell),
**SECURITY** (auth/keys/injection), **DOC** (docs contradict code).

---

## 1. File Manifest (47 files, 12,423 lines)

| Path | Lines | Reviewed |
|---|---:|:---:|
| .cursorrules | 116 | ✓ |
| .gitignore | 214 | ✓ |
| CHANGELOG.md | 51 | ✓ |
| README.md | 228 | ✓ |
| config.json | 43 | ✓ |
| pyproject.toml | 120 | ✓ |
| requirements.txt | 12 | ✓ |
| main.py | 185 | ✓ |
| data/.gitkeep | 0 | ✓ |
| godzillabot/__init__.py | 3 | ✓ |
| godzillabot/config.py | 191 | ✓ |
| godzillabot/constants.py | 27 | ✓ |
| godzillabot/logging_setup.py | 59 | ✓ |
| godzillabot/core/__init__.py | 19 | ✓ |
| godzillabot/core/entities.py | 179 | ✓ |
| godzillabot/core/enums.py | 36 | ✓ |
| godzillabot/core/value_objects.py | 318 | ✓ |
| godzillabot/exchange/__init__.py | 3 | ✓ |
| godzillabot/exchange/kraken_adapter.py | 679 | ✓ |
| godzillabot/persistence/__init__.py | 4 | ✓ |
| godzillabot/persistence/database.py | 211 | ✓ |
| godzillabot/persistence/repositories.py | 246 | ✓ |
| godzillabot/services/__init__.py | 1 | ✓ |
| godzillabot/services/ai_decision_engine.py | 743 | ✓ |
| godzillabot/services/backtester.py | 591 | ✓ |
| godzillabot/services/fee_calculator.py | 140 | ✓ |
| godzillabot/services/grid_strategy.py | 615 | ✓ |
| godzillabot/services/market_data_service.py | 246 | ✓ |
| godzillabot/services/mean_reversion_strategy.py | 250 | ✓ |
| godzillabot/services/pair_scanner.py | 483 | ✓ |
| godzillabot/services/portfolio_tracker.py | 239 | ✓ |
| godzillabot/services/position_monitor.py | 409 | ✓ |
| godzillabot/services/risk_manager.py | 450 | ✓ |
| godzillabot/services/sentiment_service.py | 149 | ✓ |
| godzillabot/services/strategy_engine.py | 144 | ✓ |
| godzillabot/services/technical_analysis.py | 1037 | ✓ |
| godzillabot/services/trade_journal.py | 504 | ✓ |
| godzillabot/services/websocket_feed.py | 323 | ✓ |
| godzillabot/bot/__init__.py | 1 | ✓ |
| godzillabot/bot/orchestrator.py | 1092 | ✓ |
| godzillabot/ui/__init__.py | 1 | ✓ |
| godzillabot/ui/console_app.py | 153 | ✓ |
| tests/__init__.py | 0 | ✓ |
| tests/test_core.py | 208 | ✓ |
| tests/test_integration.py | 719 | ✓ |
| tests/test_services.py | 836 | ✓ |
| tests/test_session_context.py | 145 | ✓ |

**Coverage: 47 / 47 files (100%).**

---

## 2. Findings (severity-sorted)

### 🔴 HIGH — Correctness / Money

#### F-01 [BUG/WIRING] Mean-reversion volume gate is dead code
**File:** `godzillabot/services/strategy_engine.py:133`
```python
'volume_ratio': volume.details.get('ratio', 1.0) if volume else 1.0,
```
`compute_volume_analysis()` stores the key as **`'volume_ratio'`**
(`technical_analysis.py:724`), not `'ratio'`. Result: `.get('ratio', 1.0)`
always returns the default `1.0`, so the mean-reversion volume confirmation
gate (`volume_ratio >= 1.2`) never sees real data. Every MR entry evaluates
volume as "exactly 1.0" → the gate either always blocks or always passes
depending on the branch logic; in `mean_reversion_strategy.py` the threshold
is `>= 1.2`, so **every MR BUY is rejected on volume**. Fix: `.get('volume_ratio', 1.0)`.

#### F-02 [WIRING] Confidence threshold from config is ignored
**File:** `godzillabot/services/risk_manager.py:143`
```python
if decision.confidence < 0.6:
```
`config.json` exposes `trading.confidence_threshold` (default 0.65). The
hardcoded `0.6` here bypasses it, so the user-tunable setting is a no-op for
this gate. Sessions gates (lines 124, 132) use `0.80`, also hardcoded;
those are documented constants but should be named.

#### F-03 [BUG] `TradeRepository.get_trade_history_for_asset` mixes quote currencies
**File:** `godzillabot/persistence/repositories.py:55`
```sql
SELECT * FROM trades WHERE pair_base = ? AND status = 'EXECUTED' ...
```
Filters only on `pair_base`. For an account that has traded both `BTC/USD`
and `BTC/EUR`, `get_trade_history_for_asset('BTC')` returns both — then
`PortfolioTracker._calculate_fifo_cost_basis` treats EUR prices as USD and
corrupts cost basis. Fix: require `pair_quote = 'USD'` (or make quote
explicit per call).

#### F-04 [CALC/BUG] Grid counter-order profit attribution is wrong
**File:** `godzillabot/services/grid_strategy.py` (`check_fills`)
Profit for each sell fill is computed assuming the matching buy was the
grid level immediately below. For a fresh grid where the SELL orders are
seeded above `current_price` without any prior buy, the first SELL fills
report a fabricated profit against a buy that never happened. Fix: track
actual buy fills per level and only credit profit when a paired buy exists.

#### F-05 [STRUCTURAL] `GridStrategy._place_counter_order` mutates filled level
**File:** `godzillabot/services/grid_strategy.py`
The filled `GridLevel` is overwritten in place with the counter order's
side/price, losing the original fill record needed for audit and for the
profit pairing fix in F-04.

#### F-06 [BUG] `PositionRepository._row_to_position` drops `closed_at`
**File:** `godzillabot/persistence/repositories.py`
`closed_at` is persisted by `save()` but not restored when rehydrating from
SQL. On restart, any previously closed position loaded via a direct row read
has `closed_at=None` even though `is_closed=True` (via `status`/`realized_pnl`).
Low impact today because queries normally filter `status='OPEN'`, but any
analytics that count closure times will be wrong for loaded rows.

#### F-07 [BUG] `Position.add_to_position` silent no-op on zero-qty add
**File:** `godzillabot/core/entities.py`
When `additional_quantity == 0`, the method leaves `entry_price` untouched
but does not reject the call. Not currently exercised, but a future
partial-fill code path passing zero would silently lose its price signal.

#### F-08 [DOC] README documents 6 risk gates; code has 10
**File:** `README.md` vs `godzillabot/services/risk_manager.py`
The risk_manager implements Gate 0..9 (session, confidence, max positions,
cash reserve, daily loss, drawdown, R:R, fee viability, win-rate scaling,
cooldown). README references "6 risk gates". Users configuring risk from
the README alone will miss half the blockers.

#### F-09 [BUG] `database.py` has no migration for `risk_assessment_json`
**File:** `godzillabot/persistence/database.py`
`decision_journal.risk_assessment_json` is created on fresh DBs via
`CREATE TABLE IF NOT EXISTS`, but an existing DB (pre-column) is never
`ALTER`ed. On upgrade the journal writes fail with `no such column`.
Fix: `ALTER TABLE decision_journal ADD COLUMN risk_assessment_json TEXT`
guarded by `PRAGMA table_info`.

### 🟠 MEDIUM — Hygiene / Latent Hazards

#### F-10 [DOC] Kraken secret env-var name mismatch in error message
**File:** `godzillabot/exchange/kraken_adapter.py` (`_fix_base64_padding`)
Error text says `KRAKEN_API_SECRET`; the code (and README / `console_app.py`)
reads `KRAKEN_SECRET_KEY`. Misleading diagnostic when users hit it.

#### F-11 [WIRING] Default `position_check_interval` disagrees with config.json
**File:** `godzillabot/config.py` default `=10`, `config.json` sets `=60`.
Not a bug (config wins) but the two defaults should be reconciled to avoid
surprising anyone loading a fresh `Settings()` in tests.

#### F-12 [STRUCTURAL] `Price.__sub__` returns `Decimal` instead of `Price`
**File:** `godzillabot/core/value_objects.py`
`__add__`, `__mul__`, `__truediv__` all return `Price`; `__sub__` returns
`Decimal` (to permit negative deltas). This is intentional per the comment
but violates operator symmetry — callers must remember which operators
preserve type. Document at type level or introduce `PriceDelta`.

#### F-13 [STRUCTURAL] `trade_journal.get_today_realized_pnl` uses lexicographic date compare
**File:** `godzillabot/services/trade_journal.py`
Works only because both sides are ISO-8601 strings. Fine today; any format
drift (e.g., trailing `Z` vs `+00:00`) will break ordering. Prefer explicit
`DATE(decided_at) = DATE('now')`.

#### F-14 [CALC] Partial-sell realized-P&L ignores fees
**File:** `godzillabot/bot/orchestrator.py:1002`
```python
realized_pnl = filled_qty * (exec_price - entry)
```
Entry price used is the position's recorded entry (no fee), so the reported
partial-exit P&L is gross. Full-exit path uses `existing_position.realized_pnl`
which also doesn't fee-adjust. Small inaccuracy but drifts over many partials.

#### F-15 [BUG] `orchestrator._log_portfolio` format spec on value object
**File:** `godzillabot/bot/orchestrator.py:1075`
```python
f"{pos.asset}: {pos.quantity:.6f} ..."
```
`pos.quantity` is the float `quantity` on the portfolio position DTO (not the
`Quantity` value object) — verify. If it ever becomes a `Quantity`,
`{:.6f}` will raise `TypeError`. Confirmed safe today via
`PortfolioTracker.get_portfolio_summary`, but fragile.

#### F-16 [STRUCTURAL] `orchestrator._execute_trade` partial-fill directly sets `.quantity`
**File:** `godzillabot/bot/orchestrator.py:982`
```python
existing_position.quantity = Quantity(remaining)
```
Bypasses `Position` invariants (no recompute of avg entry, no closed_at
on zero). Should go through a `Position.reduce(qty)` method.

#### F-17 [BUG] Mean-reversion MR-path early return skips AI fallback
**File:** `godzillabot/bot/orchestrator.py:604`
If MR signals `BUY` but we already hold a position, the function `return`s
before trend-following AI gets a chance to evaluate the existing position
for exit. Probably intentional but not documented — worth a comment or
converting to `pass`/fall-through.

#### F-18 [DANGLING] `KrakenWebSocketFeed._reconnect_loop` calls `self.start` recursively
**File:** `godzillabot/services/websocket_feed.py:308`
`start()` schedules a new reconnect task on failure; `_reconnect_loop`
already is that task. On a persistent failure the loop can race against
itself spawning overlapping reconnect tasks. The guard in
`_schedule_reconnect` (`if done()`) helps but is not atomic — fine today
since asyncio is single-threaded, but fragile.

#### F-19 [SECURITY/STRUCTURAL] `aiohttp.ClientSession` created per-request in SentimentService
**File:** `godzillabot/services/sentiment_service.py`
Each call opens+closes a session (connector pool). Wasteful but not
security-critical. No API key required here so no secret exposure concern.

#### F-20 [BUG] `strategy_engine.select_strategy` returns `cash_preservation` fallback on unknown
**File:** `godzillabot/services/strategy_engine.py:69`
```python
strategy = self.REGIME_STRATEGY_MAP.get(regime, 'cash_preservation')
```
…but `REGIME_STRATEGY_MAP['unknown'] = 'trend_following'`, so truly unknown
regimes (e.g. typo, new regime string added upstream) silently go to cash.
Minor; consider logging the miss.

### 🟡 LOW — Minor / Cleanup

- **F-21** `orchestrator._analyze_and_trade` builds a SimpleNamespace fallback for
  fees (`break_even_pct=Decimal('0.65')`) — magic number.
- **F-22** `ConsoleApplication._shutdown` swallows exchange/database close
  exceptions at `debug` level; worth `warning`.
- **F-23** `test_integration.test_dry_run_cycle` mocks methods
  (`get_balance`, `get_market_data`) that the real orchestrator doesn't call
  at those names — orchestrator uses `MarketDataService.get_balances()` and
  `fetch_prices()`. The test passes only because mocks are generous. This
  means the e2e test isn't actually covering real wiring.
- **F-24** `test_services.test_gate_daily_loss_limit` assumes portfolio peak
  is set implicitly from the `portfolio_value` arg; in practice the peak is
  set externally by the orchestrator. Acceptable for unit test.
- **F-25** `requirements.txt` is unpinned for several transitive deps
  (`aiohttp`, `aiosqlite`); floor pins only. CI reproducibility risk.
- **F-26** `logging_setup.py` does not rotate log files (uses
  `FileHandler` not `RotatingFileHandler`). Long-running live sessions
  can fill disk.
- **F-27** `backtester.py` uses walk-forward with hard-coded window sizes;
  no CLI flag to override — fine for now.

---

## 3. Findings by File (Reconciliation)

| File | Findings | Notes |
|---|---|---|
| `.cursorrules`, `.gitignore`, `CHANGELOG.md`, `pyproject.toml`, `requirements.txt`, `config.json`, `main.py` | clean | F-25 (req pins) |
| `README.md` | F-08 | 6 vs 10 gates |
| `godzillabot/__init__.py`, `core/__init__.py`, `core/enums.py`, `exchange/__init__.py`, `persistence/__init__.py`, `services/__init__.py`, `bot/__init__.py`, `ui/__init__.py`, `tests/__init__.py`, `data/.gitkeep` | clean | — |
| `godzillabot/config.py` | F-11 | default drift |
| `godzillabot/constants.py`, `godzillabot/logging_setup.py` | F-26 | rotation |
| `godzillabot/core/entities.py` | F-07 | — |
| `godzillabot/core/value_objects.py` | F-12 | — |
| `godzillabot/exchange/kraken_adapter.py` | F-10 | — |
| `godzillabot/persistence/database.py` | F-09 | migration |
| `godzillabot/persistence/repositories.py` | F-03, F-06 | — |
| `godzillabot/services/ai_decision_engine.py` | clean | read 2-pass |
| `godzillabot/services/backtester.py` | F-27 | — |
| `godzillabot/services/fee_calculator.py` | clean | — |
| `godzillabot/services/grid_strategy.py` | F-04, F-05 | — |
| `godzillabot/services/market_data_service.py` | clean | — |
| `godzillabot/services/mean_reversion_strategy.py` | clean (see F-01) | volume gate dead due to upstream key |
| `godzillabot/services/pair_scanner.py` | clean | — |
| `godzillabot/services/portfolio_tracker.py` | clean (see F-03) | downstream victim of F-03 |
| `godzillabot/services/position_monitor.py` | clean | — |
| `godzillabot/services/risk_manager.py` | F-02, F-08 | — |
| `godzillabot/services/sentiment_service.py` | F-19 | — |
| `godzillabot/services/strategy_engine.py` | F-01, F-20 | — |
| `godzillabot/services/technical_analysis.py` | clean | 1037 lines read 2-pass |
| `godzillabot/services/trade_journal.py` | F-13 | — |
| `godzillabot/services/websocket_feed.py` | F-18 | — |
| `godzillabot/bot/orchestrator.py` | F-14, F-15, F-16, F-17, F-21 | 3-pass read |
| `godzillabot/ui/console_app.py` | F-22 | — |
| `tests/test_core.py` | clean | — |
| `tests/test_integration.py` | F-23, F-24 | — |
| `tests/test_services.py` | clean | — |
| `tests/test_session_context.py` | clean | — |

Every file in the manifest appears in exactly one row above.

---

## 4. Suggested Fix Order

1. **F-01** (one-line key fix, unblocks MR volume gate).
2. **F-03** (cost-basis corruption if any non-USD quote exists).
3. **F-09** (DB migration — blocks upgrades).
4. **F-02** (wire `confidence_threshold` from config).
5. **F-04 + F-05** (grid profit accounting — requires design).
6. **F-08** (README/docs).
7. Remaining MEDIUM/LOW in any order.

---

*End of report.*
