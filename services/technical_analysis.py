"""Consolidated technical analysis: RSI, MACD, ATR, Donchian, EMA, Bollinger, OBV.

All indicators computed from OHLCV data using numpy (no TA-Lib dependency).
Includes weighted signal aggregation, multi-timeframe support, and FOREX
session awareness for time-based decision context.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

import numpy as np

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Data structures
# ------------------------------------------------------------------

@dataclass
class IndicatorResult:
    """Result from a technical indicator calculation."""
    name: str
    value: float
    signal: str  # 'bullish', 'bearish', 'neutral'
    details: Dict[str, Any]


@dataclass
class SessionContext:
    """FOREX session context for time-aware trading decisions.

    Crypto markets run 24/7 but follow institutional money flows that
    mirror traditional FOREX sessions. Understanding which session is
    active provides probabilistic edge in timing entries and exits.

    Session hours (UTC):
        Asian  (Tokyo):   00:00 - 09:00
        London (UK):      07:00 - 16:00
        New York (US):    12:00 - 21:00

    Overlaps:
        Asian-London:     07:00 - 09:00  (transition, moderate volume)
        London-New York:  12:00 - 16:00  (peak liquidity, biggest moves)
    """
    timestamp_utc: datetime
    primary_session: str  # 'asian', 'london', 'new_york', 'off_hours'
    active_sessions: List[str] = field(default_factory=list)
    overlap: Optional[str] = None  # 'asian_london', 'london_new_york', or None
    is_weekend: bool = False
    session_phase: str = 'mid'  # 'open', 'mid', 'close' within primary session
    volatility_bias: str = 'normal'  # 'low', 'normal', 'high', 'peak'
    expected_behavior: str = ''  # human-readable description for AI
    session_hours_remaining: float = 0.0  # hours until primary session ends
    probabilistic_notes: List[str] = field(default_factory=list)


def compute_session_context(utc_now: Optional[datetime] = None) -> SessionContext:
    """Determine the current FOREX session and its probabilistic characteristics.

    Based on well-documented institutional trading patterns:
    - Asian session: Range-setting, consolidation, lower volatility
    - London session: Range-breaking, trend initiation, highest volume
    - New York session: Trend continuation/reversal, institutional flows
    - London-NY overlap: Peak liquidity, largest moves, best for breakouts

    These patterns apply to crypto because institutional capital (funds,
    market makers, prop desks) operates on traditional market hours.

    Args:
        utc_now: Current UTC time. If None, uses datetime.now(timezone.utc).

    Returns:
        SessionContext with full session analysis.
    """
    if utc_now is None:
        utc_now = datetime.now(timezone.utc)

    hour = utc_now.hour
    minute = utc_now.minute
    hour_frac = hour + minute / 60.0
    weekday = utc_now.weekday()  # 0=Monday, 6=Sunday

    is_weekend = weekday >= 5  # Saturday or Sunday

    # --- Determine which sessions are active ---
    # Asian (Tokyo): 00:00 - 09:00 UTC
    # London (UK):   07:00 - 16:00 UTC
    # New York (US): 12:00 - 21:00 UTC
    active_sessions = []
    if 0 <= hour < 9:
        active_sessions.append('asian')
    if 7 <= hour < 16:
        active_sessions.append('london')
    if 12 <= hour < 21:
        active_sessions.append('new_york')

    # --- Determine overlap ---
    overlap = None
    if 7 <= hour < 9:
        overlap = 'asian_london'
    elif 12 <= hour < 16:
        overlap = 'london_new_york'

    # --- Primary session (the one driving volume) ---
    if overlap == 'london_new_york':
        primary_session = 'london_new_york_overlap'
    elif overlap == 'asian_london':
        primary_session = 'london'  # London open typically dominates
    elif 'london' in active_sessions:
        primary_session = 'london'
    elif 'new_york' in active_sessions:
        primary_session = 'new_york'
    elif 'asian' in active_sessions:
        primary_session = 'asian'
    else:
        primary_session = 'off_hours'  # 21:00 - 00:00 UTC gap

    # --- Session phase (open / mid / close) ---
    session_phase = 'mid'
    hours_remaining = 0.0

    if primary_session == 'asian':
        if hour_frac < 1.0:
            session_phase = 'open'
        elif hour_frac >= 7.5:
            session_phase = 'close'
        hours_remaining = max(0, 9.0 - hour_frac)

    elif primary_session == 'london':
        if 7.0 <= hour_frac < 8.0:
            session_phase = 'open'
        elif hour_frac >= 14.5:
            session_phase = 'close'
        hours_remaining = max(0, 16.0 - hour_frac)

    elif primary_session == 'london_new_york_overlap':
        if 12.0 <= hour_frac < 13.0:
            session_phase = 'open'
        elif hour_frac >= 15.0:
            session_phase = 'close'
        hours_remaining = max(0, 16.0 - hour_frac)

    elif primary_session == 'new_york':
        if 12.0 <= hour_frac < 13.0:
            session_phase = 'open'
        elif hour_frac >= 19.5:
            session_phase = 'close'
        hours_remaining = max(0, 21.0 - hour_frac)

    elif primary_session == 'off_hours':
        # Hours until Asian open (00:00 UTC)
        hours_remaining = max(0, 24.0 - hour_frac) if hour >= 21 else 0

    # --- Volatility bias ---
    if is_weekend:
        volatility_bias = 'low'
    elif overlap == 'london_new_york':
        volatility_bias = 'peak'
    elif overlap == 'asian_london':
        volatility_bias = 'high'
    elif primary_session == 'london' and session_phase == 'open':
        volatility_bias = 'high'
    elif primary_session == 'new_york' and session_phase == 'open':
        volatility_bias = 'high'
    elif primary_session == 'asian':
        volatility_bias = 'low'
    elif primary_session == 'off_hours':
        volatility_bias = 'low'
    else:
        volatility_bias = 'normal'

    # --- Expected behavior description ---
    behavior_map = {
        'asian': (
            "Asian session: Markets typically consolidate and set ranges. "
            "Lower volatility favors range-bound strategies. Breakouts are "
            "less reliable. Best for identifying support/resistance levels "
            "that London will test."
        ),
        'london': (
            "London session: Highest-volume session. Breakouts from Asian "
            "ranges are common. Trend initiation happens here. London open "
            "(07:00-08:00 UTC) often sets the day's direction. Institutional "
            "money flows begin."
        ),
        'london_new_york_overlap': (
            "London-New York overlap: Peak liquidity and volatility. The "
            "largest directional moves of the day occur here. Breakout "
            "signals are most reliable. Both European and US institutional "
            "capital active simultaneously."
        ),
        'new_york': (
            "New York session: US institutional money drives this session. "
            "Trends initiated in London often continue or reverse here. "
            "Afternoon (16:00-21:00 UTC) volume tapers, increasing false "
            "signal risk."
        ),
        'off_hours': (
            "Off-hours (21:00-00:00 UTC): Lowest institutional activity. "
            "Liquidity thins, spreads widen, and false signals increase. "
            "Not ideal for initiating new positions. Favor HOLD unless "
            "strong technical setup exists."
        ),
    }
    expected_behavior = behavior_map.get(primary_session, '')

    # --- Probabilistic notes ---
    notes = []

    if is_weekend:
        notes.append(
            "Weekend: Traditional FOREX closed. Crypto volume drops 30-50%. "
            "Wider spreads, thinner order books, higher false breakout rate. "
            "Reduce position sizes or avoid new entries."
        )

    if primary_session == 'asian':
        notes.append(
            "Asian ranges (high-low) historically define the day's initial "
            "boundaries. London often breaks these ranges within its first "
            "2 hours (07:00-09:00 UTC)."
        )
        notes.append(
            "BTC/ETH tend to trade in tighter ranges during Asian hours. "
            "Altcoins see even lower volume -- signal quality degrades."
        )

    if primary_session == 'london' and session_phase == 'open':
        notes.append(
            "London open (07:00-08:00 UTC) is statistically one of the "
            "highest-probability breakout windows. First 30-minute candle "
            "direction often persists for the session."
        )

    if overlap == 'asian_london':
        notes.append(
            "Asian-London transition: Asian positions are being closed while "
            "London positions open. Can create short-term reversals before "
            "the London trend establishes."
        )

    if overlap == 'london_new_york':
        notes.append(
            "London-NY overlap (12:00-16:00 UTC): Historically produces the "
            "day's largest moves. Confluence of European close activity and "
            "US open activity. Breakout signals carry highest conviction."
        )
        notes.append(
            "Volume typically 2-3x the Asian session average. Stop losses "
            "should be wider to accommodate increased volatility, or use "
            "ATR-normalized stops."
        )

    if primary_session == 'new_york' and session_phase == 'close':
        notes.append(
            "NY session winding down. Volume and volatility declining. "
            "Avoid initiating positions into the off-hours gap. Existing "
            "positions should have stop losses in place."
        )

    if primary_session == 'off_hours':
        notes.append(
            "Between NY close and Asian open. Thinnest liquidity of the "
            "24h cycle. Price can gap on low volume. Strong HOLD bias "
            "unless managing existing positions."
        )

    # Day-of-week patterns
    if weekday == 0:  # Monday
        notes.append(
            "Monday: Weekend positions unwind and new weekly flows begin. "
            "Asian session on Monday can be volatile as markets react to "
            "weekend news. Wait for London confirmation before committing."
        )
    elif weekday == 4:  # Friday
        notes.append(
            "Friday: Risk-off behavior as traditional markets close for "
            "the weekend. Position reduction common in late NY session. "
            "Crypto can see reduced volume into the weekend."
        )

    return SessionContext(
        timestamp_utc=utc_now,
        primary_session=primary_session,
        active_sessions=active_sessions,
        overlap=overlap,
        is_weekend=is_weekend,
        session_phase=session_phase,
        volatility_bias=volatility_bias,
        expected_behavior=expected_behavior,
        session_hours_remaining=round(hours_remaining, 1),
        probabilistic_notes=notes,
    )


# ------------------------------------------------------------------
# Helper: EMA calculation (reused by multiple indicators)
# ------------------------------------------------------------------

def _ema(data: np.ndarray, period: int) -> np.ndarray:
    """Compute Exponential Moving Average."""
    alpha = 2.0 / (period + 1)
    result = np.zeros_like(data, dtype=float)
    result[0] = data[0]
    for i in range(1, len(data)):
        result[i] = alpha * data[i] + (1 - alpha) * result[i - 1]
    return result


# ------------------------------------------------------------------
# Existing indicators (preserved)
# ------------------------------------------------------------------

def compute_rsi(closes: List[float], period: int = 14) -> Optional[IndicatorResult]:
    """Compute Relative Strength Index using Wilder's smoothing.

    Args:
        closes: List of closing prices (oldest first).
        period: RSI lookback period.

    Returns:
        IndicatorResult or None if insufficient data.
    """
    if len(closes) < period + 1:
        return None

    arr = np.array(closes, dtype=float)
    deltas = np.diff(arr)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        rsi = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))

    # Non-overlapping bands (highest-to-lowest). The previous layout routed
    # RSI 30-40 into the final bearish `else`, which contradicted the
    # oversold semantic. A dedicated "weak oversold" band now catches it.
    if rsi >= 70:
        signal = 'bearish'  # overbought
    elif rsi >= 60:
        signal = 'bullish'  # strong momentum
    elif rsi >= 40:
        signal = 'neutral'  # neutral band
    elif rsi >= 30:
        signal = 'bullish'  # weak oversold (approaching fade zone)
    else:
        signal = 'bullish'  # strongly oversold (fade expected)

    return IndicatorResult(
        name='RSI', value=round(rsi, 2), signal=signal,
        details={'period': period, 'overbought': rsi >= 70, 'oversold': rsi <= 30},
    )


def compute_macd(
    closes: List[float], fast: int = 12, slow: int = 26, signal_period: int = 9,
) -> Optional[IndicatorResult]:
    """Compute MACD (Moving Average Convergence Divergence).

    Args:
        closes: List of closing prices (oldest first).
        fast: Fast EMA period.
        slow: Slow EMA period.
        signal_period: Signal line EMA period.

    Returns:
        IndicatorResult or None if insufficient data.
    """
    if len(closes) < slow + signal_period:
        return None

    arr = np.array(closes, dtype=float)
    fast_ema = _ema(arr, fast)
    slow_ema = _ema(arr, slow)
    macd_line = fast_ema - slow_ema
    signal_line = _ema(macd_line, signal_period)
    histogram = macd_line - signal_line

    current_macd = float(macd_line[-1])
    current_signal = float(signal_line[-1])
    current_hist = float(histogram[-1])
    prev_hist = float(histogram[-2]) if len(histogram) > 1 else 0.0

    if current_hist > 0 and prev_hist <= 0:
        signal = 'bullish'
    elif current_hist < 0 and prev_hist >= 0:
        signal = 'bearish'
    elif current_hist > 0:
        signal = 'bullish'
    elif current_hist < 0:
        signal = 'bearish'
    else:
        signal = 'neutral'

    return IndicatorResult(
        name='MACD', value=round(current_macd, 6), signal=signal,
        details={
            'macd': round(current_macd, 6),
            'signal_line': round(current_signal, 6),
            'histogram': round(current_hist, 6),
            'crossover': (current_hist > 0 and prev_hist <= 0) or (current_hist < 0 and prev_hist >= 0),
        },
    )


def compute_atr(
    highs: List[float], lows: List[float], closes: List[float], period: int = 14,
) -> Optional[IndicatorResult]:
    """Compute Average True Range using Wilder's smoothing.

    Args:
        highs: List of high prices.
        lows: List of low prices.
        closes: List of closing prices.
        period: ATR lookback period.

    Returns:
        IndicatorResult with ATR value, or None if insufficient data.
        Signal is always 'neutral' (ATR measures magnitude, not direction).
    """
    if len(closes) < period + 1:
        return None

    h = np.array(highs, dtype=float)
    lo = np.array(lows, dtype=float)
    c = np.array(closes, dtype=float)

    tr1 = h[1:] - lo[1:]
    tr2 = np.abs(h[1:] - c[:-1])
    tr3 = np.abs(lo[1:] - c[:-1])
    true_range = np.maximum(tr1, np.maximum(tr2, tr3))

    atr = np.mean(true_range[:period])
    for i in range(period, len(true_range)):
        atr = (atr * (period - 1) + true_range[i]) / period

    atr_val = float(atr)
    return IndicatorResult(
        name='ATR', value=atr_val, signal='neutral',
        details={'atr_value': atr_val, 'period': period},
    )


def compute_donchian(
    highs: List[float], lows: List[float], period: int = 20,
) -> Optional[Dict[str, float]]:
    """Compute Donchian Channels.

    Args:
        highs: List of high prices.
        lows: List of low prices.
        period: Channel lookback period.

    Returns:
        Dict with upper, lower, and middle channel values.
    """
    if len(highs) < period or len(lows) < period:
        return None

    upper = float(max(highs[-period:]))
    lower = float(min(lows[-period:]))
    middle = (upper + lower) / 2.0

    return {'upper': upper, 'lower': lower, 'middle': middle}


# ------------------------------------------------------------------
# New indicators
# ------------------------------------------------------------------

def compute_ema_set(
    closes: List[float], periods: List[int] = None,
) -> Optional[IndicatorResult]:
    """Compute EMA set (20, 50, 200) for trend identification.

    Signal logic:
    - Price above all EMAs and EMAs stacked bullish (20 > 50 > 200) = strong bullish
    - Price below all EMAs and EMAs stacked bearish (20 < 50 < 200) = strong bearish
    - Mixed = neutral

    Args:
        closes: List of closing prices (oldest first).
        periods: EMA periods to compute (default [20, 50, 200]).

    Returns:
        IndicatorResult or None if insufficient data.
    """
    if periods is None:
        periods = [20, 50, 200]

    max_period = max(periods)
    if len(closes) < max_period + 10:
        # Not enough data for longest EMA to stabilize
        return None

    arr = np.array(closes, dtype=float)
    current_price = float(arr[-1])

    ema_values = {}
    for p in periods:
        ema_arr = _ema(arr, p)
        ema_values[p] = float(ema_arr[-1])

    # Determine trend alignment
    above_count = sum(1 for p in periods if current_price > ema_values[p])
    below_count = sum(1 for p in periods if current_price < ema_values[p])

    # Check EMA stacking (shorter EMAs above longer ones = bullish)
    sorted_periods = sorted(periods)
    stacked_bullish = all(
        ema_values[sorted_periods[i]] > ema_values[sorted_periods[i + 1]]
        for i in range(len(sorted_periods) - 1)
    )
    stacked_bearish = all(
        ema_values[sorted_periods[i]] < ema_values[sorted_periods[i + 1]]
        for i in range(len(sorted_periods) - 1)
    )

    # 20/50 crossover detection
    if len(closes) > 51:
        ema20_prev = float(_ema(arr[:-1], 20)[-1])
        ema50_prev = float(_ema(arr[:-1], 50)[-1])
        golden_cross = ema_values[20] > ema_values[50] and ema20_prev <= ema50_prev
        death_cross = ema_values[20] < ema_values[50] and ema20_prev >= ema50_prev
    else:
        golden_cross = False
        death_cross = False

    if stacked_bullish and above_count == len(periods):
        signal = 'bullish'
    elif stacked_bearish and below_count == len(periods):
        signal = 'bearish'
    elif above_count > below_count:
        signal = 'bullish'
    elif below_count > above_count:
        signal = 'bearish'
    else:
        signal = 'neutral'

    details = {
        f'ema_{p}': round(ema_values[p], 6) for p in periods
    }
    details['stacked_bullish'] = stacked_bullish
    details['stacked_bearish'] = stacked_bearish
    details['golden_cross'] = golden_cross
    details['death_cross'] = death_cross
    details['price_vs_200ema'] = 'above' if current_price > ema_values.get(200, current_price) else 'below'

    return IndicatorResult(
        name='EMA', value=round(ema_values.get(50, 0), 6), signal=signal,
        details=details,
    )


def compute_bollinger_bands(
    closes: List[float], period: int = 20, num_std: float = 2.0,
) -> Optional[IndicatorResult]:
    """Compute Bollinger Bands.

    Signal logic:
    - Price near lower band in uptrend = bullish (mean reversion buy)
    - Price near upper band in downtrend = bearish (mean reversion sell)
    - Bandwidth squeeze (low volatility) = neutral / breakout pending

    Args:
        closes: List of closing prices (oldest first).
        period: SMA period for middle band.
        num_std: Number of standard deviations for bands.

    Returns:
        IndicatorResult or None if insufficient data.
    """
    if len(closes) < period:
        return None

    arr = np.array(closes, dtype=float)
    current_price = float(arr[-1])

    sma = float(np.mean(arr[-period:]))
    std = float(np.std(arr[-period:], ddof=0))

    upper = sma + num_std * std
    lower = sma - num_std * std
    bandwidth = (upper - lower) / sma if sma > 0 else 0.0

    # Percent B: where is price within the bands? 0 = lower, 1 = upper
    band_width_val = upper - lower
    pct_b = (current_price - lower) / band_width_val if band_width_val > 0 else 0.5

    # Signal: price position relative to bands (mean reversion interpretation)
    if pct_b <= 0.2:
        signal = 'bullish'  # near lower band -- potential bounce
    elif pct_b >= 0.8:
        signal = 'bearish'  # near upper band -- potential pullback
    elif 0.35 <= pct_b <= 0.65:
        signal = 'neutral'  # mid-band -- no clear signal
    elif pct_b < 0.35:
        signal = 'bullish'  # below middle, leaning toward lower band
    else:
        signal = 'bearish'  # above middle, leaning toward upper band

    return IndicatorResult(
        name='Bollinger', value=round(pct_b, 4), signal=signal,
        details={
            'upper': round(upper, 6),
            'middle': round(sma, 6),
            'lower': round(lower, 6),
            'bandwidth': round(bandwidth, 4),
            'pct_b': round(pct_b, 4),
            'squeeze': bandwidth < 0.04,
        },
    )


def compute_obv(
    closes: List[float], volumes: List[float],
) -> Optional[IndicatorResult]:
    """Compute On-Balance Volume.

    Detects divergence between price and volume trends.

    Args:
        closes: List of closing prices (oldest first).
        volumes: List of volume values.

    Returns:
        IndicatorResult or None if insufficient data.
    """
    if len(closes) < 20 or len(volumes) < 20:
        return None

    c = np.array(closes, dtype=float)
    v = np.array(volumes, dtype=float)

    # OBV calculation
    obv = np.zeros(len(c))
    obv[0] = v[0]
    for i in range(1, len(c)):
        if c[i] > c[i - 1]:
            obv[i] = obv[i - 1] + v[i]
        elif c[i] < c[i - 1]:
            obv[i] = obv[i - 1] - v[i]
        else:
            obv[i] = obv[i - 1]

    # Trend of OBV over recent period (20 bars)
    obv_recent = obv[-20:]
    obv_slope = float(np.polyfit(range(len(obv_recent)), obv_recent, 1)[0])

    # Price trend over same period
    price_recent = c[-20:]
    price_slope = float(np.polyfit(range(len(price_recent)), price_recent, 1)[0])

    # Normalize slopes for comparison
    obv_trend = 'up' if obv_slope > 0 else 'down'
    price_trend = 'up' if price_slope > 0 else 'down'

    # Divergence detection
    bullish_divergence = price_trend == 'down' and obv_trend == 'up'
    bearish_divergence = price_trend == 'up' and obv_trend == 'down'

    if obv_trend == 'up' and not bearish_divergence:
        signal = 'bullish'
    elif obv_trend == 'down' and not bullish_divergence:
        signal = 'bearish'
    elif bullish_divergence:
        signal = 'bullish'  # hidden strength
    elif bearish_divergence:
        signal = 'bearish'  # hidden weakness
    else:
        signal = 'neutral'

    return IndicatorResult(
        name='OBV', value=round(float(obv[-1]), 2), signal=signal,
        details={
            'obv_trend': obv_trend,
            'price_trend': price_trend,
            'bullish_divergence': bullish_divergence,
            'bearish_divergence': bearish_divergence,
        },
    )


def compute_volume_analysis(
    volumes: List[float], period: int = 20,
) -> Optional[IndicatorResult]:
    """Compute volume analysis (current vs SMA).

    High-volume moves are more reliable than low-volume moves.

    Args:
        volumes: List of volume values (oldest first).
        period: Lookback for volume SMA.

    Returns:
        IndicatorResult or None.
    """
    if len(volumes) < period:
        return None

    v = np.array(volumes, dtype=float)
    vol_sma = float(np.mean(v[-period:]))
    current_vol = float(v[-1])
    vol_ratio = current_vol / vol_sma if vol_sma > 0 else 1.0

    # High volume = confirming signal; low volume = suspicious
    if vol_ratio >= 1.5:
        signal = 'bullish'  # strong volume -- confirms moves
    elif vol_ratio >= 1.0:
        signal = 'neutral'  # average
    else:
        signal = 'bearish'  # below average -- weak conviction

    return IndicatorResult(
        name='Volume', value=round(vol_ratio, 2), signal=signal,
        details={
            'current_volume': round(current_vol, 2),
            'volume_sma': round(vol_sma, 2),
            'volume_ratio': round(vol_ratio, 2),
            'above_average': vol_ratio >= 1.0,
            'surge': vol_ratio >= 2.0,
        },
    )


def compute_trend_strength(
    closes: List[float], highs: List[float], lows: List[float],
    atr: Optional[float] = None,
) -> Optional[IndicatorResult]:
    """Compute a composite trend strength score.

    Combines EMA alignment, price momentum, and volatility-relative moves.

    Args:
        closes: List of closing prices.
        highs: List of high prices.
        lows: List of low prices.
        atr: Pre-computed ATR value (optional).

    Returns:
        IndicatorResult with score 0-100.
    """
    if len(closes) < 50:
        return None

    arr = np.array(closes, dtype=float)
    current = float(arr[-1])

    # Component 1: EMA alignment score (0-40)
    ema_20 = float(_ema(arr, 20)[-1])
    ema_50 = float(_ema(arr, 50)[-1])
    alignment_score = 0.0
    if current > ema_20 > ema_50:
        alignment_score = 40.0  # strong bullish alignment
    elif current > ema_20:
        alignment_score = 25.0  # above short-term
    elif current > ema_50:
        alignment_score = 15.0  # above medium-term only
    elif current < ema_20 < ema_50:
        alignment_score = -40.0  # strong bearish alignment
    elif current < ema_20:
        alignment_score = -25.0
    elif current < ema_50:
        alignment_score = -15.0

    # Component 2: Price momentum (0-30) -- 10-period rate of change
    if len(closes) >= 11:
        roc = (current - float(arr[-11])) / float(arr[-11]) * 100
        momentum_score = max(-30.0, min(30.0, roc * 3))
    else:
        momentum_score = 0.0

    # Component 3: Volatility-relative position (0-30) -- where in range
    if atr and atr > 0:
        # Recent 20-bar range relative to ATR
        recent_range = float(max(highs[-20:])) - float(min(lows[-20:]))
        if recent_range > 0:
            price_position = (current - float(min(lows[-20:]))) / recent_range
            range_score = (price_position - 0.5) * 60  # -30 to +30
        else:
            range_score = 0.0
    else:
        range_score = 0.0

    raw_score = alignment_score + momentum_score + range_score
    # Normalize to 0-100 scale (centered at 50)
    normalized = max(0.0, min(100.0, 50.0 + raw_score))

    if normalized >= TREND_STRENGTH_BULLISH_THRESHOLD:
        signal = 'bullish'
    elif normalized <= TREND_STRENGTH_BEARISH_THRESHOLD:
        signal = 'bearish'
    else:
        signal = 'neutral'

    return IndicatorResult(
        name='TrendStrength', value=round(normalized, 1), signal=signal,
        details={
            'alignment_score': round(alignment_score, 1),
            'momentum_score': round(momentum_score, 1),
            'range_score': round(range_score, 1),
            'raw_score': round(raw_score, 1),
        },
    )


# ------------------------------------------------------------------
# Signal weights for aggregation
# ------------------------------------------------------------------

SIGNAL_WEIGHTS = {
    'rsi': 1.0,
    'macd': 1.5,
    'ema': 2.0,
    'bollinger': 1.0,
    'obv': 1.5,
    'volume': 1.0,  # volume confirms, not directs
    'donchian_20': 0.5,
    'donchian_55': 0.5,
    'trend_strength': 1.5,
}


# ------------------------------------------------------------------
# Trend strength scoring thresholds
# ------------------------------------------------------------------
# Score below this is classified as bearish in compute_trend_strength.
TREND_STRENGTH_BEARISH_THRESHOLD = 35
# Score at or above this is classified as bullish in compute_trend_strength.
TREND_STRENGTH_BULLISH_THRESHOLD = 65

# ------------------------------------------------------------------
# Multi-timeframe confluence weights
# ------------------------------------------------------------------
# When 4h direction and 1h entry agree, combined confidence is scaled up
# by this factor (capped at 1.0) to reward timeframe alignment.
MTF_ALIGNED_BOOST = 1.15
# When 4h direction is clear but 1h entry is neutral, fall back to the 4h
# confidence scaled down by this factor (directional but weaker signal).
MTF_NEUTRAL_ENTRY_DAMPENER = 0.7


# ------------------------------------------------------------------
# Main analysis functions
# ------------------------------------------------------------------

def analyze_pair(
    ohlcv_data: List[List[float]],
    timeframe: str = '4h',
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run full technical analysis on OHLCV data.

    Args:
        ohlcv_data: List of [timestamp, open, high, low, close, volume] candles.
        timeframe: Timeframe label for context.
        params: Optional parameter snapshot from ParameterStore. When provided,
                indicator periods, thresholds, and signal weights are read from
                it instead of module-level constants.

    Returns:
        Dict with all indicator results, weighted signal, and confidence.
    """
    if not ohlcv_data or len(ohlcv_data) < 30:
        return {
            'signal': 'neutral', 'confidence': 0.0,
            'indicators': {}, 'error': 'Insufficient data',
            'timeframe': timeframe,
        }

    highs = [c[2] for c in ohlcv_data]
    lows = [c[3] for c in ohlcv_data]
    closes = [c[4] for c in ohlcv_data]
    volumes = [c[5] for c in ohlcv_data]

    indicators: Dict[str, Any] = {}
    weighted_signals: List[tuple] = []  # (signal, weight)

    # Resolve signal weights from params or defaults
    _w = params.get('technical.signal_weights', SIGNAL_WEIGHTS) if params else SIGNAL_WEIGHTS

    # -- RSI --
    rsi_period = int(params.get('technical.rsi.period', 14)) if params else 14
    rsi = compute_rsi(closes, period=rsi_period)
    if rsi:
        indicators['rsi'] = rsi
        weighted_signals.append((rsi.signal, _w.get('rsi', 1.0)))

    # -- MACD --
    macd_fast = int(params.get('technical.macd.fast', 12)) if params else 12
    macd_slow = int(params.get('technical.macd.slow', 26)) if params else 26
    macd_sig = int(params.get('technical.macd.signal_period', 9)) if params else 9
    macd = compute_macd(closes, fast=macd_fast, slow=macd_slow, signal_period=macd_sig)
    if macd:
        indicators['macd'] = macd
        weighted_signals.append((macd.signal, _w.get('macd', 1.5)))

    # -- ATR --
    atr_period = int(params.get('technical.atr.period', 14)) if params else 14
    atr = compute_atr(highs, lows, closes, period=atr_period)
    if atr:
        indicators['atr'] = atr

    # -- Donchian 20 --
    dc20_period = int(params.get('technical.donchian.period_20', 20)) if params else 20
    donchian_20 = compute_donchian(highs, lows, dc20_period)
    if donchian_20:
        indicators['donchian_20'] = donchian_20
        current = closes[-1]
        dc_range = donchian_20['upper'] - donchian_20['lower']
        if dc_range > 0:
            dc_pos = (current - donchian_20['lower']) / dc_range
            dc_signal = 'bullish' if dc_pos > 0.8 else ('bearish' if dc_pos < 0.2 else 'neutral')
            weighted_signals.append((dc_signal, _w.get('donchian_20', 0.5)))

    # -- Donchian 55 --
    dc55_period = int(params.get('technical.donchian.period_55', 55)) if params else 55
    donchian_55 = compute_donchian(highs, lows, dc55_period)
    if donchian_55:
        indicators['donchian_55'] = donchian_55
        current = closes[-1]
        dc55_range = donchian_55['upper'] - donchian_55['lower']
        if dc55_range > 0:
            dc55_pos = (current - donchian_55['lower']) / dc55_range
            dc55_signal = 'bullish' if dc55_pos > 0.8 else ('bearish' if dc55_pos < 0.2 else 'neutral')
            weighted_signals.append((dc55_signal, _w.get('donchian_55', 0.5)))

    # -- EMA Set --
    ema_periods = params.get('technical.ema.periods', [20, 50, 200]) if params else None
    ema_result = compute_ema_set(closes, periods=ema_periods)
    if ema_result:
        indicators['ema'] = ema_result
        weighted_signals.append((ema_result.signal, _w.get('ema', 2.0)))

    # -- Bollinger Bands --
    bb_period = int(params.get('technical.bb.period', 20)) if params else 20
    bb_std = float(params.get('technical.bb.num_std', 2.0)) if params else 2.0
    bb = compute_bollinger_bands(closes, period=bb_period, num_std=bb_std)
    if bb:
        indicators['bollinger'] = bb
        weighted_signals.append((bb.signal, _w.get('bollinger', 1.0)))

    # -- OBV --
    obv = compute_obv(closes, volumes)
    if obv:
        indicators['obv'] = obv
        weighted_signals.append((obv.signal, _w.get('obv', 1.5)))

    # -- Volume Analysis --
    vol = compute_volume_analysis(volumes)
    if vol:
        indicators['volume'] = vol
        weighted_signals.append((vol.signal, _w.get('volume', 1.0)))

    # -- Trend Strength --
    atr_val = atr.value if atr else None
    trend = compute_trend_strength(closes, highs, lows, atr_val)
    if trend:
        indicators['trend_strength'] = trend
        weighted_signals.append((trend.signal, _w.get('trend_strength', 1.5)))

    # -- Weighted Signal Aggregation --
    bullish_weight = sum(w for s, w in weighted_signals if s == 'bullish')
    bearish_weight = sum(w for s, w in weighted_signals if s == 'bearish')
    total_weight = sum(w for _, w in weighted_signals) if weighted_signals else 1.0

    if bullish_weight > bearish_weight:
        overall = 'bullish'
        confidence = bullish_weight / total_weight
    elif bearish_weight > bullish_weight:
        overall = 'bearish'
        confidence = bearish_weight / total_weight
    else:
        overall = 'neutral'
        confidence = 0.5

    # Market regime detection
    regime = 'unknown'
    if ema_result:
        if ema_result.details.get('stacked_bullish'):
            regime = 'strong_uptrend'
        elif ema_result.details.get('stacked_bearish'):
            regime = 'strong_downtrend'
        elif ema_result.signal == 'bullish':
            regime = 'uptrend'
        elif ema_result.signal == 'bearish':
            regime = 'downtrend'
        else:
            regime = 'ranging'
    # BB squeeze overrides to consolidating ONLY in non-trending regimes.
    # A squeeze during a strong trend is a continuation pattern, not ranging.
    if bb and bb.details.get('squeeze') and regime in ('ranging', 'unknown'):
        regime = 'consolidating'

    # Current price info
    current_price = closes[-1] if closes else 0
    price_info = {
        'current': current_price,
        'high_recent': max(highs[-6:]) if len(highs) >= 6 else current_price,
        'low_recent': min(lows[-6:]) if len(lows) >= 6 else current_price,
    }

    # Volatility info
    vol_pct = (atr_val / current_price * 100) if atr_val and current_price > 0 else 0.0

    return {
        'signal': overall,
        'confidence': round(confidence, 3),
        'indicators': indicators,
        'price': price_info,
        'candle_count': len(ohlcv_data),
        'timeframe': timeframe,
        'regime': regime,
        'volatility_pct': round(vol_pct, 2),
        'bullish_weight': round(bullish_weight, 2),
        'bearish_weight': round(bearish_weight, 2),
    }


