"""Log entries endpoint."""

from fastapi import APIRouter, Request, Query
from typing import Optional

from dashboard.schemas import LogEntryResponse

router = APIRouter()


@router.get("/logs", response_model=list[LogEntryResponse])
async def get_logs(
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    level: Optional[str] = None,
):
    state = request.app.state.event_bus.state
    logs = state.logs

    if level:
        level_upper = level.upper()
        logs = [l for l in logs if l["level"] == level_upper]

    # Return most recent entries
    return [LogEntryResponse(**l) for l in logs[-limit:]]
