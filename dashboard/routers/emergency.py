"""Emergency stop endpoint — kill switch for the trading bot."""

import logging
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()


class EmergencyStopRequest(BaseModel):
    close_positions: bool = False


class EmergencyStopResponse(BaseModel):
    status: str
    message: str
    positions_closed: int = 0


@router.post("/emergency-stop", response_model=EmergencyStopResponse)
async def emergency_stop(request: Request, body: EmergencyStopRequest):
    """Immediately halt all trading. Optionally close all open positions.

    This is the kill switch. Once triggered, the bot enters 'halted' state
    and will not execute new trades until manually restarted.
    """
    orchestrator = getattr(request.app.state, 'orchestrator', None)
    event_bus = getattr(request.app.state, 'event_bus', None)

    if not orchestrator:
        raise HTTPException(status_code=503, detail="Orchestrator not available")

    monitor = orchestrator._monitor
    positions_closed = 0

    # Halt the position monitor (same as circuit breaker). Setting
    # ``_running = False`` tells the next loop iteration to stop, but does
    # NOT interrupt an in-progress cycle -- the PositionMonitor.halt()
    # call above is what actually blocks new entries in the current
    # cycle via the ``is_halted`` gate each strategy branch checks.
    monitor.halt(getattr(orchestrator, '_last_portfolio_value', 0.0))
    orchestrator._running = False

    logger.warning("[EMERGENCY STOP] Kill switch activated via dashboard")

    if body.close_positions:
        dry_run = orchestrator._settings.trading.mode == 'dry_run'
        try:
            open_positions = await orchestrator._position_repo.find_open_positions()
            for pos in open_positions:
                if dry_run:
                    logger.info(
                        f"[EMERGENCY STOP] Would close {pos.asset} "
                        f"(dry run — no real order sent)"
                    )
                    positions_closed += 1
                else:
                    try:
                        sym = pos.trading_pair_symbol
                        mid = await orchestrator._exchange.fetch_mid_price(sym)
                        if mid > 0:
                            slip = getattr(
                                orchestrator._settings.trading,
                                'max_emergency_slippage_pct', 0.0,
                            ) or getattr(
                                orchestrator._settings.trading,
                                'max_market_slippage_pct', 0.0,
                            )
                            if not slip:
                                # Fall back to the risk config if trading
                                # config doesn't carry a slippage bound.
                                slip = getattr(
                                    orchestrator._settings.risk,
                                    'max_emergency_slippage_pct', 0.0,
                                ) or getattr(
                                    orchestrator._settings.risk,
                                    'max_market_slippage_pct', 0.0,
                                )
                            if not slip:
                                # Last-resort hardcoded bound. Log loudly
                                # so operators know to configure this.
                                slip = 2.0
                                logger.warning(
                                    "[EMERGENCY STOP] No slippage bound "
                                    "configured — falling back to 2.0%. "
                                    "Set risk.max_emergency_slippage_pct "
                                    "in config.json to silence this warning."
                                )
                            await orchestrator._exchange.execute_slippage_capped_remainder(
                                sym, 'sell', float(pos.quantity.value), slip,
                            )
                            positions_closed += 1
                            logger.warning(
                                f"[EMERGENCY STOP] Closed {pos.asset} at market"
                            )
                    except Exception as e:
                        logger.error(
                            f"[EMERGENCY STOP] Failed to close {pos.asset}: {e}"
                        )
        except Exception as e:
            logger.error(f"[EMERGENCY STOP] Error fetching positions: {e}")

    # Broadcast halt event
    if event_bus:
        await event_bus.publish("circuit_breaker", {
            "reason": "manual_kill_switch",
            "positions_closed": positions_closed,
        })

    msg = "Trading halted"
    if body.close_positions:
        msg += f", {positions_closed} position(s) closed"

    return EmergencyStopResponse(
        status="halted",
        message=msg,
        positions_closed=positions_closed,
    )
