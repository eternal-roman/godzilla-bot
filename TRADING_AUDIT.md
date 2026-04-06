# GodzillaBot — Functional & Product Audit
**Date:** 2026-04-05 | **Branch:** claude/trading-system-audit-BQRNT

---

## Agentic Tier Assessment

| | Rating |
|---|---|
| **Claimed** | "AI-driven" / "learning" / "autonomous" |
| **Verified** | **Tier 2 — Reactive Agent** |

The system calls an LLM API once per 15-minute cycle and routes the output through risk gates. It does not plan, decompose goals, or close a feedback loop. The "learning" is heuristic RSI-bucket analysis injected as text into the next prompt — not model adaptation. The "multi-agent debate" is the same `grok-4-1-fast-reasoning` model called three times with different system prompts; it is not a multi-agent system.

---

## Critical Issues — User Will Lose Money or Data

### C-01: Daily loss limit bypasses on every restart
**File:** `orchestrator.py:156-166`, `orchestrator.py:317-366`

`_last_daily_reset = None` on init. `_daily_reset_loop` immediately fires on startup (because `None` satisfies the guard), calling `self._risk.reset_daily()` — which sets `_daily_pnl = 0.0`. This runs *after* the startup code restores today's P&L from the journal (lines 156–166), overwriting the restored value.

**Impact:** Every mid-day restart wipes the accumulated daily loss counter. The 5% daily loss limit can be circumvented by restarting the process after a drawdown, allowing the bot to keep trading past its own safety limit.

---

### C-02: No exchange reconciliation on restart — orphaned positions
**File:** `ui/console_app.py`, `bot/orchestrator.py:114-154`

On startup the system fetches current balances and initializes portfolio peak, but **does not fetch open orders or compare the exchange's position state against the local database**. If the process crashes after `create_limit_order_with_timeout()` fills but before `await self._trade_repo.save(trade)` (orchestrator.py:973), the exchange holds a real position with no local record.

**Impact:** The orphaned position has no SL/TP registered, is invisible to the monitor, and will not be exited. P&L for that position is untracked.

---

### C-03: Stop-loss / take-profit are software-only — not placed on exchange
**File:** `services/position_monitor.py:122-228`

All SL/TP enforcement is done by the monitoring loop polling every 10–60 seconds. No stop orders are placed on the exchange itself. If the application is down, network-partitioned, or the monitor loop is blocked by a long trading cycle, positions are unprotected.

**Impact:** A flash crash or overnight outage leaves open positions with no protection. Losses are unbounded during downtime.

---

### C-04: Position monitor P&L excludes fees — corrupts all performance data
**File:** `services/position_monitor.py:242-243`

```python
pnl_usd = (current_price - entry) * qty   # no fee deduction
```

This gross P&L is returned to the orchestrator and written to the decision journal as the trade outcome. Win-rate, expectancy, profit-factor, and the "lessons learned" system all consume this inflated number. The AI's performance context is systematically overstated.

**Impact:** The system believes it is performing better than it actually is. AI decisions are informed by false data. Risk sizing that adapts on win-rate will behave incorrectly.

---

### C-05: Backtest has zero fee modeling
**File:** `services/backtester.py:186-188`, `services/backtester.py:319-321`

```python
pnl_usd = (exit_price - position['entry_price']) * position['qty']  # no fees
```

Walk-forward optimization selects parameters based on fee-free returns. Slippage is also absent — SL and TP are assumed to fill at exact target prices.

**Impact:** Optimized parameters reflect conditions that cannot exist in live trading. Users deploying "best params" from walk-forward will underperform the backtest result by the full round-trip fee load on every trade (0.65% at tier-0).

---

## Major Issues — Product Claims Are False or Misleading

### M-01: "AI learning" does not exist
The `get_lessons_learned()` function (trade_journal.py:221) performs an RSI bucket win/loss tally — a hardcoded heuristic. Past decision text is concatenated into the AI prompt. No model weights change. No adaptation algorithm runs. The system description uses the word "learning" for what is text-injection of statistics.

### M-02: No in-app kill switch; circuit breaker cannot be reset without restart
`PositionMonitor.reset_circuit_breaker()` exists (`position_monitor.py:378`) but is never called from the orchestrator or any UI path. Once the circuit breaker fires in live mode (`self._halted = True`), the only way to resume is to kill and restart the process — which, per C-01, resets the daily loss counter and loses all session risk context.

### M-03: Circuit breaker does not halt in dry_run
`position_monitor.py:360-361`:
```python
if not dry_run:
    self._halted = True
```
Users cannot test circuit breaker behavior in dry_run. The behavior in paper-trading diverges from live.

### M-04: Fee calculation applied inconsistently
The `fee_calculator.py` uses `Decimal` arithmetic. All other financial calculations — position sizing, P&L, risk gate comparisons — use Python `float`. Entry fees recorded in the BUY `trade.fee_cost` are never used in any P&L path; they are stored in the DB but never read back. Only the SELL-side fee is deducted from realized P&L (orchestrator.py:1021–1026).

### M-05: No Kraken testnet integration
`dry_run` mode suppresses order submission but still connects to Kraken mainnet for price data. There is no sandbox environment where order placement can be tested end-to-end. Users cannot verify that live order submission, fill parsing, or position recording work correctly without risking real capital.

### M-06: OHLCV data up to 15 minutes stale at trade time
The trading loop fetches OHLCV on each cycle (15-min interval) and uses the last close. There is no staleness check. The AI and technical indicators operate on data that can be up to one full cycle old. No timestamp validation occurs before feeding data to the decision engine.

---

