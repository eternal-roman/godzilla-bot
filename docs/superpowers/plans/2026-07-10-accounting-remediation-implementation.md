# GodzillaBot Accounting Remediation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) or subagent-driven-development. Steps use checkbox syntax. TDD: red → green → verify. No production code without a failing test first for behavior changes.

**Goal:** Close count/P&L discrepancies via dependency-ordered fixes (identity, FIFO path, fees, recon foundation) verified by pytest at every gate; wire toward ledger shadow and kraken-cli fee authority.

**Architecture:** Phase 1 stops bleeding (A-01, A-02, A-07, A-08, A-25/26) without full double-entry cutover. Phase 2 adds `services/accounting/` event + recon + optional ledger shadow. Later phases (grid, lifecycle, SoT cutover) depend on Phase 1–2 green.

**Tech Stack:** Python 3.11+, pytest-asyncio, aiosqlite, CCXT/Kraken adapter, Decimal VO, kraken-cli v0.3.2 fee contract, ledger Python ref (shadow).

**Spec sources:** `docs/plans/2026-07-10-accounting-ledger-remediation-plan.md` (GB-ACCT-PLAN rev 1.1), kraken-cli fee skill.

## Global Constraints

- Branch: `feat/accounting-remediation-phase1` (never implement on main without consent).
- Windows pwsh: no bare Unix pipes; use Select-Object.
- Money domain: prefer Decimal strings; no new float math in FIFO/fee core.
- Fee estimates: TradeVolume when available; fallback table must match kraken-cli starter **0.16% maker / 0.26% taker** (not 0.40% taker).
- Actual fill fee from exchange remains books truth for realized P&L.
- Every task ends with: `pytest <files> -q` green.
- Full suite gate before claiming done: `pytest tests/ -q --tb=line`.

## Dependency DAG (verified-work order)

```
T0 fixtures/ADR notes
  │
  ├─► T1 Fee schedule + volume plumbing ──────────────┐
  │                                                    │
  ├─► T2 Monitor FIFO order (A-02) ──► T3 fail-closed (A-08)
  │                                                    │
  ├─► T4 Venue identity + sync dedupe (A-01) ─────────┤
  │                                                    │
  └─► T5 fee_currency column (A-07) ──────────────────┤
                                                       ▼
                                              T6 accounting package
                                                       │
                                              T7 recon structured
                                                       │
                                              T8 full suite + snapshot script
                                                       │
                                              [STOP for merge] Phase 2b ledger shadow optional next PR
```

**Why this order:** Fees and FIFO bugs are independent of schema; identity/schema before sync changes; accounting package needs stable FIFO API (`exclude_trade_id`); recon needs balances+positions only.

## File map

| Path | Role |
|---|---|
| `services/fee_calculator.py` | Correct tiers; optional live rates |
| `exchange/kraken_adapter.py` | `fetch_trade_volume()` |
| `services/portfolio_tracker.py` | exclude_trade_id; fail-closed oversell |
| `services/position_monitor.py` | FIFO before save |
| `core/entities.py` | fee_currency, venue ids on Trade |
| `persistence/database.py` | migrations for columns |
| `persistence/repositories.py` | save/load new fields; upsert by venue id |
| `bot/orchestrator.py` | sync dedupe; store venue ids; volume cache |
| `services/accounting/__init__.py` | package |
| `services/accounting/events.py` | FillEvent dataclass |
| `services/accounting/recon.py` | ReconReport |
| `scripts/accounting_snapshot.py` | Phase 0 snapshot |
| `tests/test_accounting_*.py` | evidence suite |
| `tests/fixtures/accounting/trade_volume_starter.json` | pinned volume fixture |

---

### Task 1: Fee schedule authority (A-25 / A-26)

**Files:**
- Modify: `services/fee_calculator.py`
- Modify: `exchange/kraken_adapter.py`
- Create: `tests/fixtures/accounting/trade_volume_starter.json`
- Create: `tests/test_accounting_fees.py`
- Modify: `tests/test_services.py` (tier assertions)

