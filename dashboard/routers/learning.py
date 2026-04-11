"""Learning agent proposal management endpoints."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Request, HTTPException

logger = logging.getLogger(__name__)

router = APIRouter()


def _row_to_proposal(row) -> dict:
    """Normalize a learning_proposals DB row into the structured dict shape."""
    d = dict(row)
    return {
        'id': d.get('id') or d.get('proposal_id'),
        'agent_name': d.get('agent_name'),
        'parameter_key': d.get('parameter_key'),
        'current_value': d.get('current_value'),
        'proposed_value': d.get('proposed_value'),
        'confidence': d.get('confidence'),
        'reasoning': d.get('reasoning'),
        'evidence': d.get('evidence'),
        'status': d.get('status'),
        'created_at': d.get('created_at'),
    }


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
        return [_row_to_proposal(r) for r in rows]

    proposals = await learning.get_pending_proposals()

    result = []
    for p in proposals:
        if agent and p.agent_name != agent:
            continue
        result.append({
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
        })
    # Slice AFTER filtering so `agent` filter is honored
    return result[:limit]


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
        logger.warning(f"Learning proposal {proposal_id} approve failed: {e}")
        raise HTTPException(status_code=404, detail="Proposal not found")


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
        logger.warning(f"Learning proposal {proposal_id} reject failed: {e}")
        raise HTTPException(status_code=404, detail="Proposal not found")
