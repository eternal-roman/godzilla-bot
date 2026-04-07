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

    kraken_ws = False
    halted = False
    orchestrator = getattr(request.app.state, 'orchestrator', None)
    if orchestrator is not None:
        wf = getattr(orchestrator, '_ws_feed', None)
        kraken_ws = bool(wf and wf.connected)
        halted = bool(getattr(orchestrator, '_monitor', None) and orchestrator._monitor.is_halted)

    return StatusResponse(
        bot_status=state.bot_status,
        mode=state.mode,
        cycle_count=state.cycle_count,
        ws_connected=state.ws_connected,
        kraken_market_ws_connected=kraken_ws,
        trading_halted=halted,
        started_at=state.started_at,
        uptime_seconds=uptime,
        client_count=ws.client_count,
    )