**Interfaces:**
- Produces: `get_fee_rates(volume)` with starter maker=`0.0016`, taker=`0.0026`
- Produces: `KrakenExchangeAdapter.fetch_trade_volume() -> dict` with `volume` Decimal-able
- Produces: `FeeRates` unchanged shape

- [ ] **Step 1: Failing test** — assert starter taker is 0.0026 not 0.0040; assert live volume changes tier when volume high
- [ ] **Step 2: Run red**
- [ ] **Step 3: Update KRAKEN_FEE_TIERS + fetch_trade_volume + wire volume into calculate_fees call sites where portfolio risk runs**
- [ ] **Step 4: Green + existing fee tests updated**
- [ ] **Step 5: Commit** `fix(fees): align Kraken starter tiers with TradeVolume/kraken-cli`

**Verify:** `pytest tests/test_accounting_fees.py tests/test_services.py -q`

---

### Task 2: Monitor FIFO before save (A-02)

**Files:**
- Modify: `services/position_monitor.py` `_execute_exit`
- Create: `tests/test_accounting_monitor_fifo.py`

**Interfaces:**
- Consumes: `PortfolioTracker.calculate_fifo_realized_pnl(..., exclude_trade_ids=...)` (Task 3 may add param; interim: compute **before** save so current sell not in history)

- [ ] **Step 1: Test** simulate trade history + sell save order bug expectation (document correct PnL)
- [ ] **Step 2: Move FIFO compute before `write_transaction` save**
- [ ] **Step 3: Green**
- [ ] **Step 4: Commit** `fix(monitor): compute FIFO realized before persisting sell`

**Verify:** `pytest tests/test_accounting_monitor_fifo.py tests/test_fifo_cost_basis.py -q`

---

### Task 3: FIFO fail-closed + exclude_trade_ids (A-08)

**Files:**
- Modify: `services/portfolio_tracker.py`
- Modify: `tests/test_fifo_cost_basis.py`

**Interfaces:**
- Produces: `calculate_fifo_realized_pnl(..., exclude_trade_ids: Optional[Set[str]]=None) -> dict` with keys `pnl_usd`, `pnl_pct`, `qty_costed`, `under_relieved: bool`

- [ ] **Step 1: Tests** oversell sets under_relieved True and pnl not phantom; exclude_trade_ids ignores listed sells
- [ ] **Step 2: Implement**
- [ ] **Step 3: Green**
- [ ] **Step 4: Commit**

**Verify:** `pytest tests/test_fifo_cost_basis.py -q`

---

### Task 4: Venue trade identity (A-01)

**Files:**
- Modify: `core/entities.py` Trade fields
- Modify: `persistence/database.py` migrations
- Modify: `persistence/repositories.py`
- Modify: `bot/orchestrator.py` sync + execute
- Create: `tests/test_accounting_identity.py`

**Interfaces:**
- Produces: `Trade.venue_trade_id`, `Trade.venue_order_id`, `Trade.client_order_id` optional str
- Produces: `TradeRepository.get_by_venue_trade_id(venue, id)`
- Sync uses `kraken_{id}` only if not present; bot execute stores exchange order id when available

- [ ] **Step 1: Tests** double import does not double lots
- [ ] **Step 2: Migration + repo + sync + execute id preference**
- [ ] **Step 3: Green**
- [ ] **Step 4: Commit**

**Verify:** `pytest tests/test_accounting_identity.py -q`

---

### Task 5: Fee currency (A-07)

**Files:**
- Modify: `core/entities.py`, `database.py`, `repositories.py`, orchestrator/monitor fee set
- Create: `tests/test_accounting_fee_currency.py`

- [ ] **Step 1: Persist fee_currency; default quote; base fee conversion helper**
- [ ] **Step 2: Tests**
- [ ] **Step 3: Commit**

---

### Task 6: Accounting package foundation

**Files:**
- Create: `services/accounting/__init__.py`, `events.py`, `recon.py`
- Create: `tests/test_accounting_events.py`

**Interfaces:**
- `FillEvent(venue, venue_trade_id, base, quote, side, qty, price, fee, fee_currency, ts)`
- `from_trade_dict` / `from_trade_entity`
- `recon_positions(db_qty, exchange_qty, tolerance=0.05) -> ReconFinding`

