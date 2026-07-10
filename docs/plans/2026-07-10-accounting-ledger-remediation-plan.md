# GodzillaBot Accounting Remediation + Ledger Integration Plan

| Field | Value |
|---|---|
| **Document ID** | `GB-ACCT-PLAN-2026-07-10` |
| **Date** | 2026-07-10 (rev 1.1 — kraken-cli integration) |
| **Status** | REFERENCE — do not implement until Phase 0 ADR approved |
| **Repos** | `C:\Users\elamj\Dev\godzilla-bot` (target) · `C:\Users\elamj\Dev\ledger` (kernel) · `C:\Users\elamj\Dev\kraken-cli` (**venue API + fee authority**, v0.3.2) |
| **Prior art** | `AUDIT_REPORT.md` (2026-04-04); CLAUDE.md Known Limitations; CHANGELOG v0.2–v0.4 fixes |
| **Venue reference** | kraken-cli `v0.3.2` (`aa32814` tip); skills under `kraken-cli/skills/`; tool catalog `agents/tool-catalog.json` |
| **Commit policy** | Save as local reference only unless owner explicitly commits |

---

## 0. How a future agent reconnects (tethers)

Read **in this order** before coding:

1. **This plan** (full map of defects + phases).
2. **`CLAUDE.md` → Known Limitations** (grid isolation, recon log-only, SL app-level).
3. **`AUDIT_REPORT.md`** (historical F-01…F-27; many code fixes landed; *structural* gaps remain).
4. **Accounting call graph (evidence anchors):**
   - `services/portfolio_tracker.py` — FIFO cost basis + realized P&L (float dicts).
   - `bot/orchestrator.py` — `_execute_trade`, `_sync_exchange_trade_history`, `_reconcile_positions_with_exchange`.
   - `services/position_monitor.py` — `_execute_exit` (SL/TP path; **save-then-FIFO order bug**).
   - `persistence/repositories.py` — trades/positions persistence; fee as bare float.
   - `core/entities.py` — `Position` WAC vs FIFO duality; `Trade.fee_cost: float`.
   - `services/grid_strategy.py` — parallel P&L via `grid_orders` / `total_profit_usd`.
   - `constants.py` — `USD_EQUIVALENTS`, cash sum.
