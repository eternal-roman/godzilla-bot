"""Order lifecycle persistence (Phase 6 foundation).

States: INTENT → SUBMITTED → PARTIAL → FILLED | CANCELED | FAILED
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

VALID_STATES = frozenset({
    "INTENT", "SUBMITTED", "PARTIAL", "FILLED", "CANCELED", "FAILED",
})


class OrderLifecycleStore:
    def __init__(self, db):
        self._db = db

    async def ensure_schema(self) -> None:
        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS order_lifecycle (
                client_order_id TEXT PRIMARY KEY,
                venue_order_id TEXT,
                pair TEXT NOT NULL,
                side TEXT NOT NULL,
                state TEXT NOT NULL,
                quantity REAL,
                filled_qty REAL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                meta_json TEXT
            )
        """)
        await self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_lifecycle_state "
            "ON order_lifecycle(state)"
        )
        await self._db.commit()

    async def upsert(
        self,
        client_order_id: str,
        pair: str,
        side: str,
        state: str,
        quantity: Optional[float] = None,
        filled_qty: Optional[float] = None,
        venue_order_id: Optional[str] = None,
    ) -> None:
        if state not in VALID_STATES:
            raise ValueError(f"invalid lifecycle state {state}")
        now = datetime.now(timezone.utc).isoformat()
        existing = await self._db.fetchone(
            "SELECT client_order_id FROM order_lifecycle WHERE client_order_id = ?",
            (client_order_id,),
        )
        if existing:
            await self._db.execute(
                """UPDATE order_lifecycle SET
                   state = ?, venue_order_id = COALESCE(?, venue_order_id),
                   filled_qty = COALESCE(?, filled_qty),
                   quantity = COALESCE(?, quantity),
                   updated_at = ?
                 WHERE client_order_id = ?""",
                (state, venue_order_id, filled_qty, quantity, now, client_order_id),
            )
        else:
            await self._db.execute(
                """INSERT INTO order_lifecycle
                   (client_order_id, venue_order_id, pair, side, state,
                    quantity, filled_qty, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    client_order_id, venue_order_id, pair, side, state,
                    quantity, filled_qty or 0.0, now, now,
                ),
            )
        await self._db.commit()

    async def get(self, client_order_id: str) -> Optional[Dict[str, Any]]:
        row = await self._db.fetchone(
            "SELECT * FROM order_lifecycle WHERE client_order_id = ?",
            (client_order_id,),
        )
        return dict(row) if row else None
