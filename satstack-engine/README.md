# SatStack Engine

Zone-weighted BTC accumulation bot. Buys more as price falls further below a
reference level.

## Quick Start

```bash
pip install -r requirements.txt
python main.py          # runs in dry-run / mock mode by default
```

## Configuration

Edit `config.json`:

| Key | Description |
|---|---|
| `reference_price` | Anchor price for zone thresholds |
| `base_order_usd` | Dollar size of a zone-1 (lightest) buy |
| `dry_run` | `true` = simulate only, no real orders |
| `poll_interval_seconds` | How often to check price |
| `max_orders` | Stop after N orders (`null` = run forever) |

## Zone Weights

See [STRATEGY.md](STRATEGY.md) for full zone ladder and rationale.

## Live Trading

1. Set `"dry_run": false` and `"use_mock_exchange": false` in `config.json`
2. Export credentials:
   ```bash
   export EXCHANGE_API_KEY=...
   export EXCHANGE_SECRET=...
   ```
3. Run `python main.py`

Supported exchanges: any [ccxt](https://github.com/ccxt/ccxt)-compatible exchange.