5. **Ledger kernel (what can close the gap):**
   - TS product: `C:\Users\elamj\Dev\ledger\src\trading\postings.ts`, `src\portfolio\lots.ts`, `src\portfolio\pnl.ts`, `examples\crypto-cex.ts`.
   - Python ref: `reference-implementations\python\ledger\` (`money.py`, `trading.py`, `lots.py`, `ledger.py`, `verify.py`).
   - Protocol: `docs/CORE-PROTOCOL.md`, `AGENTS.md` (no floats for amounts; `validateEntry` + `Ledger.apply`).
6. **Kraken venue surface (latest integration authority — non-negotiable):**
   - Repo: `C:\Users\elamj\Dev\kraken-cli` @ **v0.3.2**.
   - Read **§14** of this plan fully before changing fees, order placement, history sync, or recon.
   - Skills: `kraken-fee-optimization`, `recipe-fee-tier-progress`, `kraken-spot-execution`, `kraken-order-types`, `kraken-portfolio-intel`, `kraken-tax-export`, `kraken-funding-ops`, `kraken-grid-trading`, `kraken-stop-take-profit`, `kraken-ws-streaming`.
   - Commands of record: `kraken volume`, `trades-history --ledgers`, `ledgers`, `balance` / `extended-balance` / `trade-balance`, `order *` (incl. `cl_ord_id`, `oflags`, conditional SL/TP), `export-report`.
7. **Evidence rule:** every claim of “fixed” requires a failing test that now passes *and* a numeric fixture comparing GodzillaBot output to ledger `audit_hash` / trial balance. Fee-tier numbers must match **live `TradeVolume` / `kraken volume`** or a pinned snapshot from kraken-cli fixtures — never stale hardcoded schedules alone. No prose-only verification.

**Session resume phrase for agents:**

> Load `GB-ACCT-PLAN-2026-07-10` (incl. §14 kraken-cli). Inventory open findings in §2. Venue fees/orders/history must track `C:\Users\elamj\Dev\kraken-cli` v0.3.2+. Execute only the assigned phase WBS item. Prove with tests named in §6. Do not invent new money math outside FIFO/ledger primitives.

---

## 1. Executive diagnosis (why counts never fully close)

GodzillaBot does **not** have a ledger. It has **several overlapping cash/position/P&L calculators** that read the same exchange and SQLite data through different rules:

| Surface | What it tracks | Arithmetic | Source of truth claim |
|---|---|---|---|
| Exchange (Kraken) | Balances, fills, fees | Venue truth | Real money |
| `trades` table | Fills (bot UUID + `kraken_*` imports) | Float REAL columns | FIFO history |
| `positions` table | Open/closed lots (one row per asset key) | WAC entry_price | Risk/SL/TP |
| `PortfolioTracker` | Unrealized / realized FIFO | Float FIFO walk | Dashboard P&L |
| `decision_journal` | Decision outcomes | Float pnl_usd | Learning / daily risk |
| `grid_orders` | Grid fills & profit | Float, isolated | Grid only |
| Cash | `get_cash_balance` sum of USD/USDC/USDT | Float | Portfolio total |

**Root structural failure modes (not “one bug”):**

1. **No double-entry invariant** — nothing ever asserts `debits == credits` or cash + custody = equity + P&L.
2. **Dual cost basis** — entity WAC (`Position.entry_price` / `close()`) vs reporting FIFO (`PortfolioTracker`). Different numbers for the same position are *expected* unless one is demoted to non-accounting use only.
3. **Identity fracture on fills** — live bot writes `TradeId.generate()` (UUID); history sync writes `kraken_{exchange_id}`. Same economic fill can appear **twice** → FIFO lot inflation.
4. **Ordering bug on monitor exits** — `position_monitor` **saves the sell then computes FIFO**, so the sell is counted as “prior sold” and lot relief undercosts (phantom profit). Orchestrator path does FIFO **before** save (correct). Split brain by exit path.
5. **Reconciliation is observational** — logs CRITICAL; does not adjust lots, cash, or cancel orphans.
6. **Grid is a second ledger** — profits never hit `trades`/`positions`/FIFO.
7. **Transfers/withdrawals are manual SQL folklore** (README) with holding-cap heuristics that *trim newest lots* when exchange qty < FIFO remainder — not true transfer accounting.
8. **Float at the money boundary** — domain `Decimal` VOs are cast to `float` for SQLite and most P&L; silent precision drift under repeated partials.
9. **Fee currency incomplete** — adapter sometimes has `fee.currency`; entity stores only `fee_cost` float assumed quote.

Until (1)–(4) are closed, “count discrepancies” will recur under normal multi-path trading even if individual unit tests pass.

---

## 2. Complete defect inventory (accounting-relevant)

Severity: **P0** blocks trustworthy balances · **P1** systematic P&L bias · **P2** edge/ops · **P3** hygiene.

### 2.1 P0 — Correctness killers

| ID | Title | Evidence | Failure mode |
|---|---|---|---|
| **A-01** | Dual trade identity (UUID vs `kraken_*`) | `orchestrator._execute_trade` uses `TradeId.generate()`; `_sync_exchange_trade_history` inserts `kraken_{id}` without linking to bot trade | Double lots → wrong FIFO qty/cost |
| **A-02** | Monitor exit: save-before-FIFO | `position_monitor._execute_exit` lines ~390–404: save sell, then `calculate_fifo_realized_pnl` | Current sell included in `total_previously_sold` → basis ~0 or wrong → inflated P&L / journal / risk |
| **A-03** | No authoritative cash book | Cash only from live `get_balances()` | Cannot detect fee/drift vs trades; restart + partial API = silent jump |
| **A-04** | Recon log-only | `_reconcile_positions_with_exchange` | DB qty > exchange never auto-healed; operators see CRITICAL forever |
| **A-05** | Grid excluded from portfolio FIFO | CLAUDE.md Known Limitations; `grid_orders` separate | Portfolio P&L ≠ economic bot P&L |

### 2.2 P1 — Systematic bias / split brain

| ID | Title | Evidence | Failure mode |
|---|---|---|---|
| **A-06** | WAC vs FIFO dual truth | `Position.close` / `add_to_position` WAC; portfolio FIFO; comments admit split | Dashboard vs position entity vs journal disagree |
| **A-07** | Fee currency not persisted | `Trade.fee_cost: float`; fee currency dropped after adapter | Base-fee or multi-ccy fee misstated as quote USD |
| **A-08** | FIFO realized silent under-relief | `calculate_fifo_realized_pnl` if `qty_costed < sell_qty` still uses full proceeds | Oversell / missing buys → phantom gain |
| **A-09** | Holding-cap trim ≠ transfer accounting | portfolio_tracker cap newest-first | Withdrawal without transfer row invents remaining basis |
| **A-10** | Stablecoin 1:1 hardcode | `constants.USD_EQUIVALENTS` | Depeg / EUR quotes mixed only partially guarded |
| **A-11** | Full-exit 99% threshold | `is_full_exit = filled_qty >= sell_qty * 0.99` | Dust open or premature close |
| **A-12** | Journal outcome coupling | Outcomes from monitor/orchestrator floats; WIN if `pnl_usd >= 0` | Zero/fee edge cases; daily risk from incomplete outcomes |
| **A-13** | Crash between order submit and DB write | CLAUDE.md | Orphan exchange fill without local trade (inverse of A-01) |
| **A-25** | **Stale static fee schedule vs venue** | GodzillaBot `fee_calculator.py` tier-0 **maker 0.25% / taker 0.40%**; kraken-cli fee skill documents starter **maker 0.16% / taker 0.26%**; bot rarely/never feeds live `volume_30d` | Risk Gate 7 + estimates systematically wrong; viability gates mis-fire |
| **A-26** | **No live TradeVolume / fee tier refresh** | No `TradeVolume` call path; `volume_30d_usd` defaults to `0` | Always assumes poorest tier even if account is higher |
| **A-27** | **No Kraken Ledgers stream for recon** | Sync uses trade history only; kraken-cli exposes `ledgers` (trade/deposit/withdrawal/staking/fee) | Deposits, staking, fee-only ledger lines invisible → holding-cap heuristics forever |
| **A-28** | **No `cl_ord_id` / client order identity** | Bot UUID ≠ exchange order id; kraken-cli supports `--cl-ord-id` + amend by client id | Weak link for A-01 lifecycle; hard to match fills to intents |
| **A-29** | **Fee currency oflags unused** | kraken-cli `oflags fciq\|fcib`; bot does not control fee debit currency | Unpredictable fee asset; A-07 worse under default “fee in received currency” |
| **A-30** | **App-only SL/TP vs exchange order types** | Bot polls SL; kraken-cli has stop-loss, take-profit, trailing-stop, brackets, `ws executions` | Gap fills; orphan exchange stops if later adopted without accounting |

### 2.3 P2 — Ops / recovery

| ID | Title | Notes |
|---|---|---|
| **A-14** | Orphan open orders log-only | `_reconcile_open_orders` no cancel/claim policy |
| **A-15** | Manual transfer SQL | README recipe; no first-class API/command |
| **A-16** | Position archive key `asset#closed@ts` | Unique asset constraint forces archive hack; analytics must filter |
| **A-17** | Partial BUY fills | Logged; position sized to fill OK; risk may still assume full intent |
| **A-18** | Fee estimate fallback | Schedule estimate when exchange fee missing |
| **A-19** | Implicit quote trades fee=0 | `get_implicit_quote_trades` |
| **A-20** | Backtest ≠ live accounting | Separate fee/grid paths; not used for live recon |
| **A-31** | **Earn / staked / extended balances** | kraken-cli `extended-balance`, earn skills; bot skips `.staked` etc. for trading but recon may under/over-count | Portfolio NAV incomplete if staking used |
| **A-32** | **No export/audit harness from venue** | kraken-cli `export-report` trades/ledgers; tax-export skill | Hard to independent-verify bot books vs Kraken CSV |
| **A-33** | **Paper fee model drift** | kraken-cli paper uses **0.26% taker** on fills; bot dry-run / backtest use static schedule | Paper/live/estimate three-way mismatch |
| **A-34** | **Batch / amend / cancel-after unused** | kraken-cli grid skill uses batch + cancel-after; bot grid may place one-by-one | Rate limits + orphan risk under grid scale |

