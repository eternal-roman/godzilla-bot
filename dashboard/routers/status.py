"""Bot status endpoint."""

from datetime import datetime, timezone

from fastapi import APIRouter, Request

from dashboard.schemas import StatusResponse

router = APIRouter()


@router.get("/status", response_model=StatusResponse)
async def get_status(request: Request):
    bus = request.app.state.event_bus
    ws = request.app.state.ws_manager
    state = bus.state

    uptime = 0.0
    if state.started_at:
        try:
            started = datetime.fromisoformat(state.started_at)
            uptime = (datetime.now(timezone.utc) - started).total_seconds()
        except Exception:
            pass

    return StatusResponse(
        bot_status=state.bot_status,
        mode=state.mode,
        cycle_count=state.cycle_count,
        ws_connected=state.ws_connected,
        started_at=state.started_at,
        uptime_seconds=uptime,
        client_count=ws.client_count,
    )
