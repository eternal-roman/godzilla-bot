# SatStack Engine — Accumulation Strategy

## Overview

SatStack Engine is a **zone-weighted Bitcoin accumulation bot** that buys BTC in
increasing size as price falls further below a chosen reference level. The core
philosophy is systematic, conviction-based DCA with built-in anti-FOMO discipline.

---

## Reference Price

The **reference price** is the anchor for all zone thresholds. Good choices:

| Anchor | Rationale |
|---|---|
| Recent ATH | Buys relative to all-time highs; natural human reference point |
| 200-day MA | Trend filter; buys only in macro undervaluation |
| Manual level | Set based on your own valuation model |

> Default in `config.json`: `$100,000` (approx 2024–2025 ATH range)

---

## Zone Ladder

| Zone | Discount from Reference | Buy Weight | USD (base $50) |
|------|------------------------|------------|----------------|
| Z1   | 0 – 5%                 | 1×         | $50            |
| Z2   | 5 – 10%                | 2×         | $100           |
| Z3   | 10 – 15%               | 3×         | $150           |
| Z4   | 15 – 25%               | 5×         | $250           |
| Z5   | 25 – 50%               | 8×         | $400           |

Weights are multiplicative on `base_order_usd`. Adjust both in `config.json`
and `satstack_engine/zones.py` to fit your capital and risk tolerance.

---

## Execution Rules

1. **One order per trigger** — bot polls on a fixed interval and places at most
   one order per cycle.
2. **No sells** — pure accumulation; this bot never reduces the position.
3. **Market orders** — prioritises fill certainty over price precision.
4. **Dry-run first** — always test with `"dry_run": true` before going live.

---

## Capital Management

- Size `base_order_usd` so that a full Z5 storm (8×) is still comfortable:
  `max_single_order = base_order_usd × 8`
- Keep a reserve: don't deploy 100% of capital via the bot. Hold 20–30% for
  manual buys during black-swan events outside the zone ladder.

---

## Risk Factors

- **No stop-loss** — intentional. The thesis is BTC recovers long-term.
- **Exchange risk** — use regulated exchanges; withdraw to self-custody.
- **Reference drift** — re-evaluate the reference price periodically (e.g.,
  quarterly) as new ATHs are established.
- **Regulatory risk** — ensure compliance with local laws before live trading.

---

## Backtesting Notes

Run `python -m pytest tests/` (once tests are added) with historical price CSV
data to validate zone performance across different market cycles (2018–2019,
2021–2022 drawdowns are good benchmarks).