### 2.4 P3 — Precision / architecture debt

| ID | Title | Notes |
|---|---|---|
| **A-21** | Float persistence | `float(trade.quantity.value)` etc. |
| **A-22** | PortfolioSummary all float DTOs | UI-facing; OK if domain exact |
| **A-23** | No `audit_hash` / trial balance | Cannot prove replay identity |
| **A-24** | Historical audit F-* residual | F-01–F-27 largely fixed in code; keep AUDIT_REPORT as history only — do not re-fix closed items without re-proof |

### 2.5 Explicit non-goals (out of scope for *accounting* close)

- Making AI strategy smarter; SL exchange-side orders; multi-exchange arb.
- Tax form generation (lots *enable* it later).
- Replacing Kraken adapter wholesale.

---

## 3. Target architecture (trustable accounting)

### 3.1 Single economic event stream

Every economic fact becomes one **immutable FillEvent** (or Deposit/Withdrawal/Transfer/Adjustment), then:

```
Exchange event  →  Normalize  →  Dedupe by venue_trade_id  →  Post journal  →  Derive views
                                      │                            │
                                      ▼                            ▼
                               trades_v2 (idempotent)        Ledger (double-entry)
                                      │                            │
                                      ▼                            ▼
                               Position views (lots)         Portfolio NAV / P&L
```

**Rule:** Derived state (open lots, unrealized, daily P&L, risk counters) is **recomputable** from the journal. SQLite `positions` becomes a cache or is eliminated for money fields.

### 3.2 Account chart (Kraken venue)

| Account | Role |
|---|---|
| `CASH:KRAKEN:USD` (and USDC/USDT as separate or mapped with explicit peg policy) | Quote cash |
| `CUST:KRAKEN:{ASSET}` | Custody of base |
| `CLR:KRAKEN:{ASSET\|QUOTE}` | Intra-fill clearing (kernel cross-currency pattern) |
| `FEE:TRADE:KRAKEN` | Fee expense |
| `FUNDING:OWNER` | Deposits / withdrawals equity |
| `PNL:REALIZED` | Optional explicit realize entries or derived from lot relief |
| `ADJ:RECON` | Controlled adjustments with dual approval / logged reason |

### 3.3 Identity & idempotency

| Field | Spec |
|---|---|
| `venue` | `KRAKEN` |
| `venue_trade_id` | Exchange trade id (unique) |
| `venue_order_id` | Order id (nullable) |
| `client_trade_id` | Local UUID (nullable, links pre-sync) |
| Dedupe key | `(venue, venue_trade_id)` hard unique |
| Import rule | Sync **updates** missing fields; never second lot for same venue id |
| Bot execute rule | Prefer store **exchange fill id** when available; else pending row upgraded on sync |

### 3.4 Dual-write vs cutover

**Recommended:** Phase A — **shadow ledger** (ledger posts in parallel; compare; never gate trading). Phase B — **ledger is source of truth** for P&L/lots; positions table reduced. Phase C — grid and transfers on same stream.

### 3.5 Failure & recovery semantics

| Event | Required behavior |
|---|---|
| Fill without DB | Startup sync imports by venue id; posts ledger |
| DB without exchange qty | Recon opens investigation; optional ADJ after policy; never silent trim without flag |
| Partial fill | Multiple fill events same order_id; lot qty sum |
| Fee in base | Convert via explicit fill price to quote **or** multi-leg fee entry; never sum mismatched currencies |
| Grid fill | Same FillEvent pipeline as trend/MR |

---

## 4. What Ledger solves vs what it does not

### 4.1 Can close (high leverage)

| Gap | Ledger mechanism | GodzillaBot use |
|---|---|---|
| Float money math | `Money.from` / `Money.from_` rejects floats; exact Decimal | All notional, fees, basis |
| Unbalanced invent-math | `validateEntry` + `Ledger.apply` | Every fill → balanced entries |
| Lot / FIFO single truth | `fillToEntries` / `reconcile_buy_fill` + `reliefFor` / `lots.relief_for` + tags in `audit_hash` | Replace PortfolioTracker float FIFO |
| Realized / unrealized | `realizedPnL`, `unrealizedPnL`, `valuePortfolio` | Dashboard + journal outcomes |
| Deposits / funding | `depositToEntry` | Transfer-in cost basis |
| Replay proof | `audit_hash`, `verifyFundamentalEquation`, `run_trace` | CI golden fixtures |
| Fee as first-class | Fee expense line on quote leg | Persist fee currency + amount |
| Separation of views | Ledger immutable; projections pure | Risk/journal become consumers |

