"""Performance metrics endpoint."""

from fastapi import APIRouter, Request

from dashboard.schemas import PerformanceResponse

router = APIRouter()


@router.get("/performance", response_model=PerformanceResponse)
async def get_performance(request: Request):
    state = request.app.state.event_bus.state

    if state.performance:
        return PerformanceResponse(**state.performance)

    # Fallback: read latest from DB
    db = request.app.state.database
    row = await db.fetchone(
        "SELECT * FROM performance_metrics ORDER BY timestamp DESC LIMIT 1"
    )

    if not row:
        return PerformanceResponse()

    # DB columns may be NULL; ``dict.get`` returns None for present-but-null
    # keys which would fail pydantic validation on required float fields.
    # Coerce with ``or 0`` so NULLs flow through as 0.
    def _num(key: str) -> float:
        v = row.get(key)
        return float(v) if v is not None else 0.0

    return PerformanceResponse(
        total_trades=int(row.get("total_trades") or 0),
        win_count=int(row.get("win_count") or 0),
        loss_count=int(row.get("loss_count") or 0),
        win_rate=_num("win_rate"),
        avg_win_pct=_num("avg_win_pct"),
        avg_loss_pct=_num("avg_loss_pct"),
        expectancy=_num("expectancy"),
        profit_factor=_num("profit_factor"),
        max_drawdown_pct=_num("max_drawdown_pct"),
        sharpe_estimate=_num("sharpe_estimate"),
        best_pair=row.get("best_pair"),
        worst_pair=row.get("worst_pair"),
    )
