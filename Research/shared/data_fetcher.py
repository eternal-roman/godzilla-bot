"""Fetch BTC/USD OHLCV from Kraken via CCXT. Full range 2014-now using weekly (1w) bars. Same spec for all camps."""

import asyncio
from pathlib import Path

import ccxt.async_support as ccxt

# Dataset spec (identical for all camps): weekly for full history (Kraken OHLC limit 720 candles; 720 weeks ~14 years)
SYMBOL = "BTC/USD"
TIMEFRAME = "1w"
LIMIT_PER_REQUEST = 720

# 2014-01-01 00:00:00 UTC in ms (start of backtest range; filter to this so we use 2014 until now)
SINCE_2014_MS = 1388534400000


def get_data_dir() -> Path:
    """Return data directory for this camp, creating if needed."""
    d = Path(__file__).resolve().parent / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def fetch_ohlcv_async() -> list:
    """Fetch OHLCV weekly. Kraken returns at most 720 candles (most recent); filter to 2014 onward. Returns list of [ts, o, h, l, c, v]."""
    exchange = ccxt.kraken({"enableRateLimit": True})
    try:
        batch = await exchange.fetch_ohlcv(
            SYMBOL, TIMEFRAME, limit=LIMIT_PER_REQUEST
        )
        if not batch:
            return []
        # Keep only candles from 2014-01-01 onward
        filtered = [c for c in batch if c[0] >= SINCE_2014_MS]
        filtered.sort(key=lambda x: x[0])
        return filtered
    finally:
        await exchange.close()


def run_fetch_and_save():
    """Sync entry: fetch OHLCV and save to data/ohlcv_4h.csv (filename kept for compatibility; content is weekly when using full range)."""
    data_dir = get_data_dir()
    out_path = data_dir / "ohlcv_4h.csv"
    candles = asyncio.run(fetch_ohlcv_async())
    if not candles:
        raise RuntimeError("No OHLCV data returned from Kraken")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("timestamp,open,high,low,close,volume\n")
        for c in candles:
            f.write(f"{int(c[0])},{c[1]},{c[2]},{c[3]},{c[4]},{c[5]}\n")
    print(f"Wrote {len(candles)} candles (weekly, from 2014) to {out_path}")
    return candles


def load_ohlcv_from_csv() -> list:
    """Load OHLCV from data/ohlcv_4h.csv. Returns list of [ts, o, h, l, c, v]."""
    data_dir = get_data_dir()
    out_path = data_dir / "ohlcv_4h.csv"
    if not out_path.exists():
        return []
    import csv
    rows = []
    with open(out_path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for line in r:
            rows.append([
                float(line["timestamp"]),
                float(line["open"]),
                float(line["high"]),
                float(line["low"]),
                float(line["close"]),
                float(line["volume"]),
            ])
    return rows


if __name__ == "__main__":
    run_fetch_and_save()
