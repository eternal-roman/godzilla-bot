"""Decision journal endpoints (reads from SQLite)."""

import json

from fastapi import APIRouter, Request, Query
from typing import Optional

from dashboard.schemas import DecisionResponse

router = APIRouter()


@router.get("/decisions", response_model=list[DecisionResponse])
async def get_decisions(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    pair: Optional[str] = None,
    action: Optional[str] = None,
):
    db = request.app.state.database

    where_clauses = []
    params = []

    if pair:
        where_clauses.append("pair = ?")
        params.append(pair)
    if action:
        where_clauses.append("action = ?")
        params.append(action.upper())

    where = ""
    if where_clauses:
        where = "WHERE " + " AND ".join(where_clauses)

    query = f"""
        SELECT * FROM decision_journal
        {where}
        ORDER BY timestamp DESC
        LIMIT ? OFFSET ?
    """
    params.extend([limit, offset])

    rows = await db.fetchall(query, tuple(params))
    result = []
    for r in rows:
        indicators = None
        if r.get("indicators_json"):
            try:
                indicators = json.loads(r["indicators_json"])
            except Exception:
                pass

        risk = None
        if r.get("risk_assessment_json"):
            try:
                risk = json.loads(r["risk_assessment_json"])
            except Exception:
                pass

        # ``dict.get(key, default)`` only returns default for MISSING keys,
        # not for present-but-NULL columns. Coerce each numeric field so
        # NULL values pass schema validation.
        confidence = r.get("confidence")
        price = r.get("price_at_decision")
        portfolio_value = r.get("portfolio_value")
        result.append(DecisionResponse(
            id=r["id"],
            timestamp=r["timestamp"],
            pair=r["pair"],
            action=r["action"],
            confidence=float(confidence) if confidence is not None else 0.0,
            reasoning=r.get("reasoning") or "",
            price=float(price) if price is not None else 0.0,
            portfolio_value=float(portfolio_value) if portfolio_value is not None else 0.0,
            outcome=r.get("outcome"),
            outcome_pnl_usd=r.get("outcome_pnl_usd"),
            outcome_pnl_pct=r.get("outcome_pnl_pct"),
            hold_duration_hours=r.get("outcome_hold_duration_hours"),
            indicators=indicators,
            risk_assessment=risk,
        ))
    return result
