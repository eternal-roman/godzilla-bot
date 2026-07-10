# GodzillaBot — maintainer notes

v0.5.4 · Python 3.11+ · async · DDD · exact money (Decimal / `ledger/`)

**Package:** `godzilla-bot` · **CLI:** `godzillabot` · **Brand:** GodzillaBot (UI)

## Layout

```
core/           entities, value_objects, enums
services/       TA, AI, risk, portfolio, fees, strategies, WS, learning, accounting/
exchange/       kraken_adapter (CCXT, nonces)
persistence/    SQLite WAL, repositories
bot/            dual-speed orchestrator (analysis ~5–30m, monitor ~10–60s)
ui/             headless console
dashboard/      FastAPI + WS; routers/*
frontend/       React 19 + TS + Vite + Zustand + Recharts
ledger/         vendored kernel (shadow only; re-copy from upstream, do not edit casually)
main.py         --dry-run | --live | --backtest | --optimize | --dashboard
config.json     operator settings (defaults in config.py)
```

## Run

```bash
pip install -r requirements.txt   # or pip install -e ".[dev]"
python main.py --dashboard --dry-run --port 8080
python main.py --dry-run | --live
python main.py --backtest --pair BTC/USD --bars 720 --capital 600
python -m pytest tests/ -v
```

`.env`: `KRAKEN_API_KEY`, `KRAKEN_SECRET_KEY`, `XAI_API_KEY`  
Optional: `GODZILLABOT_DASHBOARD_TOKEN`, `GODZILLABOT_ADMIN_TOKEN`

## Strategies

| Regime | Strategy |
|--------|----------|
| Uptrend | Trend (Grok) |
| Ranging | Grid (Donchian + ATR) |
| Down / ranging | Mean reversion (RSI < 25, BB%B < 0.1) |
| Strong down | Cash (no new entries) |

Regime switch: `regime_stability_required` consecutive obs (default 2).

## Risk gates (0–9)

0 Session · 1 AI confidence (≥0.65) · 2 Daily loss 5% · 3 Max positions 5 · 4 Cash reserve 20% · 5 Drawdown CB 10% · 6 R:R ≥1.5 · 7 Fee viability · 8 Win-rate sizing · 9 Session size scale

## Indicators

RSI14, MACD, ATR, BB(20,2σ), EMA 9/21/55, Donchian 20+55, OBV, trend strength. Return `IndicatorResult` — use `.value`.

## Naming

| Concept | Name |
|---------|------|
| Portfolio value | `portfolio_value_usd` |
| Unrealized PnL % | `current_unrealized_pnl_pct` |
| Config | `cycle_interval`, `max_position_pct`, `max_daily_loss_pct` |
| pair / asset | `BTC/USD` / `BTC` (CCXT symbols) |
| Methods | `get_` cache, `fetch_` API, `compute_` TA, `calculate_` business math |

## Money / ledger

- Decisioning/basis: `Decimal` / `Money` / `Price` / `Quantity` — no float.
- Shadow: `services/accounting` + `kernel_import` → root `ledger/` only.
- Lot open basis = notional + entry fee; dispose proceeds net exit fee.
- Portfolio basis: shadow `open_basis` when set, else float FIFO from trade history.
- SQLite REAL storage; reconstruct with Decimal. Grid fills → `grid_orders` + `trades` + shadow.

## Fees

`fee_calculator.py`: live TradeVolume preferred. Static fallback = Spot Crypto volume tiers (2026-07-09). Tier 1 offline: **maker 0.40% / taker 0.80%** (RT 1.20%). Single-leg fee recording. See README table.

## Kraken

- Symbols: CCXT (`BTC/USD`), not `XXBTZUSD`.
- Nonce: ns, strict increase, ≤3 retries + backoff.
- REST counter: Pro max 20, decay 1/s; CCXT `rateLimit` 1500 ms margin.
  ([docs](https://docs.kraken.com/exchange/guides/rest/ratelimits))
- OHLCV: max 720 candles/request; sleep 1s between pages.
- WS v2: `ticker` + `book` (depth 25 default); backoff 5s→300s, max 50 attempts.
- Min sizes (typical): BTC 0.0001, ETH 0.01, fiat ~5; code floor `min_trade_size_usd` 10.
- Fees: [schedule](https://www.kraken.com/features/fee-schedule) · [cross-platform tiers](https://support.kraken.com/articles/cross-platform-fee-tier-changes)

## Pitfalls

- `Price.__sub__` → `Decimal` (intentional).
- `TradingPair.from_symbol()` only.
- Circuit breaker halt permanent until restart.
- Unknown cost basis → $0 PnL display (not phantom profit); enable `sync_trade_history`.
- Cooldowns (cycles): HOLD 1, risk reject 2, SL 4.
- Scanner full run every `scanner_cycle_frequency` (default 4).
- Limit fill wait: `limit_order_timeout` default 120s.
- Windows: Ctrl+Break; no emoji in console.

## DB

Startup: close orphan OPEN journal >48h (SKIPPED); purge market_data >7d, ohlcv >90d.  
Shutdown: commit + WAL checkpoint. FIFO from trade history, not position `entry_price`.

## Dashboard

Serves `frontend/dist`. Pages: Dashboard, Positions, Journal, Backtest, Config, Logs.  
`POST /api/emergency-stop`. Config PUT returns `warnings[]`. Dev: `start_dev.bat` → Vite :5173 → API :8080.

## Versioning

Canonical: `pyproject.toml`. Sync: `main.py`, `ui/console_app.py`, `README.md`, `CLAUDE.md`, `.cursorrules`, `dashboard/app.py`, `frontend/package.json`, Sidebar.  
CHANGELOG: Keep a Changelog, dated `## [X.Y.Z]`, no `[Unreleased]`. Compare links: `godzilla-bot`.

## Limitations

AI does not choose regime. App-level SL only. Orphan orders logged not cancelled. Backtest ≠ live AI/book. Dashboard not mobile-optimized. Kraken only.