**Python path for in-process bot:** use `ledger` package under  
`C:\Users\elamj\Dev\ledger\reference-implementations\python\ledger\`  
(or vendored copy / eventual PyPI). Mirrors TS; keeps bot in Python.

**Optional TS sidecar:** post events to MCP/node process — higher ops cost; only if you need production TS kernel hash parity immediately.

### 4.2 Does **not** solve alone (still need product work)

| Gap | Still required in GodzillaBot |
|---|---|
| A-01 identity | Venue trade id schema + dedupe |
| A-02 monitor order | Fix call order / compute from ledger after post of **this** fill only |
| A-04 recon | Policy engine: detect, alert, optional ADJ entries |
| A-05 grid | Wire grid fills into same post path |
| A-13 crash window | Outbox / order lifecycle states (PENDING→ACK→FILLED) |
| Exchange truth | Always fetch balances/trades; ledger is **internal books** |
| Peg policy | Explicit USDC=USD assumption recorded as policy citation |
| Human transfers | UI/CLI to post deposit/withdrawal with basis |
| Strategy quality | Unrelated |

### 4.3 Concise “how to use Ledger here”

```
For each normalized fill F:
  1. Money qty, price, fee from strings (never float intermediates).
  2. entries = reconcile_buy_fill(...) or reconcile_sell_fill(...)  # or fillToEntries TS
  3. for e in entries: validate_entry(e); ledger = ledger.apply(e).ledger
  4. assert ledger.verify_fundamental_equation()
  5. lots = relief_for(ledger, asset, method="FIFO")
  6. realized / open_lots / NAV from lots + cited mark price
  7. Persist: venue_trade_id, entry ids, audit_hash checkpoint