def multi_timeframe_analysis(
    ohlcv_4h: List[List[float]],
    ohlcv_1h: List[List[float]],
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Combine 4h (direction) and 1h (entry timing) analysis.

    The 4h timeframe determines the trend direction.
    The 1h timeframe provides entry timing signals.

    Args:
        ohlcv_4h: 4-hour OHLCV candles.
        ohlcv_1h: 1-hour OHLCV candles.
        params: Optional parameter snapshot from ParameterStore.

    Returns:
        Combined analysis dict with both timeframes and a composite signal.
    """
    analysis_4h = analyze_pair(ohlcv_4h, timeframe='4h', params=params)
    analysis_1h = analyze_pair(ohlcv_1h, timeframe='1h', params=params)

    # Higher timeframe is king for direction
    direction = analysis_4h.get('signal', 'neutral')
    regime = analysis_4h.get('regime', 'unknown')

    # Lower timeframe provides entry confirmation
    entry_signal = analysis_1h.get('signal', 'neutral')
    entry_confidence = analysis_1h.get('confidence', 0.0)

    # Composite: only trade when both timeframes agree
    if direction == entry_signal and direction != 'neutral':
        composite_signal = direction
        # Boost confidence when timeframes align
        composite_confidence = min(
            1.0,
            (analysis_4h.get('confidence', 0.0) * 0.6 +
             analysis_1h.get('confidence', 0.0) * 0.4) * MTF_ALIGNED_BOOST,
        )
    elif direction != 'neutral' and entry_signal == 'neutral':
        composite_signal = direction
        composite_confidence = (
            analysis_4h.get('confidence', 0.0) * MTF_NEUTRAL_ENTRY_DAMPENER
        )
    else:
        composite_signal = 'neutral'
        composite_confidence = 0.3

    return {
        'signal': composite_signal,
        'confidence': round(composite_confidence, 3),
        'regime': regime,
        'direction_4h': direction,
        'entry_1h': entry_signal,
        'analysis_4h': analysis_4h,
        'analysis_1h': analysis_1h,
        'timeframes_aligned': direction == entry_signal and direction != 'neutral',
        'indicators': analysis_4h.get('indicators', {}),
        'volatility_pct': analysis_4h.get('volatility_pct', 0.0),
    }
