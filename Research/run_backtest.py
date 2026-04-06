"""Entry point for all research backtests.

Usage
-----
  python Research/run_backtest.py --hypothesis B          # Regime-only baseline
  python Research/run_backtest.py --hypothesis A          # Supply-in-profit gated
  python Research/run_backtest.py --hypothesis C          # MVRV gated
  python Research/run_backtest.py --hypothesis TVHV       # True-Value High-Value
  python Research/run_backtest.py --hypothesis Hybrid     # Hybrid A/B/C

  python Research/run_backtest.py --all                   # Run all five, print table
  python Research/run_backtest.py --hypothesis A --save   # Save JSON to results/

Data required
-------------
  Research/data/ohlcv_4h.csv          — BTC weekly OHLCV (fetch via data_fetcher.py)
  Research/data/on_chain_daily.csv    — supply_in_profit_pct, mvrv columns (A/C/TVHV/Hybrid)
                                         build via build_synthetic_on_chain.py or
                                         fetch via fetch_glassnode_on_chain.py

Dependencies
------------
  Copy godzillabot/services/{technical_analysis,mean_reversion_strategy,strategy_engine}.py
  into Research/ or add godzillabot/services to PYTHONPATH before running.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

RESEARCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(RESEARCH_DIR))

from death_cross_truncate import truncate_ohlcv_to_last_death_cross

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data loaders
# ---------------------------------------------------------------------------

def load_ohlcv(path: Path) -> List[List[float]]:
    rows = []
    with open(path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for line in r:
            rows.append([float(line[k]) for k in ("timestamp", "open", "high", "low", "close", "volume")])
    return rows


def load_on_chain(path: Path) -> Dict[str, List[float]]:
    """Returns dict of column → per-day float values, keyed by 'YYYY-MM-DD'."""
    import datetime as _dt
    rows: Dict[str, Dict[str, float]] = {}
    with open(path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for line in r:
            date = line.get("date", "").strip()
            rows[date] = {k: float(v) for k, v in line.items() if k != "date" and v}
    return rows


def align_on_chain(ohlcv: List[List[float]], on_chain_by_date: Dict[str, Dict[str, float]], column: str) -> List[float]:
    """Forward-fill on-chain daily values to 4h/weekly OHLCV timestamps."""
    import datetime as _dt
    dates_sorted = sorted(on_chain_by_date.keys())
    result = []
    last = None
    for bar in ohlcv:
        ts_ms = int(bar[0])
        dt = _dt.datetime.fromtimestamp(ts_ms / 1000.0, tz=_dt.timezone.utc)
        d_str = dt.strftime("%Y-%m-%d")
        for d in dates_sorted:
            if d <= d_str:
                v = on_chain_by_date[d].get(column)
                if v is not None:
                    last = v
        result.append(last if last is not None else float("nan"))
    return result


# ---------------------------------------------------------------------------
# Per-hypothesis runner
# ---------------------------------------------------------------------------

def run_hypothesis(
    hypothesis: str,
    ohlcv: List[List[float]],
    on_chain_by_date: Optional[Dict] = None,
    save: bool = False,
) -> object:
    if hypothesis in ("A", "B", "C"):
        from backtester_core import Backtester
        on_chain_series = None
        if hypothesis == "A" and on_chain_by_date:
            on_chain_series = align_on_chain(ohlcv, on_chain_by_date, "supply_in_profit_pct")
        elif hypothesis == "C" and on_chain_by_date:
            on_chain_series = align_on_chain(ohlcv, on_chain_by_date, "mvrv")
        bt = Backtester(hypothesis=hypothesis)
        result = bt.run(ohlcv, on_chain_series=on_chain_series)

    elif hypothesis == "TVHV":
        from backtester_tvhv import Backtester as BTvhv
        on_chain_series = None
        if on_chain_by_date:
            on_chain_series = align_on_chain(ohlcv, on_chain_by_date, "supply_in_profit_pct")
        bt = BTvhv()
        result = bt.run(ohlcv, supply_series=on_chain_series)

    elif hypothesis == "Hybrid":
        from backtester_hybrid import Backtester as BHybrid
        supply = align_on_chain(ohlcv, on_chain_by_date, "supply_in_profit_pct") if on_chain_by_date else None
        mvrv = align_on_chain(ohlcv, on_chain_by_date, "mvrv") if on_chain_by_date else None
        bt = BHybrid()
        result = bt.run(ohlcv, supply_series=supply, mvrv_series=mvrv)

    else:
        raise ValueError(f"Unknown hypothesis: {hypothesis!r}")

    print(result.summary())

    if save:
        results_dir = RESEARCH_DIR / "results"
        results_dir.mkdir(exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d")
        fname = results_dir / f"{hypothesis.lower()}_{ts}.json"
        with open(fname, "w", encoding="utf-8") as f:
            json.dump(result.as_dict(), f, indent=2)
        logger.info("Saved → %s", fname)

    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="GodzillaBot Research Backtester")
    ap.add_argument("--hypothesis", choices=["A", "B", "C", "TVHV", "Hybrid"])
    ap.add_argument("--all", action="store_true", help="Run all hypotheses")
    ap.add_argument("--save", action="store_true", help="Write JSON result to results/")
    ap.add_argument("--capital", type=float, default=10_000.0)
    ap.add_argument("--data-dir", default=str(RESEARCH_DIR / "data"))
    args = ap.parse_args()

    if not args.hypothesis and not args.all:
        ap.print_help()
        sys.exit(1)

    data_dir = Path(args.data_dir)
    ohlcv_path = data_dir / "ohlcv_4h.csv"
    on_chain_path = data_dir / "on_chain_daily.csv"

    if not ohlcv_path.exists():
        logger.error("OHLCV data not found at %s — run data_fetcher.py first", ohlcv_path)
        sys.exit(1)

    ohlcv_raw = load_ohlcv(ohlcv_path)
    ohlcv, start_idx, end_idx = truncate_ohlcv_to_last_death_cross(ohlcv_raw)
    logger.info("OHLCV: %d bars raw → %d after death-cross truncation", len(ohlcv_raw), len(ohlcv))

    on_chain_by_date = None
    if on_chain_path.exists():
        on_chain_by_date = load_on_chain(on_chain_path)
        logger.info("On-chain data: %d days loaded", len(on_chain_by_date))
    else:
        logger.warning("No on_chain_daily.csv — hypotheses A/C/TVHV/Hybrid will run regime-only")

    hypotheses = ["A", "B", "C", "TVHV", "Hybrid"] if args.all else [args.hypothesis]

    for h in hypotheses:
        logger.info("─── Hypothesis %s ───", h)
        try:
            run_hypothesis(h, ohlcv, on_chain_by_date, save=args.save)
        except Exception as e:
            logger.error("Hypothesis %s failed: %s", h, e)


if __name__ == "__main__":
    main()