```

**Display layer may float;** domain and journal must not.

**Minimal integration surface in bot:**

| New module | Responsibility |
|---|---|
| `services/accounting/events.py` | Normalize CCXT/Kraken → FillEvent |
| `services/accounting/ledger_bridge.py` | Post fills; hold `Ledger` snapshot or event-sourced rebuild |
| `services/accounting/recon.py` | Exchange balances vs ledger custody/cash |
| `services/accounting/projections.py` | PortfolioSummary from lots (replace float FIFO) |
| Tests under `tests/accounting/` | Golden sequences + audit_hash |

Deprecate (after shadow parity): `_calculate_fifo_cost_basis` float engine as SoT (keep as comparator during shadow).

### 4.4 Honest fitness statement

> **Yes — Ledger can close the *math, lot, fee, and proof* gaps** that made discrepancies unprovable.  
> **No — Ledger alone does not close *operational* gaps** (id dedupe, grid wiring, recon policy, crash/outbox).  
> Together, they form a trustable product; either alone leaves residual count errors.

---

## 5. Full remediation plan (phases)

### Phase 0 — Freeze truth (1–3 days)

**Goals:** Reproduce discrepancies with evidence; no behavior change except logging/fixtures.

1. Export anonymized fixtures from real `data/godzillabot.db` (trades, positions, grid_orders).
2. Script `scripts/accounting_snapshot.py`:
   - Exchange balances (mocked in CI; live optional).
   - DB open qty by asset.
   - FIFO remainder qty/cost (current tracker).
   - Sum journal realized.
   - Grid total_profit_usd.
   - Diff matrix printed.
3. **Venue baseline from kraken-cli (required):**
   - Pin/document kraken-cli version (`0.3.2+`).
   - Capture (live or recorded JSON): `kraken volume -o json`, sample `trades-history --ledgers`, `ledgers --type deposit|withdrawal|staking|trade`, `balance` + `extended-balance`.
   - Diff static `fee_calculator.KRAKEN_FEE_TIERS` vs live `fees` / `fees_maker` arrays (document **A-25**).
4. Golden failing tests documenting A-01 (duplicate UUID+kraken), A-02 (save-before-FIFO), A-25 (tier-0 rate mismatch vs pinned venue snapshot).
5. ADR: “Ledger Python ref is SoT for lots/P&L; **Kraken (via kraken-cli-shaped APIs) is SoT for custody, fills, fees, and ledgers**; recon bridges them. Fee estimates must refresh from TradeVolume.”

**Exit:** Diff matrix + 3+ red tests that capture known bugs + fee-schedule delta note.

### Phase 1 — Stop the bleeding (P0 code fixes, no full ledger yet) (3–7 days)

| Work item | Fix |
|---|---|
| **W1.1 A-02** | Monitor: compute FIFO **excluding** current fill (or compute before save; or pass `exclude_trade_id`). Align with orchestrator. |
| **W1.2 A-01** | Schema: `venue_trade_id`, `venue_order_id`, **`client_order_id` (`cl_ord_id`)** columns; unique index on venue trade id; bot stores exchange ids when present; sync upserts by venue id only. Prefer kraken-cli pattern: set `cl_ord_id` on submit for lifecycle match. Migration for existing rows. |
| **W1.3 A-08** | Fail closed if sell qty > remaining lots (log CRITICAL + zero/flag P&L; never silent). |
| **W1.4 A-07 / A-29** | Persist `fee_cost` + `fee_currency`; convert to quote using fill price when fee in base. Prefer **`oflags=fciq`** (fee in quote) for accounting stability unless policy says otherwise. |
| **W1.5 A-11** | Configurable dust threshold; remainder explicit state `DUST` vs close. |
| **W1.6 A-25 / A-26** | **Fee authority rewrite:** (a) replace static tier table with versioned snapshot + fetch path from TradeVolume (same fields as `kraken volume`); (b) wire live 30d volume into all `calculate_fees` / Gate 7 / break-even; (c) tests pin against kraken-cli skill rates *or* recorded API fixture; (d) schedule comment “source: TradeVolume + kraken-cli fee skill, verified DATE”. |
| **W1.7 A-27 (start)** | Import **ledger entries** for deposits/withdrawals (and optional staking) into accounting event stream — even if only logged in Phase 1 — so recon is not trade-only. |

**Exit:** Unit tests for A-01/A-02/A-25 green; no dual insert on re-sync simulation; fee estimates use live volume when exchange available.

### Phase 2 — Shadow ledger (7–14 days)

1. Vendor or path-install Python `ledger` package into GodzillaBot (`third_party/ledger` or editable install).
2. On each successful fill (orchestrator + monitor + sync import + grid):
   - Build FillEvent → `reconcile_*_fill` → apply to in-memory ledger rebuilt from journal table `ledger_entries` (JSON lines) or append-only blob.
3. After each post: compare shadow open qty/basis vs PortfolioTracker float FIFO; log `LEDGER_DRIFT` if beyond ε (ε = 1e-8 asset units / $0.01).
4. CI: replay fixture → fixed `audit_hash`.
5. Do **not** switch dashboard yet.

**Exit:** 0 unexplained drift on fixtures + N days paper/live shadow log.

### Phase 3 — SoT cutover (7–10 days)

1. `PortfolioTracker` reads lots from ledger projection.
2. Journal outcomes from `realized` disposal for that sell.
3. Risk `record_pnl` from same number.
4. Position.entry_price for SL/TP: either mark from remaining lot VWAP derived from ledger lots, or keep WAC but **label UI “trigger basis (WAC)”** vs “tax/report basis (FIFO)”.
5. Retire float FIFO as SoT (keep behind flag one release).

**Exit:** Single number for realized on all paths; dashboard matches ledger.

### Phase 4 — Recon engine (5–10 days)

1. `recon.py`: for each asset, `exchange_qty` vs `sum(open lots)`; cash vs `CASH:*`.
2. **Venue inputs aligned with kraken-cli portfolio-intel:**
   - Balances: `balance` + `extended-balance` (credit/held).
   - Optional margin: `trade-balance --asset USD`.
   - Fills: `trades-history --ledgers` (and `--consolidate-taker` only when intentionally collapsing partials — **default off** for lot fidelity).
   - Full activity: `ledgers` typed filters (`trade`, `deposit`, `withdrawal`, `staking`).
   - Optional independent audit: `export-report` trades/ledgers CSV (tax-export skill) compared to bot books.
3. Severity: WARN (within fee band) / CRITICAL (material).
4. Actions (config):
   - `report_only` (default)
   - `import_missing_fills` (re-pull trades **and** ledgers)
   - `post_adjustment` (requires explicit operator confirm + reason code)
5. Transfer CLI: `python -m tools.record_transfer ...` **or** auto-post when `deposit status` / ledger deposit lines appear (funding-ops skill patterns).
6. Withdrawal: dispose or equity draw with tags; fee from `withdrawal info` when available.

**Exit:** Startup recon returns structured report; tests for mismatch cases; at least one fixture driven by kraken-cli-shaped JSON.

### Phase 5 — Grid unification (5–10 days)

1. Each grid fill → FillEvent → same ledger + trades stream.
2. `total_profit_usd` becomes derived sum of grid-tagged disposals (or remain as cache).
3. Capital allocated still risk concern; not double-count cash.
4. **Align placement with kraken-cli grid skill where practical:** `order batch` (2–15), `cancel-after` dead-man, `ws executions` for fill detect; post-only (`oflags post`) on resting levels for maker fees.
5. Paper-test path: optional `kraken paper *` workflow for grid params before live (fee model note A-33).

**Exit:** Portfolio P&L includes grid; one FIFO chain; batch/cancel-after documented.

### Phase 6 — Order lifecycle / crash safety (5–10 days)

1. States: `INTENT` → `SUBMITTED(order_id, cl_ord_id)` → `PARTIAL` → `FILLED` / `CANCELED`.
2. Persist before/after exchange calls (outbox); **always set `cl_ord_id`** (kraken-cli) so amend/cancel/query can use client id.
3. Startup: fetch open orders + recent fills + recent ledgers; reconcile to lifecycle.
4. Optional: auto-cancel orphans older than T (config; default off); `cancel-after` for unattended sessions.
5. **Optional Phase 6b (feature, not accounting-block):** exchange-side stop-loss / take-profit / trailing-stop / brackets per kraken-cli `kraken-stop-take-profit` + `kraken-order-types` — only after fills from those orders post into the **same** accounting stream (no second P&L path). Prefer `ws executions` over poll-only.

**Exit:** Simulated crash mid-fill recovers without double lot; cl_ord_id round-trip tested.

### Phase 7 — Hardening & product polish (ongoing)

- Decimal persistence (TEXT or integer minor units) for money columns.
- Period lock / daily close snapshot with audit_hash.
- Dashboard “Books vs Exchange” panel.
- Backtester optional post to ledger for parity scores.
- Runbooks for depeg, fee currency, stuck orders.

---

## 6. Evidence-verified testing (no hallucination)

### 6.1 Principles

1. **Fixture first** — real shapes from Kraken CCXT payloads (redacted).
2. **Oracle** — Python ledger package is the numeric oracle for lots/P&L once Phase 2 exists; until then, hand-computed Decimal fixtures in tests.
3. **Property tests** — for any sequence of fills: `ledger.verify_fundamental_equation()`; custody qty ≥ 0; no oversell.
4. **Path equivalence** — same fill sequence through orchestrator, monitor, and sync import → identical audit_hash.
5. **Drift gate** — CI fails if shadow vs tracker (Phase 2) or books vs expected (Phase 3+) exceeds ε.
6. **No float in oracle path** — tests construct amounts from strings.

### 6.2 Required test suites

| Suite | Covers | Pass criteria |
|---|---|---|
| `test_accounting_identity.py` | A-01 | Re-sync does not double qty |
| `test_accounting_monitor_fifo.py` | A-02 | Save order cannot bias P&L |
| `test_accounting_fifo_oracle.py` | A-06/A-08 | Matches hand/ledger oracle |
| `test_accounting_fee_currency.py` | A-07 | Base fee → quote correctly |
| `test_accounting_recon.py` | A-04 | Detects and classifies mismatch |
| `test_accounting_grid_unified.py` | A-05 | Grid fill moves custody |
| `test_accounting_lifecycle.py` | A-13 | Crash recovery idempotent |
| `test_accounting_ledger_hash.py` | Phase 2–3 | Fixed hash for fixture file |
| `test_accounting_path_parity.py` | Multi-path | Orchestrator ≡ monitor ≡ sync |

### 6.3 Numeric fixture template

```text
# fixtures/accounting/btc_roundtrip.json
fills: [
  {id: "k1", side: buy, qty: "0.01", price: "60000", fee: "1.50", fee_ccy: "USD"},
  {id: "k2", side: sell, qty: "0.004", price: "65000", fee: "0.80", fee_ccy: "USD"}
]
expect:
  open_qty: "0.006"
  open_basis: "360.00"   # if fee capitalized into basis per policy
  realized: "..."        # exact string
  audit_hash: "..."      # after Phase 2
