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

    return PerformanceResponse(
        total_trades=row.get("total_trades", 0),
        win_count=row.get("win_count", 0),
        loss_count=row.get("loss_count", 0),
        win_rate=row.get("win_rate", 0),
        avg_win_pct=row.get("avg_win_pct", 0),
        avg_loss_pct=row.get("avg_loss_pct", 0),
        expectancy=row.get("expectancy", 0),
        profit_factor=row.get("profit_factor", 0),
        max_drawdown_pct=row.get("max_drawdown_pct", 0),
        sharpe_estimate=row.get("sharpe_estimate", 0),
        best_pair=row.get("best_pair"),
        worst_pair=row.get("worst_pair"),
    )
