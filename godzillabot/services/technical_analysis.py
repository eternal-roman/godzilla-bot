"""Consolidated technical analysis: RSI, MACD, ATR, Donchian Channels.

All indicators computed from OHLCV data using numpy (no TA-Lib dependency).
This ensures portability and easier testing.
"""

import logging
from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from decimal import Decimal

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class IndicatorResult:
    """Result from a technical indicator calculation."""
    name: str
    value: float
    signal: str  # 'bullish', 'bearish', 'neutral'
    details: Dict[str, Any]


def compute_rsi(closes: List[float], period: int = 14) -> Optional[IndicatorResult]:
    """Compute Relative Strength Index.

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

    # Wilder's smoothing (exponential moving average)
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

    if rsi >= 70:
        signal = 'bearish'  # overbought
    elif rsi <= 30:
        signal = 'bullish'  # oversold
    elif rsi >= 50:
        signal = 'bullish'
    else:
        signal = 'bearish'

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

    def ema(data, period):
        alpha = 2.0 / (period + 1)
        result = np.zeros_like(data)
        result[0] = data[0]
        for i in range(1, len(data)):
            result[i] = alpha * data[i] + (1 - alpha) * result[i - 1]
        return result

    fast_ema = ema(arr, fast)
    slow_ema = ema(arr, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, signal_period)
    histogram = macd_line - signal_line

    current_macd = float(macd_line[-1])
    current_signal = float(signal_line[-1])
    current_hist = float(histogram[-1])
    prev_hist = float(histogram[-2]) if len(histogram) > 1 else 0.0

    # Signal detection
    if current_hist > 0 and prev_hist <= 0:
        signal = 'bullish'  # bullish crossover
    elif current_hist < 0 and prev_hist >= 0:
        signal = 'bearish'  # bearish crossover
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
) -> Optional[float]:
    """Compute Average True Range.

    Args:
        highs: List of high prices.
        lows: List of low prices.
        closes: List of closing prices.
        period: ATR lookback period.

    Returns:
        ATR value or None if insufficient data.
    """
    if len(closes) < period + 1:
        return None

    h = np.array(highs, dtype=float)
    l = np.array(lows, dtype=float)
    c = np.array(closes, dtype=float)

    # True Range: max(high-low, abs(high-prev_close), abs(low-prev_close))
    tr1 = h[1:] - l[1:]
    tr2 = np.abs(h[1:] - c[:-1])
    tr3 = np.abs(l[1:] - c[:-1])
    true_range = np.maximum(tr1, np.maximum(tr2, tr3))

    # Wilder's smoothing for ATR
    atr = np.mean(true_range[:period])
    for i in range(period, len(true_range)):
        atr = (atr * (period - 1) + true_range[i]) / period

    return float(atr)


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


def analyze_pair(ohlcv_data: List[List[float]]) -> Dict[str, Any]:
    """Run full technical analysis on OHLCV data.

    Args:
        ohlcv_data: List of [timestamp, open, high, low, close, volume] candles.

    Returns:
        Dict with all indicator results and overall signal.
    """
    if not ohlcv_data or len(ohlcv_data) < 30:
        return {'signal': 'neutral', 'confidence': 0.0, 'indicators': {}, 'error': 'Insufficient data'}

    opens = [c[1] for c in ohlcv_data]
    highs = [c[2] for c in ohlcv_data]
    lows = [c[3] for c in ohlcv_data]
    closes = [c[4] for c in ohlcv_data]
    volumes = [c[5] for c in ohlcv_data]

    indicators = {}
    signals = []

    # RSI
    rsi = compute_rsi(closes)
    if rsi:
        indicators['rsi'] = rsi
        signals.append(rsi.signal)

    # MACD
    macd = compute_macd(closes)
    if macd:
        indicators['macd'] = macd
        signals.append(macd.signal)

    # ATR
    atr = compute_atr(highs, lows, closes)
    if atr:
        indicators['atr'] = atr

    # Donchian Channels (20-period)
    donchian_20 = compute_donchian(highs, lows, 20)
    if donchian_20:
        indicators['donchian_20'] = donchian_20

    # Donchian Channels (55-period for longer-term)
    donchian_55 = compute_donchian(highs, lows, 55)
    if donchian_55:
        indicators['donchian_55'] = donchian_55

    # Aggregate signal
    bullish_count = signals.count('bullish')
    bearish_count = signals.count('bearish')
    total = len(signals) if signals else 1

    if bullish_count > bearish_count:
        overall = 'bullish'
        confidence = bullish_count / total
    elif bearish_count > bullish_count:
        overall = 'bearish'
        confidence = bearish_count / total
    else:
        overall = 'neutral'
        confidence = 0.5

    # Current price info
    current_price = closes[-1] if closes else 0
    price_info = {
        'current': current_price,
        'high_24h': max(highs[-6:]) if len(highs) >= 6 else current_price,  # ~24h in 4h candles
        'low_24h': min(lows[-6:]) if len(lows) >= 6 else current_price,
    }

    return {
        'signal': overall,
        'confidence': round(confidence, 3),
        'indicators': indicators,
        'price': price_info,
        'candle_count': len(ohlcv_data),
    }
