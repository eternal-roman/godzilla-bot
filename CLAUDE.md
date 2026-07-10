# GodzillaBot — Agent / maintainer notes

v0.5.1 · Python 3.11+ · async · DDD layers · exact money (Decimal / ledger kernel)

**Repo:** `godzilla-bot` ([github.com/eternal-roman/godzilla-bot](https://github.com/eternal-roman/godzilla-bot))  
**Package:** `godzilla-bot` · **CLI:** `godzillabot` · **Brand:** GodzillaBot (UI/titles)

## Layout

```
core/           entities, value_objects, enums (no external deps)
services/       TA, AI, risk, portfolio, fees, strategies, WS, learning,
                financial_kernel, accounting/ (shadow ledger, recon, lifecycle)
exchange/       kraken_adapter (CCXT, nonces)
persistence/    SQLite WAL, repositories
bot/            dual-speed orchestrator (analysis ~5–30m, monitor ~10–60s)
ui/             headless console
dashboard/      FastAPI + WS; routers/* (14 REST modules)
frontend/       React 19 + TS + Vite + Zustand + Recharts (6 pages)
main.py         --dry-run | --live | --backtest | --optimize | --dashboard
config.json     operator settings (defaults in config.py)
start_all.bat / start_dev.bat
```

Vendored ledger copies: prefer root `ledger/` (accounting), `ledger_kernel/` (financial_kernel proofs), `third_party/ledger` (upstream snapshot). Do not edit casually — re-copy from upstream.

## Run

```bash
pip install -r requirements.txt   # or pip install -e ".[dev]"
python main.py --dashboard --dry-run --port 8080
python main.py --dry-run
python main.py --live
python main.py --backtest --pair BTC/USD --bars 720 --capital 600
python main.py --backtest --optimize --pair ETH/USD --bars 2000
python -m pytest tests/ -v        # ~300 tests
```

`.env`: `KRAKEN_API_KEY`, `KRAKEN_SECRET_KEY`, `XAI_API_KEY`  
Optional: `GODZILLABOT_DASHBOARD_TOKEN`, `GODZILLABOT_ADMIN_TOKEN`

## Strategies

| Regime | Strategy |
|--------|----------|
| Uptrend | Trend following (Grok) |
| Ranging | Grid (Donchian + ATR) |
| Downtrend / ranging | Mean reversion (RSI under 25, BB%B under 0.1); MR enforces own gate |
| Strong downtrend | Cash preservation (no new entries) |

Regime switch needs `regime_stability_required` consecutive observations (default 2).

## Risk gates (0–9)

0 Session · 1 AI confidence (≥0.65) · 2 Daily loss 5% · 3 Max positions 5 · 4 Cash reserve 20% · 5 Drawdown CB 10% · 6 R:R ≥1.5 · 7 Fee viability · 8 Win-rate sizing · 9 Session size scale

## Indicators

RSI14, MACD, ATR, BB(20,2σ), EMA 9/21/55, Donchian 20+55 (both weighted), OBV, trend strength. All return `IndicatorResult` — use `.value` for the float.

## Naming

| Concept | Name |
|---------|------|
| Portfolio value | `portfolio_value_usd` |
| Unrealized PnL % | `current_unrealized_pnl_pct` |
| Config | `cycle_interval`, `max_position_pct`, `max_daily_loss_pct` (legacy aliases still load) |
| pair / asset / symbol | `BTC/USD` / `BTC` / CCXT symbol |
| Methods | `get_` cache, `fetch_` API, `compute_` TA, `calculate_` business math |

## Money / ledger

- Monetary math: `Decimal` / `Money` / `Price` / `Quantity` — **no native float for decisioning or basis**.
- Shadow posts: `services/accounting` + `kernel_import` (`ledger/`).
- Proof helpers: `services/financial_kernel.py` (`ledger_kernel/`).
- SQLite stores REAL; reconstruct with Decimal.
- Grid fills: `grid_orders` **and** `trades` + shadow (v0.5.1).

## Fees

Source of truth: `fee_calculator.py` (live TradeVolume preferred over static tiers). Starter (tier 0): **maker 0.16% / taker 0.26%** (round-trip 0.42%). Never inflate. Single-leg recording (BUY entry fee, SELL exit fee). See README fee table.

## Kraken (must-know)

- Symbols: CCXT standard (`BTC/USD`), not `XXBTZUSD`.
- Nonce: ns precision, strict increase, ≤3 retries + backoff; raise nonce window or rotate key if stuck.
- Rate: Pro counter max 20, decay 1/s; CCXT `rateLimit` 1500 ms margin.
- OHLCV: max 720 candles/request; sleep 1s between pages.
- WS v2: `ticker` + `book` (default depth 25); backoff 5s→300s, max 50 attempts.
- Min sizes: BTC 0.0001, ETH 0.01, fiat ~5; code floor `min_trade_size_usd` 10.
- Refs: [auth](https://docs.kraken.com/api/docs/guides/spot-rest-auth) · [limits](https://docs.kraken.com/api/docs/guides/spot-rest-ratelimits) · [fees](https://www.kraken.com/features/fee-schedule) · [WS](https://docs.kraken.com/api/docs/websocket-v2/add_order)

## Pitfalls

- `Price.__sub__` → `Decimal` (intentional).
- `TradingPair.from_symbol()` only (no `from_string`).
- Circuit breaker halt is **permanent** until restart (`circuit_breaker_recovery_pct` is loaded but unused).
- Unknown cost basis → $0 PnL display, not phantom profit; enable `sync_trade_history`.
- Cooldowns (cycles): HOLD 1, risk reject 2, SL 4.
- Scanner full run every `scanner_cycle_frequency` cycles (default 4).
- Limit fill wait: `limit_order_timeout` default 120s.
- Windows: Ctrl+Break to stop; no emoji in console.

## DB

Startup: close orphan OPEN journal older than 48h (SKIPPED); purge market_data older than 7d, ohlcv older than 90d.  
Shutdown: commit + WAL checkpoint. FIFO from trade history, not position `entry_price`.

## Dashboard

FastAPI serves `frontend/dist`. Pages: Dashboard, Positions, Journal, Backtest, Config, Logs.  
Emergency: `POST /api/emergency-stop`. Config PUT returns `warnings[]` for clamps.  
Dev: `start_dev.bat` → Vite :5173 → API :8080.

## Versioning

Canonical: `pyproject.toml`. Keep in sync: `main.py`, `ui/console_app.py`, `README.md`, `CLAUDE.md`, `.cursorrules`, `dashboard/app.py`, `frontend/package.json`, Sidebar brand.  
CHANGELOG: Keep a Changelog, dated `## [X.Y.Z]`, no `[Unreleased]`. Footer compare links use `godzilla-bot`.

## Limitations (current)

- AI does not choose regime; static system prompt.
- App-level SL only; no exchange stops.
- Orphan open orders logged, not auto-cancelled.
- Backtest ≠ live AI / full book dynamics.
- Dashboard not mobile-optimized; config apply usually needs restart.
- Kraken only.

Historical audit dumps: `AUDIT_REPORT.md` (2026-04), `LEDGER_AUDIT_REPORT.md` (2026-06) — **archived**; many findings fixed in later releases (through v0.5.1). Prefer this file + README for current truth.
