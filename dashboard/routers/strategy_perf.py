"""Strategy performance and regime state endpoints."""

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/strategy/performance")
async def get_strategy_performance(request: Request) -> dict:
    """Return per-strategy performance breakdown."""
    journal = getattr(request.app.state, 'orchestrator', None)
    if not journal:
        return {"strategies": {}}

    try:
        journal_service = journal._journal
        stats = await journal_service.get_per_strategy_stats()
        return {"strategies": stats}
    except Exception as e:
        return {"strategies": {}, "error": str(e)}


@router.get("/strategy/ensemble-weights")
async def get_ensemble_weights(request: Request) -> dict:
    """Return current signal ensemble weights."""
    orchestrator = getattr(request.app.state, 'orchestrator', None)
    if not orchestrator:
        return {"weights": {}}

    try:
        weights = orchestrator._ensemble.get_weights()
        return {"weights": weights}
    except Exception:
        return {"weights": {}}


@router.get("/strategy/parameters")
async def get_strategy_parameters(request: Request) -> dict:
    """Return current strategy-related parameters from the store."""
    param_store = getattr(request.app.state, 'param_store', None)
    if not param_store:
        return {"parameters": {}}

    snapshot = param_store.snapshot()
    strategy_params = {
        k: v for k, v in snapshot.items()
        if k.startswith('strategy.') or k.startswith('risk.')
    }
    return {"parameters": strategy_params}
