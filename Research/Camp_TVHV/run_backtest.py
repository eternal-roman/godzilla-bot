"""Run Camp_TVHV (True-Value High-Value) backtest. Uses supply < 45%, no SL for accumulation, optional true-value floor."""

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
from cycle_floor import true_value_series

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

INITIAL_CAPITAL = 10000.0
PAIR = "BTC/USD"


def _align_supply_to_4h(ohlcv: list, daily_path: Path) -> list:
    """Build supply_in_profit_pct series aligned to 4h bars (forward-fill by date)."""
    import datetime
    daily = []
    with open(daily_path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            try:
                d = row.get("date", "").strip()
                s = row.get("supply_in_profit_pct", "")
                if d and s != "":
                    daily.append((d, float(s)))
            except (ValueError, KeyError):
                continue
    if not daily:
        return []
    daily.sort(key=lambda x: x[0])
    supply_by_date = {d: s for d, s in daily}
    dates_sorted = sorted(supply_by_date.keys())
    result = []
    last_supply = None
    utc = datetime.timezone.utc
    for c in ohlcv:
        ts_ms = int(c[0])
        dt = datetime.datetime.fromtimestamp(ts_ms / 1000.0, tz=utc)
        d_str = dt.strftime("%Y-%m-%d")
        for d in dates_sorted:
            if d <= d_str:
                last_supply = supply_by_date[d]
            else:
                break
        result.append(last_supply if last_supply is not None else float("nan"))
    return result


def main() -> BacktestResult:
    data_dir = get_data_dir()
    ohlcv_path = data_dir / "ohlcv_4h.csv"
    if not ohlcv_path.exists():
        logger.info("No OHLCV data found. Fetching from Kraken...")
        run_fetch_and_save()
    ohlcv = load_ohlcv_from_csv()
    if not ohlcv:
        raise RuntimeError("Failed to load OHLCV from %s" % ohlcv_path)

    supply_series = None
    on_chain_path = data_dir / "on_chain_daily.csv"
    if on_chain_path.exists():
        supply_series = _align_supply_to_4h(ohlcv, on_chain_path)
        logger.info("Loaded on-chain supply; %d bars with supply data", sum(1 for s in supply_series if s == s))
    else:
        logger.info("No on_chain_daily.csv; running without supply (no accumulation).")

    true_value = true_value_series(ohlcv)
    n_before = len(ohlcv)
    ohlcv, start_idx, end_idx = truncate_ohlcv_to_last_death_cross(ohlcv)
    if supply_series is not None and len(supply_series) == n_before:
        supply_series = supply_series[start_idx : end_idx + 1]
    if true_value is not None and len(true_value) == n_before:
        true_value = true_value[start_idx : end_idx + 1]
    use_true_value = os.environ.get("TVHV_USE_TRUE_VALUE", "").lower() in ("1", "true", "yes")
    # Default True: truncate to last bar where supply >= 60% so return reflects cycle-exit, not EOD drag
    truncate_60_env = os.environ.get("TVHV_TRUNCATE_TO_LAST_SUPPLY_60", "1").strip().lower()
    truncate_60 = truncate_60_env in ("1", "true", "yes")
    grid_enabled = os.environ.get("TVHV_GRID_ENABLED", "").strip().lower() in ("1", "true", "yes")

    logger.info("After death-cross truncation: %d bars. Running Camp_TVHV backtest (true_value=%s, truncate_60=%s, grid=%s)...", len(ohlcv), use_true_value, truncate_60, grid_enabled)
    backtester = Backtester(initial_capital=INITIAL_CAPITAL)
    result = backtester.run(
        ohlcv,
        pair=PAIR,
        risk_per_trade_pct=0.02,
        take_profit_mult=2.5,
        supply_series=supply_series,
        true_value_series=true_value,
        use_true_value_filter=use_true_value,
        supply_min=0.0,
        supply_max=45.0,
        supply_sell_threshold=60.0,
        max_buy_lots=6,
        max_sell_tranches=6,
        truncate_to_last_supply_above=60.0 if truncate_60 else None,
        grid_enabled=grid_enabled,
    )
    print(result.summary())
    summary = {
        "camp": "Camp_TVHV",
        "strategy": "tvhv",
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
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    logger.info("Wrote %s", out_path)
    return result


if __name__ == "__main__":
    main()
