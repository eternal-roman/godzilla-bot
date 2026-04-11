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
    # Evict oldest jobs if at capacity
    while len(_jobs) >= _MAX_JOBS:
        oldest = next(iter(_jobs))
        del _jobs[oldest]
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


def _serialize_backtest_result(result) -> dict:
    """Convert a BacktestResult into a JSON-safe dict with all metrics."""
    return {
        "summary": result.summary(),
        "initial_capital": result.initial_capital,
        "final_capital": result.final_capital,
        "total_return_pct": result.total_pnl_pct,
        "total_trades": result.total_trades,
        "win_count": result.winning_trades,
        "loss_count": result.losing_trades,
        "win_rate": result.win_rate,
        "profit_factor": result.profit_factor,
        "max_drawdown_pct": result.max_drawdown_pct,
        "sharpe_ratio": result.sharpe_ratio,
        "equity_curve": result.equity_curve,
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
                _jobs[job_id] = {"status": "failed", "error": "No OHLCV data returned"}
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
                overfitting = (
                    test.sharpe_ratio < train.sharpe_ratio * 0.5
                    if train.sharpe_ratio > 0 else False
                )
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

    except Exception as e:
        logger.error(f"Backtest job {job_id} failed: {e}", exc_info=True)
        _jobs[job_id] = {
            "status": "failed",
            "result": None,
            "error": "Backtest failed — see server logs for details",
        }
