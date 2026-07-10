"""Kraken Pro Spot fee calculator.

Authority (prefer in order):
1. Live TradeVolume rates (``live_maker`` / ``live_taker``).
2. Static volume fallback table (spot 30-day volume only).

Fallback table mirrors Kraken Pro Spot Crypto tiers published 2026-07-09
(cross-platform fee schedule). Offline table does **not** model Assets on
Platform (AoP); live TradeVolume rates include the account's effective tier.

Refs:
- https://www.kraken.com/features/fee-schedule
- https://support.kraken.com/articles/cross-platform-fee-tier-changes
Verified: 2026-07-10
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional, Union

logger = logging.getLogger(__name__)


@dataclass
class FeeRates:
    maker: Decimal
    taker: Decimal


@dataclass
class FeeResult:
    entry_fee_usd: Decimal
    exit_fee_usd: Decimal
    round_trip_fee_usd: Decimal
    fee_pct: Decimal  # round-trip as percent of trade size
    break_even_pct: Decimal


# Spot Crypto volume thresholds (USD 30d) → maker/taker fraction.
# Source: Kraken fee schedule Spot Crypto table (2026-07-09).
KRAKEN_FEE_TIERS = [
    (Decimal("0"), FeeRates(Decimal("0.0040"), Decimal("0.0080"))),  # Tier 1
    (Decimal("2500"), FeeRates(Decimal("0.0030"), Decimal("0.0060"))),  # Tier 2
    (Decimal("10000"), FeeRates(Decimal("0.0022"), Decimal("0.0038"))),  # Tier 3
    (Decimal("25000"), FeeRates(Decimal("0.0020"), Decimal("0.0035"))),  # Tier 4
    (Decimal("50000"), FeeRates(Decimal("0.0015"), Decimal("0.0030"))),  # Tier 5
    (Decimal("100000"), FeeRates(Decimal("0.0012"), Decimal("0.0025"))),  # Tier 6
    (Decimal("250000"), FeeRates(Decimal("0.0010"), Decimal("0.0022"))),  # Tier 7
    (Decimal("500000"), FeeRates(Decimal("0.0008"), Decimal("0.0020"))),  # Tier 8
    (Decimal("1000000"), FeeRates(Decimal("0.0006"), Decimal("0.0018"))),  # Tier 9
    (Decimal("2500000"), FeeRates(Decimal("0.0004"), Decimal("0.0015"))),  # Tier 10
    (Decimal("5000000"), FeeRates(Decimal("0.0002"), Decimal("0.0012"))),  # Tier 11
    (Decimal("10000000"), FeeRates(Decimal("0.0000"), Decimal("0.0010"))),  # Tier 12
    (Decimal("50000000"), FeeRates(Decimal("0.0000"), Decimal("0.0009"))),  # Pro 1
    (Decimal("100000000"), FeeRates(Decimal("0.0000"), Decimal("0.0008"))),  # Pro 2
    (Decimal("250000000"), FeeRates(Decimal("0.0000"), Decimal("0.0007"))),  # Pro 3
    (Decimal("400000000"), FeeRates(Decimal("0.0000"), Decimal("0.0006"))),  # Pro 4
    (Decimal("500000000"), FeeRates(Decimal("0.0000"), Decimal("0.0005"))),  # Pro 5
]

STARTER_ROUND_TRIP_FEE_PCT = (
    KRAKEN_FEE_TIERS[0][1].maker + KRAKEN_FEE_TIERS[0][1].taker
) * Decimal("100")  # 1.20


def get_fee_rates(volume_30d_usd: Decimal = Decimal("0")) -> FeeRates:
    """Volume-only fallback rates (no AoP). Prefer live TradeVolume in production."""
    rates = KRAKEN_FEE_TIERS[0][1]
    for threshold, tier_rates in KRAKEN_FEE_TIERS:
        if volume_30d_usd >= threshold:
            rates = tier_rates
    return rates


def _to_decimal(value: Union[str, int, float, Decimal, None], default: str = "0") -> Decimal:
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
    """Parse Kraken TradeVolume JSON into volume + maker/taker rates."""
    body = payload.get("result", payload)
    volume = _to_decimal(body.get("volume") or body.get("volume_30d_usd") or "0")

    fees = body.get("fees") or {}
    fees_maker = body.get("fees_maker") or {}

    def _pick_fee(mapping: Dict[str, Any]) -> Optional[Decimal]:
        if not mapping:
            return None
        if pair_hint and pair_hint in mapping:
            entry = mapping[pair_hint]
            if isinstance(entry, dict):
                return _to_decimal(entry.get("fee"))
            return _to_decimal(entry)
        for _k, entry in mapping.items():
            if isinstance(entry, dict):
                return _to_decimal(entry.get("fee"))
            return _to_decimal(entry)
        return None

    taker = _pick_fee(fees)
    maker = _pick_fee(fees_maker)

    if maker is None or taker is None:
        fallback = get_fee_rates(volume)
        maker = maker if maker is not None else fallback.maker
        taker = taker if taker is not None else fallback.taker

    return {
        "volume_30d_usd": volume,
        "maker": maker,
        "taker": taker,
    }


def calculate_fees(
    trade_amount_usd: Decimal,
    entry_type: str = "maker",
    exit_type: str = "taker",
    volume_30d_usd: Decimal = Decimal("0"),
    live_maker: Optional[Decimal] = None,
    live_taker: Optional[Decimal] = None,
) -> FeeResult:
    """Round-trip fees. Prefer live rates when both provided."""
    if live_maker is not None and live_taker is not None:
        rates = FeeRates(maker=live_maker, taker=live_taker)
    else:
        rates = get_fee_rates(volume_30d_usd)

    entry_rate = rates.maker if entry_type == "maker" else rates.taker
    exit_rate = rates.maker if exit_type == "maker" else rates.taker

    entry_fee = trade_amount_usd * entry_rate
    exit_fee = trade_amount_usd * exit_rate
    total = entry_fee + exit_fee
    fee_pct = (total / trade_amount_usd * 100) if trade_amount_usd > 0 else Decimal("0")

    return FeeResult(
        entry_fee_usd=entry_fee,
        exit_fee_usd=exit_fee,
        round_trip_fee_usd=total,
        fee_pct=fee_pct,
        break_even_pct=fee_pct,
    )


def is_trade_viable(
    entry_price: Decimal,
    target_price: Decimal,
    trade_amount_usd: Decimal,
    volume_30d_usd: Decimal = Decimal("0"),
    live_maker: Optional[Decimal] = None,
    live_taker: Optional[Decimal] = None,
) -> Dict[str, Any]:
    """True if expected price move covers round-trip fees."""
    if entry_price <= 0:
        return {"viable": False, "reason": "Invalid entry price"}

    fees = calculate_fees(
        trade_amount_usd,
        volume_30d_usd=volume_30d_usd,
        live_maker=live_maker,
        live_taker=live_taker,
    )

    price_change_pct = ((target_price - entry_price) / entry_price) * 100
    gross_profit = (price_change_pct / 100) * trade_amount_usd
    net_profit = gross_profit - fees.round_trip_fee_usd
    net_pct = (net_profit / trade_amount_usd * 100) if trade_amount_usd > 0 else Decimal("0")

    return {
        "viable": net_profit > 0,
        "gross_profit_usd": float(gross_profit),
        "net_profit_usd": float(net_profit),
        "fee_cost_usd": float(fees.round_trip_fee_usd),
        "fee_pct": float(fees.fee_pct),
        "break_even_pct": float(fees.break_even_pct),
        "expected_return_pct": float(net_pct),
        "price_change_pct": float(price_change_pct),
    }
