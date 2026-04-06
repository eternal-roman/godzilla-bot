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

# In-memory job store (job_id -> status/result)
_jobs: Dict[str, dict] = {}


@router.post("/backtest", response_model=BacktestStatusResponse)
async def launch_backtest(request: Request, body: BacktestRequest):
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "pending", "result": None, "error": None}

    settings = request.app.state.settings
    asyncio.create_task(_run_backtest(job_id, body, settings))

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
                _jobs[job_id] = {
                    "status": "completed",
                    "result": {
                        "type": "walk_forward",
                        "best_params": wf_result.get("best_params"),
                        "train_summary": wf_result["train_result"].summary() if wf_result.get("train_result") else None,
                        "test_summary": wf_result["test_result"].summary() if wf_result.get("test_result") else None,
                    },
                    "error": None,
                }
            else:
                result = await backtester.run(ohlcv_data, pair=params.pair)
                _jobs[job_id] = {
                    "status": "completed",
                    "result": {
                        "type": "single",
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
                    },
                    "error": None,
                }
        finally:
            await adapter.close()

    except Exception as e:
        logger.error(f"Backtest job {job_id} failed: {e}")
        _jobs[job_id] = {"status": "failed", "result": None, "error": str(e)}
