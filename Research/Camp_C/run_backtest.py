"""Run Camp_C (MVRV-gated) backtest. Optional on_chain_daily.csv with mvrv.
Set RESEARCH_ROUND=3 for grid-only mode (Round 3)."""

import csv
import json
import logging
import math
import os
import sys
from pathlib import Path

CAMP_DIR = Path(__file__).resolve().parent
RESEARCH_DIR = CAMP_DIR.parent
if str(CAMP_DIR) not in sys.path:
    sys.path.insert(0, str(CAMP_DIR))
if str(RESEARCH_DIR) not in sys.path:
    sys.path.insert(0, str(RESEARCH_DIR))

from data_fetcher import get_data_dir, load_ohlcv_from_csv, run_fetch_and_save
from death_cross_truncate import truncate_ohlcv_to_last_death_cross
from backtester import Backtester, BacktestResult

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

INITIAL_CAPITAL = 10000.0
PAIR = "BTC/USD"


def _align_on_chain_to_4h(ohlcv: list, daily_path: Path) -> tuple:
    """Build (supply_series, mvrv_series) aligned to 4h bars. Returns ([], []) if no mvrv column."""
    import datetime
    rows = []
    with open(daily_path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        fieldnames = r.fieldnames or []
        for row in r:
            try:
                d = row.get("date", "").strip()
                s = row.get("supply_in_profit_pct", "")
                m = row.get("mvrv", "")
                if d:
                    supply = float(s) if s != "" else None
                    mvrv = float(m) if m != "" else None
                    rows.append((d, supply, mvrv))
            except (ValueError, KeyError):
                continue
    if not rows:
        return ([], [])
    rows.sort(key=lambda x: x[0])
    supply_by_date = {r[0]: r[1] for r in rows}
    mvrv_by_date = {r[0]: r[2] for r in rows}
    dates_sorted = sorted(supply_by_date.keys())
    supply_out = []
    mvrv_out = []
    last_supply = None
    last_mvrv = None
    for c in ohlcv:
        ts_ms = int(c[0])
        dt = datetime.datetime.fromtimestamp(ts_ms / 1000.0, tz=datetime.timezone.utc)
        d_str = dt.strftime("%Y-%m-%d")
        idx = None
        for i, d in enumerate(dates_sorted):
            if d <= d_str:
                idx = i
            else:
                break
        if idx is not None:
            last_supply = supply_by_date[dates_sorted[idx]]
            last_mvrv = mvrv_by_date.get(dates_sorted[idx])
        supply_out.append(last_supply if last_supply is not None else float("nan"))
        mvrv_out.append(last_mvrv if last_mvrv is not None else float("nan"))
    return (supply_out, mvrv_out)


def main() -> BacktestResult:
    data_dir = get_data_dir()
    ohlcv_path = data_dir / "ohlcv_4h.csv"
    if not ohlcv_path.exists():
        logger.info("No OHLCV data found. Fetching from Kraken...")
        run_fetch_and_save()
    ohlcv = load_ohlcv_from_csv()
    if not ohlcv:
        raise RuntimeError("Failed to load OHLCV from %s" % ohlcv_path)
    mvrv_series = None
    on_chain_path = data_dir / "on_chain_daily.csv"
    if on_chain_path.exists():
        _, mvrv_series = _align_on_chain_to_4h(ohlcv, on_chain_path)
        if any(m == m for m in mvrv_series):
            logger.info("Loaded on-chain MVRV for Camp_C.")
        else:
            mvrv_series = None
    else:
        logger.info("No on_chain_daily.csv; running without MVRV (regime-only behavior).")
    n_before = len(ohlcv)
    ohlcv, start_idx, end_idx = truncate_ohlcv_to_last_death_cross(ohlcv)
    if mvrv_series is not None and len(mvrv_series) == n_before:
        mvrv_series = mvrv_series[start_idx : end_idx + 1]
    grid_only = os.environ.get("RESEARCH_ROUND") == "3"
    segment_mode = os.environ.get("SEGMENT_MODE") or None
    if segment_mode and segment_mode not in ("trend_following", "mean_reversion", "accumulation", "grid_trading"):
        segment_mode = None
    logger.info("After death-cross truncation: %d bars. Running Camp_C (MVRV-gated) backtest...%s", len(ohlcv), " [grid-only]" if grid_only else "")
    backtester = Backtester(initial_capital=INITIAL_CAPITAL)
    result = backtester.run(
        ohlcv,
        pair=PAIR,
        risk_per_trade_pct=0.02,
        stop_loss_atr_mult=2.0,
        take_profit_mult=2.5,
        mvrv_series=mvrv_series,
        grid_only=grid_only,
        segment_mode=segment_mode,
    )
    print(result.summary())
    summary = {
        "camp": "Camp_C",
        "strategy": "mvrv_gated",
        "pair": result.pair,
        "total_return_pct": result.total_pnl_pct,
        "sharpe_ratio": result.sharpe_ratio,
        "max_drawdown_pct": result.max_drawdown_pct * 100,
        "win_rate": result.win_rate,
        "profit_factor": result.profit_factor if math.isfinite(result.profit_factor) else "inf",
        "total_trades": result.total_trades,
        "strategy_distribution": result.strategy_distribution,
        "pnl_by_strategy": getattr(result, "pnl_by_strategy", {}),
        "initial_capital": result.initial_capital,
        "final_capital": result.final_capital,
        "bars_tested": result.bars_tested,
        "eod_exit_pnl_usd": getattr(result, "eod_exit_pnl_usd", 0.0),
        "eod_exit_trades": getattr(result, "eod_exit_trades", 0),
        "return_pct_excluding_eod": getattr(result, "return_pct_excluding_eod", None),
    }
    out_path = data_dir / "backtest_summary.json"
    if segment_mode:
        out_path = data_dir / ("backtest_summary_segment_%s.json" % segment_mode)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    logger.info("Wrote %s", out_path)
    if not segment_mode and os.environ.get("RESEARCH_ROUND") != "3":
        round2_path = data_dir / "backtest_summary_round2.json"
        with open(round2_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        logger.info("Wrote %s (Round 2 snapshot)", round2_path)
    return result


if __name__ == "__main__":
    main()