```

Policy note: **document whether entry fees capitalize into basis** (current tracker does) and match ledger tags (`costBasis` notional-only in TS postings vs fee expense separate — **must align policy explicitly in ADR**; prefer fee expense separate + basis = pure notional for IFRS/GAAP clarity, with GodzillaBot migration note if changing).

### 6.4 Manual acceptance checklist (operator)

- [ ] After 24h live shadow: no CRITICAL LEDGER_DRIFT without ticket.
- [ ] Forced: buy → partial sell → full sell; three UIs show same realized.
- [ ] Re-run trade history sync twice; open qty unchanged.
- [ ] Inject fake DB-only position; recon CRITICAL.
- [ ] Grid one full cycle; portfolio reflects it (Phase 5).

---

## 7. Multi-agent execution strategy (high confidence)

### 7.1 Roles

| Agent | Mandate | Tools | Forbidden |
|---|---|---|---|
| **Orchestrator** | Owns plan, phases, merges, evidence gate | All | Silent scope creep |
| **Explorer-A** | Code map & call-graph only | read/grep | Edits |
| **Explorer-B** | DB schema + fixture extract | read/sql | Edits to prod bot logic |
| **Bugfixer** | Phase 1 P0 only | edit + pytest | Ledger redesign |
| **Ledger-integrator** | Phase 2–3 bridge | edit + ledger tests | Strategy/AI code |
| **Recon/grid agent** | Phase 4–5 | edit + tests | Changing Money rules |
| **Lifecycle agent** | Phase 6 | edit + tests | — |
| **Adversarial verifier** | Tries to break books | tests only | “Looks good” without red→green |
| **Ledger-kernel verifier** | `/ledger-verify` style on any money PR | scanner + pytest | Approve without audit_hash when required |

### 7.2 Parallelism DAG

```
Phase0 ──┬── Explorer-A (call graph)
         ├── Explorer-B (fixtures)
         └── ADR author
              │
              ▼
         Phase1 Bugfixer (A-01, A-02, A-07, A-08, A-11)
              │
              ▼
         Adversarial verifier (must re-fail old bugs if reverted)
              │
              ▼
         Phase2 Ledger-integrator ──► hash golden
              │
              ▼
         Phase3 cutover ──► path_parity suite
              │
         ┌────┴────┐
         ▼         ▼
      Phase4     Phase5 (grid)   [parallel after Phase3 API stable]
         │         │
         └────┬────┘
              ▼
           Phase6 lifecycle
              │
              ▼
           Phase7 polish + docs