## Moderate Issues — Workflows Break Under Real Conditions

### W-01: Sharpe "estimate" in journal is not Sharpe ratio
`trade_journal.py:408`: `sharpe_estimate = mean_ret / std_ret` — this is a per-trade mean/std ratio with no annualization, no risk-free rate deduction, and no time-period normalization. It is labeled `sharpe_estimate` in the `performance_metrics` table and fed back to the AI as "Sharpe." A value of 1.2 from this formula has no relationship to a 1.2 annualized Sharpe ratio.

### W-02: Race condition — monitoring loop vs. trading loop on the same pair
`asyncio.gather(self._trading_loop(), self._monitoring_loop(), ...)` runs both loops concurrently with no inter-loop lock on pair-level position state. The monitor can execute a stop-loss exit (closing the position, marking it closed in DB) while the trading loop is mid-analysis for the same pair. The trading loop may then find `existing_position = None` and immediately open a new position, re-entering a losing trade after the stop fired.

### W-03: WebSocket `connected` flag has no heartbeat — silently stale
`_connected = True` is set once on successful subscribe. There is no heartbeat check or timestamp validation on cached prices. A dead connection that doesn't trigger a disconnect event leaves `connected = True` while `get_price()` returns cached (stale) data. The monitoring loop would use stale data for SL/TP decisions without warning.

### W-04: Walk-forward "best params" are in-sample for train_result
`backtester.py:563-564`: after finding best params on the training set, the code re-runs `train_data` with those params to produce `train_result`. This is in-sample. The user sees two results — train and test — but train has already been optimized against. The degree of overfitting cannot be assessed from the shown metrics alone.

### W-05: Grid state is in-memory only
`GridStrategy._active_grids` is a dict keyed on pair, initialized empty on every startup. On a clean restart, all grid metadata is gone but the actual limit orders remain live on the exchange. The bot would deploy a new, conflicting grid. `cancel_all_grids()` only runs in `stop()` which is only reached on clean shutdown; a crash leaves orphaned orders.

---

## Minor Issues

- **No push notifications.** Failures, fills, and circuit breaker events are logged to file only. Remote monitoring requires SSH access to the server.
- **Ctrl+C is the only emergency stop.** No single-button halt accessible from any screen or remote interface.
- **No position close on shutdown.** `orchestrator.stop()` cancels grid orders but leaves directional positions open on the exchange.
- **`sharpe_estimate` mislabeled** in `performance_metrics` table — see W-01.
- **`config.json` has no runtime reload.** Risk parameters cannot be adjusted during a volatile session without restarting the process, which triggers C-01.

---

## Product Maturity Scorecard

| Dimension | Rating | Evidence |
|---|---|---|
| Error handling | MVP | Try/catch present, WebSocket fallback exists. No crash recovery path. |
| Configuration | MVP | File-based with validation. Restart required for changes. |
| Observability | MVP | Structured logging. No metrics, alerts, or dashboards. |
| Testing | MVP | 69 unit/integration tests. No E2E against exchange sandbox, no chaos tests. |
| Documentation | MVP | README with architecture and setup. No runbooks. |
| Deployment | Prototype | Manual process execution. No CI/CD. |
| Data integrity | MVP | SQLite WAL mode. No backup, no consistency checks on startup. |
| Regulatory awareness | Prototype | No risk disclaimers for live trading. No record retention policy. |

---

## Audit Verdict

### Critical Issues (user will lose money or data)
1. **C-01** Daily loss limit resets on every restart — 5% safety limit can be bypassed by restarting the bot after a drawdown.
2. **C-02** No exchange reconciliation on restart — crashed mid-order leaves an untracked, unmonitored live position.
3. **C-03** No exchange-side stop orders — positions are unprotected during application downtime.
4. **C-04** P&L recorded without fees for SL/TP exits — performance tracking, AI learning context, and win-rate adaptation all operate on inflated data.
5. **C-05** Backtest excludes fees and slippage — parameter optimization produces results that cannot be reproduced in live trading.

### Major Issues (product claims are false or misleading)
6. **M-01** "AI learning" is text injection of heuristic statistics, not model adaptation.
7. **M-02** Circuit breaker, once triggered, can only be reset by restarting — which resets all daily risk context.
8. **M-03** Circuit breaker does not fire in dry_run — behavior tested differs from behavior deployed.
9. **M-04** Entry fees are stored but never used in P&L calculation.
10. **M-05** No testnet — live order path cannot be validated without spending real money.
11. **M-06** 15-minute OHLCV staleness with no check — decisions can execute on outdated market state.

### Moderate Issues (workflows break under real conditions)
12. **W-01** Sharpe metric in performance display is not an annualized Sharpe ratio.
13. **W-02** Monitor and trading loop race on same pair — stop-loss exit can be immediately followed by re-entry.
14. **W-03** WebSocket stale-price detection absent.
15. **W-04/W-05** Backtest overfitting and grid orphan risk on restart.

### What This Product Actually Is vs. What It Claims To Be

GodzillaBot is a rule-based crypto trading loop that calls an external LLM API for BUY/SELL/HOLD signals and enforces risk gates in code. The LLM call is real and the indicators feeding it are real. The rest of the claims — learning, adaptation, multi-agent reasoning — describe aspirations, not implementations. The system has a functioning dry-run mode, a working circuit breaker in live mode, and a correctly implemented fee schedule. It does not have: exchange-level stop orders, fee-inclusive P&L tracking, crash recovery, or any mechanism to test live order execution without real money. In its current state it is a prototype suitable for supervised experimentation on small capital, not an autonomous trading system safe to leave unattended.
