"""Build synthetic on_chain_daily.csv from OHLCV so Camp A/C/Hybrid can diverge from regime-only.

Without on-chain data, all strategies use the same regime map and produce identical results.
This script derives daily supply_in_profit_pct and mvrv from price level (low price -> low supply
in profit, low MVRV; high price -> high supply, high MVRV) so strategy logic is exercised.
"""

import csv
import sys
from pathlib import Path
from datetime import datetime, timezone

RESEARCH_DIR = Path(__file__).resolve().parent


def load_ohlcv(camp_data_dir: Path) -> list:
    path = camp_data_dir / "ohlcv_4h.csv"
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for line in r:
            try:
                ts = float(line["timestamp"])
                close = float(line["close"])
                rows.append((ts, close))
            except (ValueError, KeyError):
                continue
    return rows


def build_daily_and_percentile(rows: list) -> list:
    """Group by date (YYYY-MM-DD), use last close of day. Return (date_str, close, percentile)."""
    by_date = {}
    for ts, close in rows:
        dt = datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc)
        d = dt.strftime("%Y-%m-%d")
        by_date[d] = close
    dates_sorted = sorted(by_date.keys())
    closes = [by_date[d] for d in dates_sorted]
    n = len(closes)
    if n == 0:
        return []
    # Percentile rank (0 = lowest close, 1 = highest)
    result = []
    for i, d in enumerate(dates_sorted):
        c = closes[i]
        pct = sum(1 for x in closes if x < c) / n if n > 0 else 0.5
        result.append((d, c, pct))
    return result


def main():
    # Use Camp_B as source of OHLCV
    camp_b_data = RESEARCH_DIR / "Camp_B" / "data"
    rows = load_ohlcv(camp_b_data)
    if not rows:
        print("No OHLCV found in Camp_B/data/ohlcv_4h.csv. Run Camp_B backtest first.")
        sys.exit(1)
    daily = build_daily_and_percentile(rows)
    if not daily:
        sys.exit(1)
    # supply_in_profit: low price (low pct) -> few in profit -> low %. High price -> high %
    # So supply_in_profit_pct = 20 + percentile * 75  (range ~20% to 95%)
    # mvrv: low price -> MVRV < 1, high -> MVRV > 2.  mvrv = 0.65 + percentile * 2.6  (0.65 to 3.25)
    out_lines = ["date,supply_in_profit_pct,mvrv"]
    for d, close, pct in daily:
        supply = round(20 + pct * 75, 2)
        mvrv = round(0.65 + pct * 2.6, 4)
        out_lines.append(f"{d},{supply},{mvrv}")
    out_content = "\n".join(out_lines)
    for camp in ["Camp_A", "Camp_C", "Hybrid", "Camp_TVHV"]:
        data_dir = RESEARCH_DIR / camp / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / "on_chain_daily.csv"
        with open(path, "w", encoding="utf-8") as f:
            f.write(out_content)
        print(f"Wrote {path} ({len(daily)} days)")
    print("Synthetic on-chain data: low price days -> low supply_in_profit and low MVRV (triggers accumulation when < 50% / < 1).")


if __name__ == "__main__":
    main()
