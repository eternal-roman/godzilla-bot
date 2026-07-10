"""Books / shadow ledger status (Phase 7)."""

from fastapi import APIRouter, Request
from pydantic import BaseModel
from typing import Optional

router = APIRouter()


class AccountingSnapshot(BaseModel):
    audit_hash: Optional[str] = None
    posted_fills: int = 0
    equation_ok: bool = False
    available: bool = False
    message: str = ""


@router.get("/accounting/snapshot", response_model=AccountingSnapshot)
async def accounting_snapshot(request: Request):
    """Return shadow ledger snapshot if orchestrator exposes one."""
    orch = getattr(request.app.state, "orchestrator", None)
    if orch is None:
        # try event bus / bot handle
        bus = getattr(request.app.state, "event_bus", None)
        orch = getattr(bus, "orchestrator", None) if bus else None
    shadow = getattr(orch, "_shadow", None) if orch else None
    if shadow is None:
        return AccountingSnapshot(
            available=False,
            message="Shadow ledger not available (bot not running or not wired)",
        )
    snap = shadow.snapshot()
    return AccountingSnapshot(
        audit_hash=snap.get("audit_hash"),
        posted_fills=int(snap.get("posted_fills") or 0),
        equation_ok=bool(snap.get("equation_ok")),
        available=True,
        message="ok",
    )
