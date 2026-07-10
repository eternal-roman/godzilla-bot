# GodzillaBot v0.5.1

AI-enhanced crypto trading bot for **Kraken**, with **xAI Grok** trend signals, regime-based multi-strategy routing, and 10-gate risk management.

**Repo:** [eternal-roman/godzilla-bot](https://github.com/eternal-roman/godzilla-bot) · **Package:** `godzilla-bot` · **CLI:** `godzillabot`

## Quick Start

```bash
git clone https://github.com/eternal-roman/godzilla-bot.git
cd godzilla-bot
pip install -r requirements.txt   # or: pip install -e ".[dev]"

# .env
KRAKEN_API_KEY=...
KRAKEN_SECRET_KEY=...
XAI_API_KEY=...

# Dashboard (recommended) or headless
python main.py --dashboard --dry-run --port 8080   # or start_all.bat
python main.py --dry-run
```

## How It Works

```
Market data → TA → Regime → Strategy route → Risk gates → Execute
                              │
              Grok signal (trend-following) | rules (grid / MR / cash)
```

1. **Data** — OHLCV via CCXT; ticker + L2 book via Kraken WebSocket v2 (REST fallback).
2. **TA** — RSI, MACD, ATR, Bollinger, EMA 9/21/55, Donchian 20/55, OBV, trend strength; multi-TF (e.g. 1h+4h).
3. **Routing** — Regime (uptrend / ranging / downtrend) selects strategy deterministically.
4. **AI** — Grok (optional multi-agent debate) for trend entries only; HOLD on failure.
5. **Risk** — Shared gates for discretionary buys and grid deploy; MR may skip AI after HOLD when `mean_reversion_exclusive` (default true).
6. **Execution** — Limit first (maker), market fallback after timeout; cost basis prefers shadow lots (fee-inclusive), with float FIFO fallback; shadow ledger posts on fills.

## Layout

| Path | Role |
|------|------|
| `core/` | Domain: entities, value objects, enums |
| `services/` | TA, AI, risk, strategies, portfolio, fees, WS, learning, accounting |
| `exchange/` | Kraken adapter (CCXT + nonces) |
| `persistence/` | SQLite WAL + repositories |
| `bot/` | Dual-speed orchestrator; optional headless `POST /halt` |
| `ui/` | Headless console |
| `dashboard/` | FastAPI + WebSocket API |
| `frontend/` | React SPA (Vite) |
| `ledger/` | Vendored double-entry kernel (shadow accounting only) |
| `main.py`, `config.py`, `config.json` | Entry + settings |

## Modes

| Mode | Command |
|------|---------|
| Dashboard dry / live | `python main.py --dashboard --dry-run` / `--live` |
| Headless dry / live | `python main.py --dry-run` / `--live` |
| Backtest | `python main.py --backtest --pair BTC/USD` |
| Walk-forward | `python main.py --backtest --optimize` |

**Windows shutdown:** Ctrl+Break (Ctrl+C is copy/paste).

## Configuration

Primary file: `config.json` (see `config.py` for defaults and extra keys).

```json
{
  "trading": {
    "mode": "dry_run",
    "pairs": ["BTC/USD", "ETH/USD", "ADA/USD", "SOL/USD"],
    "intervals": ["1h", "4h"],
    "confidence_threshold": 0.65,
    "cycle_interval": 900,
    "position_check_interval": 60,
    "min_trade_size_usd": 10,
    "max_trade_size_usd": 5000,
    "scanner_enabled": true,
    "scanner_top_n": 5,
    "db_path": "data/godzillabot.db"
  },
  "risk": {
    "max_position_pct": 0.10,
    "max_daily_loss_pct": 0.05,
    "max_open_positions": 5,
    "stop_loss_atr_multiplier": 2.0,
    "trailing_stop_enabled": true,
    "trailing_stop_atr_multiplier": 1.5,
    "emergency_drawdown_pct": 0.10
  },
  "ai": {
    "enabled": true,
    "provider": "xai",
    "model": "grok-4-1-fast-reasoning",
    "temperature": 0.2
  },
  "reconciliation": { "enabled": true, "auto_repair": false },
  "backtest": { "slippage_pct": 0.0, "half_spread_pct": 0.0 },
  "logging": {
    "level": "INFO",
    "file_enabled": true,
    "console_enabled": true,
    "log_file": "data/godzillabot.log"
  }
}
```

Useful optional `trading` keys: `mean_reversion_exclusive`, `grid_min_confidence`, `grid_fee_edge_multiplier`, `max_market_slippage_pct`, `admin_bind` (headless halt).

## Fees

Fallback table in `services/fee_calculator.py` (kraken-cli–aligned starter rates; prefer live `TradeVolume` when available). Verified **2026-07-10**. Round-trip = maker entry + taker exit.

| 30-day volume | Maker | Taker | Round-trip |
|---------------|-------|-------|------------|
| $0+ | 0.16% | 0.26% | 0.42% |
| $10K+ | 0.14% | 0.24% | 0.38% |
| $50K+ | 0.12% | 0.22% | 0.34% |
| $100K+ | 0.10% | 0.20% | 0.30% |
| $250K+ | 0.08% | 0.18% | 0.26% |
| $500K+ | 0.06% | 0.16% | 0.22% |
| $1M+ | 0.04% | 0.14% | 0.18% |
| $2.5M+ | 0.02% | 0.12% | 0.14% |
| $5M+ | 0.00% | 0.10% | 0.10% |
| $10M+ | 0.00% | 0.08% | 0.08% |
| $100M+ | 0.00% | 0.06% | 0.06% |
| $500M+ | 0.00% | 0.04% | 0.04% |

No artificial fee inflation. BUY stores entry fee; SELL stores exit fee.

## Position sizing

ATR-normalized: `size ≈ risk_budget / (ATR × stop_mult)`, default ~2% portfolio risk, capped by `max_position_pct` and cash reserve.

## Testing & CI

```bash
python -m pytest tests/ -v
```

~300+ tests: domain VOs, fees/TA/risk/strategies, FIFO, Kraken adapter, scanner, ParameterStore, sessions, sentiment, WebSocket, backtest friction, accounting (shadow ledger, recon, lifecycle, fee/basis integrity, shadow↔FIFO parity), circuit breaker + admin halt auth.

CI (GitHub Actions): Python 3.11/3.12 tests + import/version gates + frontend production build. Dependabot covers pip, npm, and Actions.

## Requirements

- Python ≥ 3.11, Node.js 18+ (frontend build)
- Kraken trading API key, xAI API key
- Core deps: see `requirements.txt` / `pyproject.toml`

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Missing Kraken keys | Set `KRAKEN_API_KEY` / `KRAKEN_SECRET_KEY` in `.env` |
| AI key missing | Set `XAI_API_KEY`; bot stays HOLD-safe without it |
| Invalid nonce | Auto-retried (ns precision). Persistent → new API key + nonce window |
| Cost basis UNKNOWN | No trade history for holding; sync history or record a transfer lot (below) |
| Windows encoding | UTF-8 is auto-set; avoid emoji in console |

### Recording an external transfer (cost basis)

One transfer → one `trades` row (insert once). **Price = USD per unit**, not total value.

| Field | Value |
|-------|--------|
| `id` | `transfer-{ASSET}-{YYYYMMDD-HHMMSS}` |
| `pair_base` / `pair_quote` | e.g. `BTC` / `USD` |
| `side` / `order_type` / `status` | `BUY` / `MARKET` / `EXECUTED` |
| `quantity` | Amount transferred |
| `price`, `executed_price` | Cost basis **per unit** (USD) |
| timestamps | ISO 8601 transfer time |

Check `id` first; skip if present. Total value = price × quantity (not stored as a column).

## Known limitations

- **AI** — Regime routing is deterministic; Grok signals trend entries only (~30% of decisions). Learning agents tune parameters; they do not retrain the model.
- **Stops** — App-level poll (10–60s), not exchange stop orders; gaps possible.
- **Recon** — Startup history sync + optional balance check; no auto-cancel of orphaned open orders.
- **Backtest** — No live AI path; risk gates run when RiskManager is provided; grid sim simplified; optional slippage/spread friction.
- **Dashboard** — Not mobile-first; config is JSON textarea (server-validated); apply often needs restart. Optional `GODZILLABOT_DASHBOARD_TOKEN`.
- **Grid** — Still tracked in `grid_orders` / `total_profit_usd`; fills also persist to `trades` + shadow ledger (v0.5.1).
- **Exchange** — Kraken only.

## Security

- Secrets from `.env` only; never commit keys.
- Emergency stop: dashboard + `POST /api/emergency-stop`.
- Headless halt: `trading.admin_bind` + `GODZILLABOT_ADMIN_TOKEN` → `POST /halt`.
- Drawdown circuit breaker (default 10%) halts trading until restart.
- Vulnerability reports: [SECURITY.md](SECURITY.md).
