"""Backtest endpoints — launch async backtests and retrieve results."""

import asyncio
import os
import uuid
import logging
from typing import Dict

from fastapi import APIRouter, Request

from dashboard.schemas import BacktestRequest, BacktestStatusResponse

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory job store (job_id -> status/result), capped at 50 entries
_MAX_JOBS = 50
_jobs: Dict[str, dict] = {}

# Retain references to in-flight background tasks so they are not
# garbage-collected mid-run (asyncio only keeps weak refs to tasks).
_pending_tasks: set = set()


@router.post("/backtest", response_model=BacktestStatusResponse)
async def launch_backtest(request: Request, body: BacktestRequest):
    job_id = str(uuid.uuid4())[:8]
    # Evict oldest FINISHED jobs if at capacity. Never evict a job that
    # is still running or pending -- otherwise an in-flight task would
    # later re-populate the dict and exceed _MAX_JOBS.
    while len(_jobs) >= _MAX_JOBS:
        evicted = False
        for key in list(_jobs.keys()):
            if _jobs[key].get('status') in ('completed', 'failed'):
                del _jobs[key]
                evicted = True
                break
        if not evicted:
            # All jobs are in-flight; don't evict anything, just reject
            # the new one with a busy status.
            return BacktestStatusResponse(
                job_id=job_id,
                status='failed',
                error='Backtest queue full; try again shortly.',
            )
    _jobs[job_id] = {"status": "pending", "result": None, "error": None}

    settings = request.app.state.settings
    task = asyncio.create_task(_run_backtest(job_id, body, settings))
    _pending_tasks.add(task)
    task.add_done_callback(_pending_tasks.discard)

    return BacktestStatusResponse(job_id=job_id, status="pending")


@router.get("/backtest/{job_id}", response_model=BacktestStatusResponse)
async def get_backtest_status(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        return BacktestStatusResponse(
            job_id=job_id, status="not_found",
            error="Job not found",
        )
    return BacktestStatusResponse(
        job_id=job_id,
        status=job["status"],
        result=job.get("result"),
        error=job.get("error"),
    )


def _safe_number(value) -> float:
    """Coerce a numeric value to a JSON-safe float.

    Python ``float('inf')`` / ``float('nan')`` serialise to the literal
    tokens ``Infinity`` / ``NaN`` in ``json.dumps`` which is invalid JSON
    and breaks the frontend ``JSON.parse``. Cap at 999.99 / 0.0.
    """
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    if f != f:  # NaN
        return 0.0
    if f == float('inf'):
        return 999.99
    if f == float('-inf'):
        return -999.99
    return f


def _serialize_backtest_result(result) -> dict:
    """Convert a BacktestResult into a JSON-safe dict with all metrics."""
    return {
        "summary": result.summary(),
        "initial_capital": _safe_number(result.initial_capital),
        "final_capital": _safe_number(result.final_capital),
        "total_return_pct": _safe_number(result.total_pnl_pct),
        "total_trades": result.total_trades,
        "win_count": result.winning_trades,
        "loss_count": result.losing_trades,
        "win_rate": _safe_number(result.win_rate),
        "profit_factor": _safe_number(result.profit_factor),
        "max_drawdown_pct": _safe_number(result.max_drawdown_pct),
        "sharpe_ratio": _safe_number(result.sharpe_ratio),
        "equity_curve": [_safe_number(x) for x in (result.equity_curve or [])],
        "strategy_distribution": result.strategy_distribution,
    }


async def _run_backtest(job_id: str, params: BacktestRequest, settings):
    """Execute a backtest in a background task."""
    _jobs[job_id]["status"] = "running"
    try:
        from exchange.kraken_adapter import KrakenExchangeAdapter
        from services.backtester import Backtester

        api_key = os.getenv('KRAKEN_API_KEY', '')
        api_secret = os.getenv('KRAKEN_SECRET_KEY', '')
        adapter = KrakenExchangeAdapter(api_key, api_secret)

        try:
            await adapter.initialize(require_auth=False)
            ohlcv_data = await adapter.fetch_ohlcv_paginated(
                symbol=params.pair,
                timeframe='1h',
                total_bars=params.bars,
            )

            if not ohlcv_data:
                _jobs[job_id] = {
                    "status": "failed",
                    "result": None,
                    "error": "No OHLCV data returned from exchange",
                }
                return

            if len(ohlcv_data) < Backtester.MIN_LOOKBACK:
                _jobs[job_id] = {
                    "status": "failed",
                    "result": None,
                    "error": (
                        f"Insufficient data: {len(ohlcv_data)} bars "
                        f"(need at least {Backtester.MIN_LOOKBACK}). "
                        f"Increase the Bars setting."
                    ),
                }
                return

            backtester = Backtester(
                risk_config=settings.risk,
                initial_capital=params.capital,
            )

            if params.optimize:
                wf_result = await backtester.walk_forward_optimize(
                    ohlcv_data, pair=params.pair,
                )
                if not wf_result.get("best_params"):
                    _jobs[job_id] = {
                        "status": "failed",
                        "result": None,
                        "error": "Insufficient data for walk-forward optimization",
                    }
                    return

                train = wf_result["train_result"]
                test = wf_result["test_result"]
                if train.sharpe_ratio > 0:
                    overfitting = test.sharpe_ratio < train.sharpe_ratio * 0.5
                else:
                    overfitting = test.sharpe_ratio < train.sharpe_ratio
                _jobs[job_id] = {
                    "status": "completed",
                    "result": {
                        "type": "walk_forward",
                        "best_params": wf_result["best_params"],
                        "overfitting_warning": overfitting,
                        "train": _serialize_backtest_result(train),
                        "test": _serialize_backtest_result(test),
                        "all_results": [
                            {"params": p, "sharpe": s}
                            for p, s in wf_result.get("all_results", [])
                        ],
                    },
                    "error": None,
                }
            else:
                result = await backtester.run(ohlcv_data, pair=params.pair)
                _jobs[job_id] = {
                    "status": "completed",
                    "result": {
                        "type": "single",
                        **_serialize_backtest_result(result),
                    },
                    "error": None,
                }
        finally:
            await adapter.close()

    except ValueError as e:
        # Expected user-facing errors (e.g. insufficient bars from run()).
        _jobs[job_id] = {
            "status": "failed",
            "result": None,
            "error": str(e),
        }
    except Exception as e:
        logger.error(f"Backtest job {job_id} failed: {e}", exc_info=True)
        _jobs[job_id] = {
            "status": "failed",
            "result": None,
            "error": "Backtest failed — see server logs for details",
        }
