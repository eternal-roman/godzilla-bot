"""Trade history endpoints (reads from SQLite)."""

from fastapi import APIRouter, Request, Query
from decimal import Decimal

from dashboard.schemas import TradeResponse

router = APIRouter()


@router.get("/trades", response_model=list[TradeResponse])
async def get_trades(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    db = request.app.state.database
    rows = await db.fetchall(
        "SELECT * FROM trades ORDER BY created_at DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    result = []
    for r in rows:
        fee_cost = r.get("fee_cost")
        result.append(TradeResponse(
            id=r["id"],
            pair=f"{r['pair_base']}/{r['pair_quote']}",
            side=r["side"],
            quantity=float(r["quantity"]),
            price=float(r["price"]),
            order_type=r["order_type"],
            status=r["status"],
            created_at=r["created_at"],
            executed_at=r.get("executed_at"),
            executed_price=r.get("executed_price"),
            stop_loss=r.get("stop_loss"),
            take_profit=r.get("take_profit"),
            fee_cost=Decimal(str(fee_cost)) if fee_cost is not None else Decimal('0'),
        ))
    return result
