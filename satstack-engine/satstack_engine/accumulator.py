"""Zone-weighted accumulation logic."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .zones import Zone, get_active_zone, DEFAULT_ZONES

logger = logging.getLogger(__name__)


@dataclass
class Order:
    timestamp: datetime
    zone_label: str
    price: float
    base_amount: float   # BTC
    quote_spent: float   # USD
    weight: float
    dry_run: bool = False


@dataclass
class AccumulationState:
    total_btc: float = 0.0
    total_spent: float = 0.0
    orders: list[Order] = field(default_factory=list)

    @property
    def average_price(self) -> Optional[float]:
        if self.total_btc == 0:
            return None
        return self.total_spent / self.total_btc


class Accumulator:
    """
    Decides how much BTC to buy based on which price zone is active.

    Parameters
    ----------
    base_order_usd : float
        Dollar amount for a zone-weight-1.0 (Z1) order.
    reference_price : float
        The anchor price used to determine zone thresholds.
        Typically the recent ATH, 200-day MA, or a manually set level.
    zones : list[Zone]
        Zone ladder to use; defaults to DEFAULT_ZONES.
    dry_run : bool
        If True, simulate orders without placing real trades.
    """

    def __init__(
        self,
        base_order_usd: float,
        reference_price: float,
        zones=None,
        dry_run: bool = False,
    ):
        self.base_order_usd = base_order_usd
        self.reference_price = reference_price
        self.zones = zones or DEFAULT_ZONES
        self.dry_run = dry_run
        self.state = AccumulationState()

    def evaluate(self, current_price: float) -> Optional[Order]:
        """Evaluate current price and return an Order if a buy is warranted."""
        zone = get_active_zone(current_price, self.reference_price, self.zones)
        if zone is None:
            logger.info("Price %.2f is at or above reference %.2f — no buy.", current_price, self.reference_price)
            return None

        quote_amount = self.base_order_usd * zone.weight
        btc_amount = quote_amount / current_price

        order = Order(
            timestamp=datetime.now(timezone.utc),
            zone_label=zone.label,
            price=current_price,
            base_amount=btc_amount,
            quote_spent=quote_amount,
            weight=zone.weight,
            dry_run=self.dry_run,
        )

        if not self.dry_run:
            self.state.total_btc += btc_amount
            self.state.total_spent += quote_amount
            self.state.orders.append(order)

        logger.info(
            "[%s] %s | price=$%.2f | buy=$%.2f (%.6f BTC) | weight=%.1fx",
            "DRY" if self.dry_run else "LIVE",
            zone.label,
            current_price,
            quote_amount,
            btc_amount,
            zone.weight,
        )
        return order

    def summary(self) -> dict:
        return {
            "total_btc_accumulated": round(self.state.total_btc, 8),
            "total_usd_spent": round(self.state.total_spent, 2),
            "average_price": round(self.state.average_price or 0, 2),
            "order_count": len(self.state.orders),
        }
