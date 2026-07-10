"""Parameter store management endpoints."""

import logging
from typing import Any, Optional
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()


class ParameterUpdateRequest(BaseModel):
    value: Any
    reason: str = ''


@router.get("/parameters")
async def get_all_parameters(request: Request) -> dict:
    """Return all current parameter values."""
    param_store = getattr(request.app.state, 'param_store', None)
    if not param_store:
        return {"parameters": {}, "error": "Parameter store not available"}
    all_params = await param_store.get_all()
    return {"parameters": all_params}


@router.get("/parameters/defaults")
async def get_defaults(request: Request) -> dict:
    """Return compiled default parameter values."""
    from services.parameter_store import ParameterStore
    return {"defaults": ParameterStore.get_defaults()}


@router.get("/parameters/history")
async def get_parameter_history(
    request: Request,
    key: Optional[str] = None,
    limit: int = 50,
) -> list:
    """Return parameter change audit trail."""
    param_store = getattr(request.app.state, 'param_store', None)
    if not param_store:
        return []
    changes = await param_store.get_history(key=key, limit=limit)
    return [
        {
            'change_id': c.change_id,
            'parameter_key': c.parameter_key,
            'old_value': c.old_value,
            'new_value': c.new_value,
            'changed_by': c.changed_by,
            'reason': c.reason,
            'timestamp': c.timestamp,
        }
        for c in changes
    ]


@router.put("/parameters/{key:path}")
async def update_parameter(
    request: Request, key: str, body: ParameterUpdateRequest,
) -> dict:
    """Update a single parameter value."""
    param_store = getattr(request.app.state, 'param_store', None)
    if not param_store:
        raise HTTPException(status_code=503, detail="Parameter store not available")
    try:
        # `changed_by` is hardcoded: the optional bearer-token auth has no
        # per-user identity, so we attribute all dashboard writes to a
        # single synthetic actor. Add real user tracking if/when a login
        # system is introduced.
        change = await param_store.set(
            key, body.value,
            changed_by='dashboard_user',
            reason=body.reason,
        )
        return {
            'status': 'updated',
            'parameter_key': change.parameter_key,
            'old_value': change.old_value,
            'new_value': change.new_value,
            'change_id': change.change_id,
        }
    except KeyError as e:
        logger.warning(f"Parameter update failed for key={key!r}: {e}")
        raise HTTPException(status_code=404, detail="Parameter not found")


@router.post("/parameters/rollback/{change_id}")
async def rollback_parameter(request: Request, change_id: int) -> dict:
    """Rollback a specific parameter change."""
    param_store = getattr(request.app.state, 'param_store', None)
    if not param_store:
        raise HTTPException(status_code=503, detail="Parameter store not available")
    try:
        change = await param_store.rollback(change_id)
        return {
            'status': 'rolled_back',
            'parameter_key': change.parameter_key,
            'restored_value': change.new_value,
            'change_id': change.change_id,
        }
    except ValueError as e:
        logger.warning(f"Parameter rollback failed for change_id={change_id}: {e}")
        raise HTTPException(status_code=404, detail="Change not found")
