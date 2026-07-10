"""Normalized fill events for accounting (bridge to ledger shadow)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class FillEvent:
    """Single economic fill — venue-deduped identity + exact string amounts."""

    venue: str
    venue_trade_id: str
    base: str
    quote: str
    side: str  # 'buy' | 'sell'
    quantity: str  # Decimal string
    price: str
    fee: str
    fee_currency: str
    effective_at: str  # ISO-8601
    venue_order_id: Optional[str] = None
    client_order_id: Optional[str] = None
    local_trade_id: Optional[str] = None

    def notional_quote(self) -> Decimal:
        return Decimal(self.quantity) * Decimal(self.price)

    @classmethod
    def from_trade_entity(cls, trade: Any, venue: str = 'KRAKEN') -> 'FillEvent':
        """Build from core.entities.Trade."""
        exec_price = trade.executed_price or trade.price
        fee_ccy = getattr(trade, 'fee_currency', None) or trade.pair.quote
        venue_tid = getattr(trade, 'venue_trade_id', None) or str(trade.id)
        ts = trade.executed_at or trade.created_at or datetime.now(timezone.utc)
        if hasattr(ts, 'isoformat'):
            ts_s = ts.isoformat()
        else:
            ts_s = str(ts)
        return cls(
            venue=venue,
            venue_trade_id=str(venue_tid),
            base=trade.pair.base,
            quote=trade.pair.quote,
            side=trade.side.value.lower() if hasattr(trade.side, 'value') else str(trade.side).lower(),
            quantity=str(trade.quantity.value),
            price=str(exec_price.value),
            fee=str(Decimal(str(getattr(trade, 'fee_cost', 0) or 0))),
            fee_currency=str(fee_ccy).upper(),
            effective_at=ts_s,
            venue_order_id=getattr(trade, 'venue_order_id', None),
            client_order_id=getattr(trade, 'client_order_id', None),
            local_trade_id=str(trade.id),
        )

    @classmethod
    def from_ccxt_trade(cls, t: Dict[str, Any], venue: str = 'KRAKEN') -> 'FillEvent':
        symbol = t.get('symbol') or ''
        base, quote = symbol.split('/') if '/' in symbol else (symbol, 'USD')
        fee_info = t.get('fee') or {}
        fee_cost = fee_info.get('cost', 0) if isinstance(fee_info, dict) else 0
        fee_ccy = (fee_info.get('currency') if isinstance(fee_info, dict) else None) or quote
        ts = t.get('timestamp')
        if ts:
            effective = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()
        else:
            effective = datetime.now(timezone.utc).isoformat()
        price = t.get('average') or t.get('price') or 0
        return cls(
            venue=venue,
            venue_trade_id=str(t.get('id') or ''),
            base=base,
            quote=quote,
            side=str(t.get('side', '')).lower(),
            quantity=str(t.get('amount') or 0),
            price=str(price),
            fee=str(fee_cost or 0),
            fee_currency=str(fee_ccy).upper(),
            effective_at=effective,
            venue_order_id=str(t.get('order') or t.get('order_id') or '') or None,
        )