---

### Task 7: Recon report + snapshot script

**Files:**
- Create: `scripts/accounting_snapshot.py`
- Wire structured log in orchestrator recon (optional enhance)

---

### Task 8: Full suite gate

- [ ] `pytest tests/ -q --tb=line`
- [ ] Fix regressions
- [ ] Summary evidence in PR notes

---

## Out of scope this branch (follow-on PRs)

- Full Python ledger vendor + shadow apply on every fill (Phase 2b)
- Grid fills into trades stream (Phase 5)
- Order lifecycle outbox + exchange SL/TP (Phase 6)
- Dashboard books-vs-exchange panel

These remain specified in GB-ACCT-PLAN; this PR is the **dependency foundation**.

---

## Plan review iteration 1 (gaps fixed)

| Gap found | Fix in plan |
|---|---|
| Fee test would break `test_services` hardcoding 0.0025/0.0040 | Task 1 updates those tests |
| A-02 needs exclude_ids only if save-before remains | Prefer reorder save (simpler); exclude_ids still in T3 for monitor safety |
| Migration missing for existing DBs | Task 4/5 require `_apply_migrations` ALTER |
| Ledger shadow too large for one PR | Explicit out-of-scope; foundation only |
| cl_ord_id on CCXT may need params | Store when order response has id; cl_ord_id best-effort |

## Plan review iteration 2 (gaps fixed)

| Gap found | Fix in plan |
|---|---|
| Orchestrator fee still uses volume 0 | T1 must thread volume into risk/fee path or cache on adapter |
| Sync + bot UUID still double without execute using exchange trade id | Prefer `order['id']` as trade id when unique, keep client uuid in client_order_id |
| Holding cap still wrong for deposits | T6/T7 recon only flags; deposit import deferred to next PR |
| No pytest for migration | Identity test uses temp DB initialize() |

## Execution mode

**Inline executing-plans** (user: implement E2E without stopping). Checkpoints: after each Task green.

---

## Success criteria (this PR)

1. Starter fees match kraken-cli skill rates.
2. Monitor exit PnL matches pre-save FIFO (A-02 fixed).
3. Oversell does not invent basis (A-08).
4. Re-import of same venue trade id does not duplicate (A-01).
5. fee_currency persisted.
6. Full existing test suite green + new accounting tests.

---

## Execution log (2026-07-10)

| Task | Status | Evidence |
|---|---|---|
| Plan + 2 reviews | Done | This file + GB-ACCT-PLAN |
| T1 Fees | Done | `test_accounting_fees.py` + updated `TestFeeCalculator` |
| T2 Monitor FIFO | Done | `test_accounting_monitor_fifo.py`; position_monitor reorder |
| T3 Fail-closed | Done | `test_oversell_under_relieved` |
| T4 Identity | Done | `test_accounting_identity.py` |
| T5 Fee currency | Done | identity test + entity/repo |
| T6 Accounting pkg | Done | events + recon modules |
| T7 Snapshot/recon | Done | script + orchestrator build_report |
| T8 Full suite | **PASS** | `pytest tests/ -q` 100% green |
| Commit | `50bc578` on `feat/accounting-remediation-phase1` |

**Not in this PR (next):** ~~Python ledger shadow~~ **DONE** · ~~grid→trades~~ **DONE** · ~~lifecycle foundation~~ **DONE** · ~~TradeVolume on startup~~ **DONE**. Remaining: Phase 3 SoT cutover (dashboard/portfolio from shadow lots), deposit/ledger import, exchange-side SL/TP, continuous TradeVolume refresh mid-session.

### Phase 2–6 execution (continued)

| Item | Status |
|---|---|
| Vendor `third_party/ledger` | Done |
| `ShadowLedger` multi-asset | Done + tests |
| Wire execute/monitor/sync | Done |
| TradeVolume on startup | Done |
| Grid → trades + shadow | Done |
| order_lifecycle table | Done + tests |
| Full pytest | Green |
