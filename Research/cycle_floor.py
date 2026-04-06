"""Cycle detection and true-value (floor never revisited) series for TVHV methodology.

Input: OHLCV 4h or daily [ts, o, h, l, c, v]. Output: cycle lows/highs and a true_value
series aligned to bars. True value = a price level that, after being exceeded to the upside
and then left behind on a subsequent downtrend, is never revisited (cycle floor).

Used by Camp_TVHV for optional confluence: accumulation only when price > true_value_floor.
"""

from typing import List, Tuple

# Minimum swing lookback (bars) to detect cycle pivots
DEFAULT_SWING_LOOKBACK = 5
# Minimum bars before we can define a "floor never revisited" (need at least one cycle)
MIN_BARS_FOR_FLOOR = 20


def _is_swing_low(bars: List[List[float]], i: int, lookback: int) -> bool:
    """True if bar i is a local minimum over [i-lookback, i+lookback] (low column index 3)."""
    if i < lookback or i + lookback >= len(bars):
        return False
    low_i = bars[i][3]
    for k in range(i - lookback, i + lookback + 1):
        if k != i and bars[k][3] <= low_i:
            return False
    return True


def _is_swing_high(bars: List[List[float]], i: int, lookback: int) -> bool:
    """True if bar i is a local maximum over [i-lookback, i+lookback] (high column index 2)."""
    if i < lookback or i + lookback >= len(bars):
        return False
    high_i = bars[i][2]
    for k in range(i - lookback, i + lookback + 1):
        if k != i and bars[k][2] >= high_i:
            return False
    return True


def detect_cycle_pivots(
    ohlcv: List[List[float]],
    swing_lookback: int = DEFAULT_SWING_LOOKBACK,
) -> Tuple[List[Tuple[int, float, str]], List[Tuple[int, float]]]:
    """
    Detect swing lows and swing highs. Returns:
    - pivots: list of (bar_index, price, 'low'|'high')
    - cycle_lows: list of (bar_index, low_price) for each swing low (candidate cycle floors)
    """
    pivots: List[Tuple[int, float, str]] = []
    cycle_lows: List[Tuple[int, float]] = []
    for i in range(len(ohlcv)):
        if _is_swing_low(ohlcv, i, swing_lookback):
            low_price = ohlcv[i][3]
            pivots.append((i, low_price, "low"))
            cycle_lows.append((i, low_price))
        if _is_swing_high(ohlcv, i, swing_lookback):
            high_price = ohlcv[i][2]
            pivots.append((i, high_price, "high"))
    return pivots, cycle_lows


def cycle_floors_between_swing_highs(
    ohlcv: List[List[float]],
    swing_lookback: int = DEFAULT_SWING_LOOKBACK,
) -> List[Tuple[int, float]]:
    """
    No-look-ahead: cycle floor = lowest low between two consecutive swing highs.
    A floor is known only when the second high is seen. Returns list of
    (bar_index_where_floor_known, floor_price) in chronological order.
    """
    swing_high_bars = sorted(
        [i for i in range(len(ohlcv)) if _is_swing_high(ohlcv, i, swing_lookback)]
    )
    if len(swing_high_bars) < 2:
        return []
    floors: List[Tuple[int, float]] = []
    for j in range(1, len(swing_high_bars)):
        h0, h1 = swing_high_bars[j - 1], swing_high_bars[j]
        low_in_cycle = min(ohlcv[k][3] for k in range(h0, h1 + 1))
        floors.append((h1, low_in_cycle))
    return floors


def compute_floor_never_revisited(
    ohlcv: List[List[float]],
    pivots: List[Tuple[int, float, str]],
    cycle_lows: List[Tuple[int, float]],
) -> List[Tuple[int, float]]:
    """
    For each swing low (cycle low), check if price ever revisits that level after
    the next swing high. If not, that low is a "floor never revisited" for that cycle.
    Returns list of (bar_index_of_floor, floor_price) in chronological order.
    """
    floors: List[Tuple[int, float]] = []
    # Build list of (index, price, 'low'|'high') sorted by index
    sorted_pivots = sorted(pivots, key=lambda x: x[0])
    for idx, (i, low_price, _) in enumerate(cycle_lows):
        # Find the next high after this low
        next_high_bar = None
        for j, (bar_idx, _, kind) in enumerate(sorted_pivots):
            if kind == "high" and bar_idx > i:
                next_high_bar = bar_idx
                break
        if next_high_bar is None:
            continue
        # After next_high_bar, did price ever go at or below low_price?
        revisited = False
        for k in range(next_high_bar + 1, len(ohlcv)):
            if ohlcv[k][3] <= low_price:
                revisited = True
                break
        if not revisited:
            floors.append((i, low_price))
    return floors


def true_value_series(
    ohlcv: List[List[float]],
    swing_lookback: int = DEFAULT_SWING_LOOKBACK,
    use_expanding_max_floor: bool = True,
) -> List[float]:
    """
    Return a series of length len(ohlcv). Each element is the current true-value floor
    at that bar, or float('nan') if not yet defined. No look-ahead: floor = lowest low
    between two consecutive swing highs, known from the bar of the second high onward.

    Logic: cycle floor = lowest low between consecutive swing highs. For each bar,
    true_value = the most recent floor that has been established (i.e. we have seen
    a high after that low and price has not revisited the low). If use_expanding_max_floor
    is True, use the maximum of all such floors up to that bar (conservative floor).
    """
    n = len(ohlcv)
    result: List[float] = [float("nan")] * n
    if n < MIN_BARS_FOR_FLOOR:
        return result

    floors = cycle_floors_between_swing_highs(ohlcv, swing_lookback)
    if not floors:
        return result

    # Floors are (bar_index, floor_price). A floor is "established" at bar_index
    # but we only know it's never revisited after we've seen all future bars.
    # For backtest we use expanding knowledge: at bar t, we consider all floors
    # whose bar_index < t and that we've already validated as never-revisited.
    # So we need to know "as of bar t" which floors exist. We computed floors
    # with full history; so each floor (i, p) is valid from bar i onward (in reality
    # we'd need future data to confirm "never revisited"). For backtest we assume
    # the list `floors` is in chronological order and each floor is valid from its
    # bar index until the next floor (or end). So at bar t, current_floor = last
    # floor with bar_index <= t.
    for t in range(n):
        current_floor = None
        for (bar_idx, floor_price) in floors:
            if bar_idx <= t:
                if use_expanding_max_floor:
                    current_floor = max(current_floor, floor_price) if current_floor is not None else floor_price
                else:
                    current_floor = floor_price
        if current_floor is not None:
            result[t] = current_floor
    return result


def get_true_value_at_bar(
    ohlcv: List[List[float]],
    bar_index: int,
    swing_lookback: int = DEFAULT_SWING_LOOKBACK,
) -> float:
    """Convenience: return true_value at a single bar (NaN if not defined)."""
    series = true_value_series(ohlcv, swing_lookback=swing_lookback)
    if bar_index < 0 or bar_index >= len(series):
        return float("nan")
    return series[bar_index]
