"""Fetch real on-chain data from Glassnode and write on_chain_daily.csv for research camps.

Produces the same CSV format as build_synthetic_on_chain.py (date, supply_in_profit_pct, mvrv)
so Camp_A, Camp_C, Hybrid, and Camp_TVHV backtesters need no changes.

Requires GLASSNODE_API_KEY in environment (or .env). Date range is taken from
research/Camp_B/data/ohlcv_4h.csv when present, else 2014-01-01 to today.
On API error or missing key, exits non-zero and does not overwrite existing on_chain_daily.csv.
"""

import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

RESEARCH_DIR = Path(__file__).resolve().parent
CAMP_B_OHLCV = RESEARCH_DIR / "Camp_B" / "data" / "ohlcv_4h.csv"
CAMPS = ["Camp_A", "Camp_C", "Hybrid", "Camp_TVHV"]
BASE_URL = "https://api.glassnode.com"


def load_dotenv():
    try:
        from dotenv import load_dotenv as _load_dotenv
        _load_dotenv()
    except ImportError:
        pass


def get_date_range_from_ohlcv() -> tuple:
    """Return (since_ts, until_ts) in Unix seconds from Camp_B OHLCV, or (2014-01-01, now)."""
    if not CAMP_B_OHLCV.exists():
        start = datetime(2014, 1, 1, tzinfo=timezone.utc)
        end = datetime.now(timezone.utc)
        return int(start.timestamp()), int(end.timestamp())
    with open(CAMP_B_OHLCV, encoding="utf-8") as f:
        r = csv.DictReader(f)
        rows = [row for row in r if row.get("timestamp")]
    if not rows:
        start = datetime(2014, 1, 1, tzinfo=timezone.utc)
        end = datetime.now(timezone.utc)
        return int(start.timestamp()), int(end.timestamp())
    timestamps = [int(row["timestamp"]) for row in rows]
    since_ms = min(timestamps)
    until_ms = max(timestamps)
    return since_ms // 1000, until_ms // 1000


def fetch_metric(api_key: str, path: str, since: int, until: int) -> list:
    """GET Glassnode metric; return list of (timestamp_unix, value)."""
    url = f"{BASE_URL}{path}?a=BTC&i=24h&s={since}&u={until}&api_key={api_key}"
    req = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode())
    except (HTTPError, URLError) as e:
        raise RuntimeError(f"Glassnode request failed: {e}") from e
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected Glassnode response: not a list")
    return [(item["t"], item["v"]) for item in data if isinstance(item.get("v"), (int, float))]


def main():
    load_dotenv()
    api_key = os.getenv("GLASSNODE_API_KEY", "").strip()
    if not api_key:
        print("GLASSNODE_API_KEY is not set. Set it in .env or environment to fetch real on-chain data.")
        print("For logic-only runs use: python research/build_synthetic_on_chain.py")
        sys.exit(1)

    since_ts, until_ts = get_date_range_from_ohlcv()
    since_str = datetime.fromtimestamp(since_ts, tz=timezone.utc).strftime("%Y-%m-%d")
    until_str = datetime.fromtimestamp(until_ts, tz=timezone.utc).strftime("%Y-%m-%d")
    print(f"Fetching Glassnode data from {since_str} to {until_str}...")

    try:
        supply_data = fetch_metric(
            api_key, "/v1/metrics/supply/profit_relative", since_ts, until_ts
        )
        mvrv_data = fetch_metric(
            api_key, "/v1/metrics/market/mvrv", since_ts, until_ts
        )
    except RuntimeError as e:
        print(str(e))
        sys.exit(1)

    if not supply_data or not mvrv_data:
        print("One or both metrics returned no data. Refusing to overwrite on_chain_daily.csv.")
        sys.exit(1)

    supply_by_date = {}
    for ts, v in supply_data:
        d = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        supply_by_date[d] = float(v)  # percent, typically 0-100

    mvrv_by_date = {}
    for ts, v in mvrv_data:
        d = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        mvrv_by_date[d] = float(v)

    all_dates = sorted(set(supply_by_date) & set(mvrv_by_date))
    if not all_dates:
        print("No overlapping dates between supply and MVRV. Refusing to overwrite.")
        sys.exit(1)

    out_lines = ["date,supply_in_profit_pct,mvrv"]
    for d in all_dates:
        supply = supply_by_date[d]
        mvrv = mvrv_by_date[d]
        out_lines.append(f"{d},{supply:.2f},{mvrv:.4f}")
    out_content = "\n".join(out_lines)

    for camp in CAMPS:
        data_dir = RESEARCH_DIR / camp / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / "on_chain_daily.csv"
        with open(path, "w", encoding="utf-8") as f:
            f.write(out_content)
        print(f"Wrote {path} ({len(all_dates)} days)")

    print("Real on-chain data from Glassnode written. Run backtests with these files for thesis validation.")


if __name__ == "__main__":
    main()
