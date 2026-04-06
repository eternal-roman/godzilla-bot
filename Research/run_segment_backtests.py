"""Run segment backtests (TF-only, MR-only, accumulation-only, grid-only) per camp.
Writes research/segment_backtest_results.json for Expert Panel and section 10.
Ensures OHLCV consistency: uses Camp_B as single source, copies to A/C/Hybrid and runs
build_synthetic_on_chain so all camps run on same bars and A/C/Hybrid have on_chain_daily."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RESEARCH_DIR = Path(__file__).resolve().parent

# Camp_B: no accumulation
CAMP_B_SEGMENTS = ("trend_following", "mean_reversion", "grid_trading")
# Camp_A, Camp_C, Hybrid: include accumulation
CAMP_AC_HYBRID_SEGMENTS = ("trend_following", "mean_reversion", "accumulation", "grid_trading")


def ensure_ohlcv_and_on_chain():
    """Use Camp_B OHLCV as single source: copy to A/C/Hybrid and Camp_TVHV so all camps use same bars (same death-cross truncation). Build synthetic on_chain only if no on_chain_daily.csv exists (preserve real data from fetch_glassnode_on_chain.py)."""
    camp_b_data = RESEARCH_DIR / "Camp_B" / "data"
    ohlcv_src = camp_b_data / "ohlcv_4h.csv"
    if not ohlcv_src.exists():
        print("OHLCV not found. Run: python research/Camp_B/run_backtest.py")
        sys.exit(1)
    for camp in ["Camp_A", "Camp_C", "Hybrid", "Camp_TVHV"]:
        dst_dir = RESEARCH_DIR / camp / "data"
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / "ohlcv_4h.csv"
        shutil.copy2(ohlcv_src, dst)
    on_chain_exists = (RESEARCH_DIR / "Camp_A" / "data" / "on_chain_daily.csv").exists()
    if on_chain_exists:
        return
    subprocess.run(
        [sys.executable, str(RESEARCH_DIR / "build_synthetic_on_chain.py")],
        cwd=str(RESEARCH_DIR),
        check=True,
        capture_output=True,
    )


def run_camp_segment(camp_dir: Path, segment_mode: str, camp_name: str) -> dict:
    """Run one camp backtest with SEGMENT_MODE=segment_mode; return summary dict."""
    script = camp_dir / "run_backtest.py"
    env = os.environ.copy()
    env["SEGMENT_MODE"] = segment_mode
    # Suppress fetch logs
    try:
        out = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(camp_dir),
            capture_output=True,
            text=True,
            timeout=300,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"error": "timeout", "camp": camp_name, "segment": segment_mode}
    if camp_name == "Hybrid":
        summary_path = camp_dir / "data" / ("backtest_summary_hybrid_a_segment_%s.json" % segment_mode)
    else:
        summary_path = camp_dir / "data" / ("backtest_summary_segment_%s.json" % segment_mode)
    if not summary_path.exists():
        return {
            "error": out.stderr or "no output file",
            "camp": camp_name,
            "segment": segment_mode,
        }
    with open(summary_path, encoding="utf-8") as f:
        data = json.load(f)
    return {
        "camp": data.get("camp", camp_name),
        "segment": segment_mode,
        "total_return_pct": data.get("total_return_pct"),
        "sharpe_ratio": data.get("sharpe_ratio"),
        "max_drawdown_pct": data.get("max_drawdown_pct"),
        "win_rate": data.get("win_rate"),
        "profit_factor": data.get("profit_factor"),
        "total_trades": data.get("total_trades"),
        "pnl_by_strategy": data.get("pnl_by_strategy", {}),
        "bars_tested": data.get("bars_tested"),
    }


def main():
    ensure_ohlcv_and_on_chain()

    results = {}

    # Camp_B
    for seg in CAMP_B_SEGMENTS:
        results["Camp_B_%s" % seg] = run_camp_segment(RESEARCH_DIR / "Camp_B", seg, "Camp_B")

    # Camp_A
    for seg in CAMP_AC_HYBRID_SEGMENTS:
        results["Camp_A_%s" % seg] = run_camp_segment(RESEARCH_DIR / "Camp_A", seg, "Camp_A")

    # Camp_C
    for seg in CAMP_AC_HYBRID_SEGMENTS:
        results["Camp_C_%s" % seg] = run_camp_segment(RESEARCH_DIR / "Camp_C", seg, "Camp_C")

    # Hybrid A only (plan: at least Camp B and Hybrid A)
    for seg in CAMP_AC_HYBRID_SEGMENTS:
        results["Hybrid_A_%s" % seg] = run_camp_segment(RESEARCH_DIR / "Hybrid", seg, "Hybrid")

    out_path = RESEARCH_DIR / "segment_backtest_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print("Wrote %s" % out_path)

    # Print segment PnL summary
    print("\nSegment backtest summary (total_return_pct, total_trades, pnl_by_strategy)")
    print("=" * 60)
    for key in sorted(results.keys()):
        r = results[key]
        if "error" in r:
            print("%s: ERROR %s" % (key, r["error"]))
        else:
            ret = r.get("total_return_pct")
            n = r.get("total_trades")
            pnl = r.get("pnl_by_strategy", {})
            print("%s: return=%.2f%%, trades=%s, pnl=%s" % (key, ret or 0, n, pnl))


if __name__ == "__main__":
    main()
