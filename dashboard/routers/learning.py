"""Learning agent proposal management endpoints."""

from typing import List, Optional
from fastapi import APIRouter, Request, HTTPException

router = APIRouter()


@router.get("/learning/proposals")
async def get_proposals(
    request: Request,
    status: Optional[str] = None,
    agent: Optional[str] = None,
    limit: int = 50,
) -> List[dict]:
    """Return learning agent proposals with optional filters."""
    learning = getattr(request.app.state, 'learning', None)
    if not learning:
        return []

    proposals = await learning.get_pending_proposals()

    if status and status != 'pending':
        db = request.app.state.database
        if agent:
            rows = await db.fetchall(
                "SELECT * FROM learning_proposals WHERE status = ? AND agent_name = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (status, agent, limit),
            )
        else:
            rows = await db.fetchall(
                "SELECT * FROM learning_proposals WHERE status = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            )
        return [dict(r) for r in rows]

    result = []
    for p in proposals[:limit]:
        entry = {
            'id': p.proposal_id,
            'agent_name': p.agent_name,
            'parameter_key': p.parameter_key,
            'current_value': p.current_value,
            'proposed_value': p.proposed_value,
            'confidence': p.confidence,
            'reasoning': p.reasoning,
            'evidence': p.evidence,
            'status': p.status,
            'created_at': p.timestamp,
        }
        if agent and p.agent_name != agent:
            continue
        result.append(entry)
    return result


@router.post("/learning/proposals/{proposal_id}/approve")
async def approve_proposal(request: Request, proposal_id: int) -> dict:
    """Approve a pending proposal (applies the parameter change)."""
    learning = getattr(request.app.state, 'learning', None)
    if not learning:
        raise HTTPException(status_code=503, detail="Learning system not available")
    try:
        await learning.approve_proposal(proposal_id)
        return {"status": "approved", "proposal_id": proposal_id}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/learning/proposals/{proposal_id}/reject")
async def reject_proposal(request: Request, proposal_id: int) -> dict:
    """Reject a pending proposal."""
    learning = getattr(request.app.state, 'learning', None)
    if not learning:
        raise HTTPException(status_code=503, detail="Learning system not available")
    try:
        await learning.reject_proposal(proposal_id)
        return {"status": "rejected", "proposal_id": proposal_id}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