```

### 7.3 Confidence protocol (anti-hallucination)

Every agent completion package **must** include:

1. **Claim** (one sentence).
2. **Evidence**: test names + command + exit code + snippet of assertion values.
3. **Counterexample attempted** (what adversarial tried).
4. **Diff scope** (files touched).
5. **Invariant checklist:**
   - [ ] No new float money arithmetic in domain path
   - [ ] Idempotent under re-sync
   - [ ] Fundamental equation / oracle pass (Phase 2+)
   - [ ] No dashboard-only fix without domain test

Orchestrator **rejects** packages missing (2) or (3).

### 7.4 Recommended spawn prompts (tether fragments)

**Bugfixer (Phase 1):**

> You are Bugfixer on GodzillaBot. Load GB-ACCT-PLAN §2 A-01 A-02. Fix only those. Write failing tests first (TDD). Prove with pytest. Do not add ledger yet. Windows: apply pwsh-shell-guard.

**Ledger-integrator:**

> Load GB-ACCT-PLAN §3–§4. Vendor Python ledger from `C:\Users\elamj\Dev\ledger\reference-implementations\python\ledger`. Shadow-post every fill. Golden audit_hash fixtures. Compare to PortfolioTracker; log drift. Do not switch UI SoT until path_parity green.

**Adversarial verifier:**

> Attempt: double import, monitor-before-save, fee in BTC, oversell, grid-only fill, crash after order before DB. Expect failures pre-fix and passes post-fix. Produce matrix.

### 7.5 Merge gates

| Gate | Requirement |
|---|---|
| G0 | Phase 0 snapshot script runs |
| G1 | A-01/A-02 tests green on main |
| G2 | Shadow hash stable 3 consecutive CI runs |
| G3 | Path parity suite green; dashboard uses ledger projection |
| G4 | Recon structured report in startup logs |
| G5 | Grid included |
| G6 | Lifecycle crash test green |
| Ship | G1–G3 minimum for “trustable P&L”; G4–G6 for “ops complete” |

---

## 8. Work breakdown (concrete files)

| Phase | Touch primarily |
|---|---|
| 0 | `scripts/accounting_snapshot.py`, `tests/fixtures/accounting/*` (+ **kraken-cli JSON snapshots**), ADR in `docs/plans/` |
| 1 | `position_monitor.py`, `orchestrator.py`, `repositories.py`, `database.py` migrations, `entities.py` fee fields, **`fee_calculator.py` + TradeVolume in `kraken_adapter.py`**, oflags/cl_ord_id on orders |
| 2 | `services/accounting/*`, `third_party/ledger` or dependency, tests |
| 3 | `portfolio_tracker.py`, dashboard routers, journal outcome writers |
| 4 | `services/accounting/recon.py`, ledgers/deposit sync, startup in orchestrator, CLI tool, optional export compare |
| 5 | `grid_strategy.py` fill handler → events; batch/cancel-after via adapter |
| 6 | `kraken_adapter.py` + new `order_lifecycle.py`; optional exchange SL/TP |
| 7 | persistence types, docs, CHANGELOG; keep fee schedule comment in sync with kraken-cli skill + live volume |

---

## 9. Risk register

| Risk | Mitigation |
|---|---|
| Changing fee capitalization policy shifts historical P&L | Version policy in ADR; recompute with migration flag; show “restated” |
| Python ref ≠ TS kernel hash | Accept Python as bot oracle; optional cross-check samples |
| Live trading during cutover | Shadow first; feature flag `accounting.mode=legacy\|shadow\|ledger` |
| Performance of full ledger rebuild | Snapshot checkpoints every N entries; append-only store |
| Operator distrust after years of drift | Publish recon panel + one-page “why numbers changed” |

---

## 10. Success criteria (product-level)

The accounting system is **trustable and usable** when:

1. **One realized P&L** for a fill regardless of exit path (monitor / orchestrator / emergency).
2. **Re-sync is idempotent** (venue id uniqueness).
3. **Books vs exchange** recon is continuous and explained (not silent trim).
4. **Grid + transfers** participate in the same books.
5. **Every money change** is replayable to a stable `audit_hash`.
6. **Tests** encode the above; CI is the gate, not human memory.
7. Operators can answer: *“Why is this number X?”* by pointing at fills + entries, not folklore.

---

## 11. Immediate next actions (when implementation authorized)

1. Approve ADR (Phase 0) — especially **fee-in-basis policy** and **USDC peg policy**.
2. Land Phase 1 (A-01 + A-02) — highest ROI for existing discrepancy reports.
3. Start Phase 2 shadow with one asset (BTC) before multi-asset.
4. Do **not** commit this plan until owner requests; keep as working reference.

---

## 12. Appendix — key code anchors (line-level at time of writing)

| Topic | Location |
|---|---|
| FIFO cost / realized | `services/portfolio_tracker.py` `_calculate_fifo_cost_basis`, `calculate_fifo_realized_pnl` |
| Orchestrator FIFO-before-save | `bot/orchestrator.py` ~1475–1520 |
| Monitor save-before-FIFO | `services/position_monitor.py` ~386–404 |
| History sync ids | `bot/orchestrator.py` `_sync_exchange_trade_history` `kraken_{id}` |
| Live trade UUID | `Trade.create_*` → `TradeId.generate()` |
| Recon log-only | `bot/orchestrator.py` `_reconcile_positions_with_exchange` |
| Grid isolation | `services/grid_strategy.py`, CLAUDE.md Known Limitations |
| Fee currency partial | `exchange/kraken_adapter.py` ~508–538 |
| **Stale fee tiers** | `services/fee_calculator.py` `KRAKEN_FEE_TIERS` (vs kraken-cli fee skill) |
| Ledger fill posts | `ledger/src/trading/postings.ts` `fillToEntries` |
| Ledger lots | `ledger/src/portfolio/lots.ts` `reliefFor` |
| Python trading helpers | `reference-implementations/python/ledger/trading.py` |
| Python lots | `reference-implementations/python/ledger/lots.py` |
| CEX example | `ledger/examples/crypto-cex.ts` |
| **kraken-cli (venue)** | See §14 |

---

## 13. Document control

| Version | Date | Note |
|---|---|---|
| 1.0 | 2026-07-10 | Initial unabridged plan from full-repo evaluation + ledger capability map |
| 1.1 | 2026-07-10 | Integrated **kraken-cli v0.3.2** as fee/order/history/recon authority; findings A-25…A-34; phase updates |

---

## 14. Kraken-cli integration authority (v0.3.2)

**Purpose:** GodzillaBot must not invent Kraken semantics. `C:\Users\elamj\Dev\kraken-cli` is the **local, versioned reference** for fees, order methods, account surfaces, and agent-safe invocation patterns. When Kraken.com fee pages and bot code disagree, **prefer live `TradeVolume` JSON**; use kraken-cli skills + command shapes as the integration contract for *how* to fetch and apply it.

| Pin | Value |
|---|---|
| Path | `C:\Users\elamj\Dev\kraken-cli` |
| Version at plan time | **0.3.2** (`Cargo.toml`; tip ~`aa32814`) |
| Agent catalogs | `agents/tool-catalog.json`, `agents/error-catalog.json` |
| Guides | `AGENTS.md`, `CONTEXT.md`, `README.md` |
| Skills index | `skills/INDEX.md` / `skills/README.md` |

### 14.1 What kraken-cli exposes that GodzillaBot underuses

| Domain | kraken-cli surface | Bot gap | Accounting / product impact |
|---|---|---|---|
| **Fee tier + rates** | `kraken volume [--pair …]` → 30d volume + `fees` / `fees_maker` | Static `KRAKEN_FEE_TIERS`; volume default 0 | **A-25, A-26** — wrong break-even & Gate 7 |
| **Starter rates (skill)** | Fee skill: **0.16% maker / 0.26% taker** | Code: **0.25% / 0.40%** | Estimates ~**54% too high** on taker at tier-0 |
| **Fee currency** | `--oflags fciq` (quote) / `fcib` (base) | Not set; partial merge only | **A-07, A-29** — fee asset ambiguity |
| **Maker guarantee** | `--oflags post` | Limit-with-timeout only | Unintended taker fills |
| **Trade history** | `trades-history --ledgers [--consolidate-taker]` | CCXT history → UUID/`kraken_*` dual id | **A-01, A-27** |
| **Full ledgers** | `ledgers --type trade\|deposit\|withdrawal\|staking` | Not used | Missing transfers/staking/fees in books |
| **Balances** | `balance`, `extended-balance`, `trade-balance` | Spot-ish balance map | **A-31** NAV gaps |
| **Funding** | deposit/withdrawal status + withdrawal fee info | Manual SQL transfer recipe | **A-15** automation path |
| **Client identity** | `--cl-ord-id`, amend by client id | Local UUID only | **A-01, A-28, A-13** |
| **Order types** | market, limit, iceberg, SL/TP, SL-limit, TP-limit, trailing, settle; TIF GTC/IOC/GTD; batch 2–15; amend; cancel-after | Mostly limit+timeout / market sell; app SL poll | **A-30, A-34** |
| **Grid ops** | batch + cancel-after + `ws executions` | Custom grid table + poll | **A-05, A-34** |
| **Paper** | `paper *` 0.26% taker model | dry_run / backtest separate | **A-33** |
| **Exports** | `export-report` trades/ledgers | None | **A-32** independent audit |
| **Futures / xStocks / earn** | Full engines | Spot crypto only (OK for scope) | Out of bot scope unless product expands — still **do not corrupt spot books** if later enabled |

### 14.2 Canonical fee policy for integration

```
1. LIVE RATES (preferred):
   GET TradeVolume (kraken volume -o json)
   → volume_30d, fees[pair].fee / fees_maker[pair].fee (as returned)
   → cache with TTL (e.g. 1h) + audit log of snapshot

2. FALLBACK SCHEDULE (offline / dry):
   Versioned table regenerated from last successful TradeVolume
   OR from kraken-cli fee skill + published schedule, with VERIFIED_DATE
   NEVER ship 0.40% taker as “current Kraken” without re-verify

3. ACTUAL FILL FEE (books SoT):
   Always prefer fill/ledger fee amount + currency from venue
   Estimates only for pre-trade viability, never as final realized

4. FEE CURRENCY POLICY (recommended default):
   oflags += fciq  → fee in quote (USD/USDC) for stable books
   Document when fcib used (accumulating base)
```

**GodzillaBot action:** rewrite `fee_calculator.py` around (1)+(2); keep Decimal; feed volume from adapter; tests assert tier-0 matches **pinned fixture** copied from a real `kraken volume` response (or skill-documented starter rates until fixture captured).

### 14.3 Canonical history / recon feed

Prefer the same information architecture as **kraken-portfolio-intel** + **kraken-tax-export**:

```
fills     ← trades-history (optionally with --ledgers link ids)
activity  ← ledgers (all types)          ← closes A-27 holding-cap folklore
cash/NAV  ← balance + extended-balance
margin    ← trade-balance (if margin ever on)
audit     ← export-report CSV vs bot journal (periodic)
```

**Do not** use `--consolidate-taker` when building lots unless the consolidated qty/price/fee is proven lossless for FIFO; default **raw fills**.

### 14.4 Canonical order / lifecycle feed

Align with **kraken-spot-execution** + **kraken-order-types**:

| Step | kraken-cli pattern | Bot requirement |
|---|---|---|
| Validate | `--validate` | Adapter dry-validate before submit when available |
| Identity | `--cl-ord-id` | Persist; unique per intent |
| Maker entry | limit + `oflags post` (optional) | Configurable; default on for grid rests |
| Fee ccy | `oflags fciq` | Default on for accounting |
| Fill detect | `ws executions` / trades-history | Prefer WS for SL/grid; REST fallback |
| Safety | `cancel-after`, cancel-batch | Grid + unattended sessions |
| Exits | exchange SL/TP/trailing (optional) | Only after accounting posts those fills |

### 14.5 Integration architecture options

| Option | Description | When |
|---|---|---|
| **A. Shape-compatible REST in Python** (recommended) | Keep CCXT/native adapter but **mirror** kraken-cli endpoints/params (`TradeVolume`, `Ledgers`, `AddOrder` oflags/cl_ord_id, `TradesHistory`) | Default for GodzillaBot process |
| **B. Subprocess `kraken … -o json`** | Call installed binary for recon/export/ops tooling | Ops scripts, Phase 0 snapshots, operator CLI |
| **C. Full replace of adapter** | Bot becomes thin orchestrator over kraken-cli | Only if product strategy changes; large blast radius |

**Recommendation:** **A for runtime**, **B for fixtures and operator recon**, never invent a third fee table.

### 14.6 Multi-agent add-ons (kraken-cli aware)

| Agent | Extra mandate |
|---|---|
| **Venue-sync agent** | Own A-25–A-29, A-32; read kraken-cli skills before editing adapter/fees; produce fixture JSON from `kraken volume` / ledgers shapes |
| **Bugfixer** | Phase 1 includes fee rewrite + cl_ord_id, not only FIFO bugs |
| **Adversarial verifier** | Cases: fee in BTC vs USD; volume tier change mid-session; deposit ledger without trade; consolidate-taker on/off lot counts; post-only reject |
| **Recon agent** | Ledgers + extended-balance required; trade-only recon is incomplete |

### 14.7 Evidence tests added by this revision

| Test | Assert |
|---|---|
| `test_fee_schedule_matches_fixture` | Tier-0 (or live snapshot) rates == pinned kraken-cli / TradeVolume fixture (not 0.0040 taker unless fixture says so) |
| `test_fee_uses_live_volume` | Mock TradeVolume volume → higher tier rates applied to Gate 7 / calculate_fees |
| `test_fee_currency_persisted` | fciq path stores quote fee; fcib converts or tags base fee |
| `test_cl_ord_id_roundtrip` | Submit → open-orders/query → DB match |
| `test_ledger_deposit_affects_recon` | Deposit ledger line removes CRITICAL false positive vs trade-only FIFO |
| `test_history_raw_not_consolidated` | Lot count stable when consolidate flag off |

### 14.8 Explicit non-goals from kraken-cli feature set

Unless product expands: **futures**, **xStocks**, **forex asset-class**, **earn auto-compound**. Spot crypto + funding ledgers + accurate fees are enough to close count discrepancies. If those products are enabled later, they need **separate account namespaces** in the double-entry chart (do not mix futures PnL into spot CUST/CASH without explicit design).

### 14.9 Agent reconnect (venue)

> Before changing GodzillaBot fees, orders, history sync, or recon: open `C:\Users\elamj\Dev\kraken-cli` at ≥ v0.3.2, read `skills/kraken-fee-optimization/SKILL.md` + `skills/kraken-portfolio-intel/SKILL.md`, and implement against those command contracts. Re-verify fee tiers with a live or recorded `TradeVolume` payload.

---

*Not financial advice. Accounting design for software correctness. Operator remains responsible for venue risk and compliance. Fee rates change; live API beats any document.*
