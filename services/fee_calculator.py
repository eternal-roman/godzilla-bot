"""Kraken fee calculator with accurate tier-based fee structure.

Fee authority (in order):
1. Live TradeVolume rates when provided (``live_maker`` / ``live_taker``).
2. Fallback tier table aligned with kraken-cli fee-optimization skill
   (starter maker 0.16% / taker 0.26%) and typical Pro volume steps.

Source: C:\\Users\\elamj\\Dev\\kraken-cli skills/kraken-fee-optimization
Last verified: 2026-07-10
"""

import logging
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from typing import Dict, Any, Optional, Union

logger = logging.getLogger(__name__)


@dataclass
class FeeRates:
    """Fee rates for maker and taker orders."""
    maker: Decimal
    taker: Decimal


@dataclass
class FeeResult:
    """Result of a fee calculation."""
    entry_fee_usd: Decimal
    exit_fee_usd: Decimal
    round_trip_fee_usd: Decimal
    fee_pct: Decimal  # total round-trip as percent of trade size
    break_even_pct: Decimal  # minimum price move to break even


# Kraken Pro Spot Crypto fee tiers (30-day volume thresholds in USD).
# Tier-0 matches kraken-cli skill starter rates (0.16% maker / 0.26% taker).
# Higher tiers follow published Pro steps (re-verify via TradeVolume periodically).
KRAKEN_FEE_TIERS = [
    (Decimal('0'),           FeeRates(Decimal('0.0016'), Decimal('0.0026'))),   # $0+
    (Decimal('10000'),       FeeRates(Decimal('0.0014'), Decimal('0.0024'))),   # $10K+
    (Decimal('50000'),       FeeRates(Decimal('0.0012'), Decimal('0.0022'))),   # $50K+
    (Decimal('100000'),      FeeRates(Decimal('0.0010'), Decimal('0.0020'))),   # $100K+
    (Decimal('250000'),      FeeRates(Decimal('0.0008'), Decimal('0.0018'))),   # $250K+
    (Decimal('500000'),      FeeRates(Decimal('0.0006'), Decimal('0.0016'))),   # $500K+
    (Decimal('1000000'),     FeeRates(Decimal('0.0004'), Decimal('0.0014'))),   # $1M+
    (Decimal('2500000'),     FeeRates(Decimal('0.0002'), Decimal('0.0012'))),   # $2.5M+
    (Decimal('5000000'),     FeeRates(Decimal('0.0000'), Decimal('0.0010'))),   # $5M+
    (Decimal('10000000'),    FeeRates(Decimal('0.0000'), Decimal('0.0008'))),   # $10M+
    (Decimal('100000000'),   FeeRates(Decimal('0.0000'), Decimal('0.0006'))),   # $100M+
    (Decimal('500000000'),   FeeRates(Decimal('0.0000'), Decimal('0.0004'))),   # $500M+
]

# Round-trip at starter (maker+taker) as percent points for fallbacks
STARTER_ROUND_TRIP_FEE_PCT = (
    KRAKEN_FEE_TIERS[0][1].maker + KRAKEN_FEE_TIERS[0][1].taker
) * Decimal('100')  # 0.42


def get_fee_rates(volume_30d_usd: Decimal = Decimal('0')) -> FeeRates:
    """Get fee rates based on 30-day trading volume (fallback table)."""
    rates = KRAKEN_FEE_TIERS[0][1]
    for threshold, tier_rates in KRAKEN_FEE_TIERS:
        if volume_30d_usd >= threshold:
            rates = tier_rates
    return rates


