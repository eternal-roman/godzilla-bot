#!/usr/bin/env python3
"""Phase-0 accounting snapshot: books vs simple aggregates (offline).

Usage:
  python scripts/accounting_snapshot.py [--db data/godzillabot.db]

Does not call the exchange. Prints open positions, trade counts, and
fee-schedule starter rates for operator diffing.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

# Allow running from repo root
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.fee_calculator import get_fee_rates, STARTER_ROUND_TRIP_FEE_PCT  # noqa: E402
from decimal import Decimal  # noqa: E402


def snapshot_sqlite(db_path: str) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    open_pos = cur.execute(
        "SELECT asset, quantity, entry_price, quote_currency FROM positions WHERE is_closed = 0"
    ).fetchall()
    n_trades = cur.execute("SELECT COUNT(*) AS c FROM trades WHERE status = 'EXECUTED'").fetchone()['c']
    cols = {r[1] for r in cur.execute("PRAGMA table_info(trades)").fetchall()}
    if 'venue_trade_id' in cols:
        n_venue = cur.execute(
            "SELECT COUNT(*) AS c FROM trades WHERE venue_trade_id IS NOT NULL"
        ).fetchone()['c']
    else:
        n_venue = None  # migration not applied yet
    conn.close()
    return {
        'open_positions': [dict(r) for r in open_pos],
        'executed_trades': n_trades,
        'trades_with_venue_id': n_venue,
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--db', default=str(ROOT / 'data' / 'godzillabot.db'))
    args = p.parse_args()
    rates = get_fee_rates(Decimal('0'))
    print('=== Fee authority (starter) ===')
    print(f'  maker={rates.maker} taker={rates.taker} RT%={STARTER_ROUND_TRIP_FEE_PCT}')
    # Phase 7: empty shadow period hash (kernel present)
    try:
        from services.accounting.ledger_bridge import ShadowLedger
        sh = ShadowLedger().snapshot()
        print(f"=== Shadow kernel ===\n  empty_audit_hash={sh['audit_hash'][:16]}… equation={sh['equation_ok']}")
    except Exception as e:
        print(f'=== Shadow kernel unavailable: {e}')
    path = Path(args.db)
    if not path.exists():
        print(f'DB not found: {path}')
        return 1
    snap = snapshot_sqlite(str(path))
    print('=== Books snapshot ===')
    print(f"  executed_trades={snap['executed_trades']} with_venue_id={snap['trades_with_venue_id']}")
    print(f"  open_positions={len(snap['open_positions'])}")
    for pos in snap['open_positions']:
        print(f"    {pos['asset']}: qty={pos['quantity']} entry={pos['entry_price']} {pos.get('quote_currency')}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
