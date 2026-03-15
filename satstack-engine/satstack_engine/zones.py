"""Price zone definitions for zone-weighted BTC accumulation."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class Zone:
    """A price zone with associated buy weight."""

    label: str
    lower_pct: float  # % below reference price (positive = below)
    upper_pct: float
    weight: float     # relative allocation weight
    description: str

    def contains(self, current_price: float, reference_price: float) -> bool:
        lower = reference_price * (1 - self.upper_pct / 100)
        upper = reference_price * (1 - self.lower_pct / 100)
        return lower <= current_price < upper


# Default zone ladder — deeper discount → heavier buy
DEFAULT_ZONES: list[Zone] = [
    Zone("Z1", lower_pct=0,  upper_pct=5,  weight=1.0, description="Near reference (0–5% below)"),
    Zone("Z2", lower_pct=5,  upper_pct=10, weight=2.0, description="Mild dip (5–10% below)"),
    Zone("Z3", lower_pct=10, upper_pct=15, weight=3.0, description="Moderate dip (10–15% below)"),
    Zone("Z4", lower_pct=15, upper_pct=25, weight=5.0, description="Deep dip (15–25% below)"),
    Zone("Z5", lower_pct=25, upper_pct=50, weight=8.0, description="Capitulation zone (25–50% below)"),
]


def get_active_zone(
    current_price: float,
    reference_price: float,
    zones: Optional[list[Zone]] = None,
) -> Optional[Zone]:
    """Return the zone that current_price falls into, or None if above reference."""
    zones = zones or DEFAULT_ZONES
    for zone in zones:
        if zone.contains(current_price, reference_price):
            return zone
    return None