def _to_decimal(value: Union[str, int, float, Decimal, None], default: str = '0') -> Decimal:
    if value is None:
        return Decimal(default)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def parse_trade_volume_payload(
    payload: Dict[str, Any],
    pair_hint: Optional[str] = None,
) -> Dict[str, Decimal]:
    """Parse Kraken TradeVolume / kraken volume JSON into rates + volume.

    Accepts either raw API ``result`` or a fixture that already is the result body.
    """
    body = payload.get('result', payload)
    volume = _to_decimal(body.get('volume') or body.get('volume_30d_usd') or '0')

    maker = None
    taker = None
    fees = body.get('fees') or {}
    fees_maker = body.get('fees_maker') or {}

    def _pick_fee(mapping: Dict[str, Any]) -> Optional[Decimal]:
        if not mapping:
            return None
        if pair_hint and pair_hint in mapping:
            entry = mapping[pair_hint]
            if isinstance(entry, dict):
                return _to_decimal(entry.get('fee'))
            return _to_decimal(entry)
        # first entry
        for _k, entry in mapping.items():
            if isinstance(entry, dict):
                return _to_decimal(entry.get('fee'))
            return _to_decimal(entry)
        return None

    taker = _pick_fee(fees)
    maker = _pick_fee(fees_maker)

    if maker is None or taker is None:
        fallback = get_fee_rates(volume)
        maker = maker if maker is not None else fallback.maker
        taker = taker if taker is not None else fallback.taker

    return {
        'volume_30d_usd': volume,
        'maker': maker,
        'taker': taker,
    }


def calculate_fees(
    trade_amount_usd: Decimal,
    entry_type: str = 'maker',
    exit_type: str = 'taker',
    volume_30d_usd: Decimal = Decimal('0'),
    live_maker: Optional[Decimal] = None,
    live_taker: Optional[Decimal] = None,
) -> FeeResult:
    """Calculate accurate round-trip trading fees.

    Prefers live_maker/live_taker when both provided; else tier table from volume.
    """
    if live_maker is not None and live_taker is not None:
        rates = FeeRates(maker=live_maker, taker=live_taker)
    else:
        rates = get_fee_rates(volume_30d_usd)

    entry_rate = rates.maker if entry_type == 'maker' else rates.taker
    exit_rate = rates.maker if exit_type == 'maker' else rates.taker

    entry_fee = trade_amount_usd * entry_rate
    exit_fee = trade_amount_usd * exit_rate
    total = entry_fee + exit_fee

    fee_pct = (total / trade_amount_usd * 100) if trade_amount_usd > 0 else Decimal('0')
    break_even = fee_pct

    return FeeResult(
        entry_fee_usd=entry_fee,
        exit_fee_usd=exit_fee,
        round_trip_fee_usd=total,
        fee_pct=fee_pct,
        break_even_pct=break_even,
    )


def is_trade_viable(
    entry_price: Decimal,
    target_price: Decimal,
    trade_amount_usd: Decimal,
    volume_30d_usd: Decimal = Decimal('0'),
    live_maker: Optional[Decimal] = None,
    live_taker: Optional[Decimal] = None,
) -> Dict[str, Any]:
    """Assess whether a trade is profitable after fees."""
    if entry_price <= 0:
        return {'viable': False, 'reason': 'Invalid entry price'}

    fees = calculate_fees(
        trade_amount_usd,
        volume_30d_usd=volume_30d_usd,
        live_maker=live_maker,
        live_taker=live_taker,
    )

    price_change_pct = ((target_price - entry_price) / entry_price) * 100
    gross_profit = (price_change_pct / 100) * trade_amount_usd
    net_profit = gross_profit - fees.round_trip_fee_usd
    net_pct = (net_profit / trade_amount_usd * 100) if trade_amount_usd > 0 else Decimal('0')

    return {
        'viable': net_profit > 0,
        'gross_profit_usd': float(gross_profit),
        'net_profit_usd': float(net_profit),
        'fee_cost_usd': float(fees.round_trip_fee_usd),
        'fee_pct': float(fees.fee_pct),
        'break_even_pct': float(fees.break_even_pct),
        'expected_return_pct': float(net_pct),
        'price_change_pct': float(price_change_pct),
    }
