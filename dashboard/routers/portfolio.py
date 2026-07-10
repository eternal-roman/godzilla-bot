"""Portfolio and positions endpoints."""

from fastapi import APIRouter, Request

from dashboard.schemas import PortfolioResponse, PositionResponse

router = APIRouter()


@router.get("/portfolio", response_model=PortfolioResponse)
async def get_portfolio(request: Request):
    state = request.app.state.event_bus.state

    if not state.portfolio:
        # Empty zeros are valid (public dry-run without balances). Flag via
        # is_profitable=False; UI explains public/no-balance mode.
        return PortfolioResponse(
            total_value_usd=0, cash_usd=0, invested_usd=0,
            unrealized_pnl_usd=0, unrealized_pnl_pct=0,
            is_profitable=False, positions=[],
        )

    positions = [PositionResponse(**p) for p in state.positions]
    return PortfolioResponse(
        **state.portfolio,
        positions=positions,
    )


@router.get("/positions", response_model=list[PositionResponse])
async def get_positions(request: Request):
    state = request.app.state.event_bus.state
    return [PositionResponse(**p) for p in state.positions]
