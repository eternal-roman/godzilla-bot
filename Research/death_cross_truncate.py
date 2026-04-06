"""Truncate OHLCV to the last death-cross bar (50/200 equivalent on weekly: 7/29 SMA).
Returns (ohlcv_truncated, start_idx, end_idx) so callers can slice aligned series with [start_idx:end_idx+1]."""

import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

MIN_LOOKBACK = 52  # Minimum bars for backtester warmup; if truncated length < this, return full range
MAX_BARS_DEFAULT = 720  # Max bars back from death-cross bar; single source for all camps


def _sma(close: List[float], j: int, period: int) -> float:
    """Simple moving average: mean(close[j-period+1:j+1]). Valid for j >= period - 1."""
    if period <= 0 or j < period - 1:
        return 0.0
    start = j - period + 1
    window = close[start : j + 1]
    return sum(window) / len(window)


def truncate_ohlcv_to_last_death_cross(
    ohlcv: List[List[float]],
    max_bars: int = MAX_BARS_DEFAULT,
    ma_short: int = 7,
    ma_long: int = 29,
) -> Tuple[List[List[float]], int, int]:
    """Truncate OHLCV so the last bar is the bar where the short MA crosses below the long MA (death cross).

    Uses SMA on close. ma_short=7 and ma_long=29 represent 50-day and 200-day equivalent on weekly bars.

    Returns:
        (ohlcv_truncated, start_idx, end_idx)
        - ohlcv_truncated = ohlcv[start_idx:end_idx+1]
        - If no death cross or truncated length < MIN_LOOKBACK: returns (ohlcv, 0, len(ohlcv)-1) and logs warning.
    """
    if not ohlcv:
        return (ohlcv, 0, -1 if len(ohlcv) == 0 else 0)

    close = [c[4] for c in ohlcv]
    n = len(close)
    if n < ma_long:
        logger.warning("OHLCV length %d < ma_long %d; returning full range.", n, ma_long)
        return (ohlcv, 0, n - 1)

    # Find last death cross: first j (scanning from end) where SMA_short[j] < SMA_long[j] and SMA_short[j-1] >= SMA_long[j-1]
    end_idx = None
    for j in range(n - 1, ma_long - 1, -1):
        sma_s = _sma(close, j, ma_short)
        sma_l = _sma(close, j, ma_long)
        sma_s_prev = _sma(close, j - 1, ma_short)
        sma_l_prev = _sma(close, j - 1, ma_long)
        if sma_s < sma_l and sma_s_prev >= sma_l_prev:
            end_idx = j
            break

    if end_idx is None:
        logger.warning("No death cross found in OHLCV; returning full range.")
        return (ohlcv, 0, n - 1)

    start_idx = max(0, end_idx - max_bars + 1)
    ohlcv_truncated = ohlcv[start_idx : end_idx + 1]

    if len(ohlcv_truncated) < MIN_LOOKBACK:
        logger.warning(
            "Truncated length %d < MIN_LOOKBACK %d; returning full range.",
            len(ohlcv_truncated),
            MIN_LOOKBACK,
        )
        return (ohlcv, 0, n - 1)

    return (ohlcv_truncated, start_idx, end_idx)
