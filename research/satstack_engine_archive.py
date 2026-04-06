"""
SatStack Engine — zone-weighted BTC accumulation bot with Claude AI advisory layer.

Extracted from branch: claude/init-satstack-engine-EnPRe
Key commits:
  71fcd2f  Initial commit: zone-weighted BTC accumulation bot + strategy plan
  b99543e  feat: add AI advisor layer to satstack-engine (v2)
  221d1df  feat: SatStackEngine — strategy memo bridge + Opus→Sonnet wiring

Status: FUNCTIONAL on its own branch. NOT wired into GodzillaBot production.
This is a SEPARATE project: a long-term BTC accumulation strategy with
zone-weighted DCA and a Claude Opus macro layer. It is architecturally
distinct from GodzillaBot (active trading, multi-pair, EMA regime).

Integration checklist (if you want to merge the ideas, NOT the code):
  1. The zone-weighted accumulation concept (Accumulator / Zone classes) can be
     adapted as a BTC-specific strategy inside StrategyEngine, selectable when
     the regime is 'strong_downtrend' + supply_in_profit < 45%.
  2. The StrategyMemoReader pattern (Opus sets macro context, Sonnet executes)
     is directly applicable to GodzillaBot: AIDecisionEngine._quick_screen could
     read a daily strategy_memo.json produced by a separate Opus call.
  3. The SelfCorrector (tracks fill slippage and injects corrections into the next
     cycle's prompt) is a clean pattern worth adopting in TradeJournal.

Why it was excluded: SatStack targets BTC-only long-term accumulation; GodzillaBot
is a short/medium-term multi-pair active trader. Merging the strategies would
require resolving conflicting objective functions (DCA accumulation vs. active PnL).

# FUTURE_RESEARCH [MEDIUM — GATE]:
# Zone-weighted BTC accumulation as a secondary strategy mode alongside active trading.
# Concrete implementation sketch: ~150 lines — new AccumulationStrategy class in
#   godzillabot/services/, selectable from StrategyEngine when regime is
#   'strong_downtrend' and supply_in_profit < 45% (on-chain gate, see Research/).
# Gate: only after supply_in_profit on-chain data pipeline is built and validated
#   (see Research/research_and_integration.md Camp A thesis).
# Do NOT implement until the gate condition is met.

# FUTURE_RESEARCH [LOW — GATE]:
# Opus→Sonnet strategy memo bridge: daily Opus call sets macro stance + conviction floor,
#   Sonnet uses it each cycle instead of prompting from scratch.
# Concrete sketch: ~200 lines — StrategyMemoReader + once-daily Opus call,
#   memo injected into AIDecisionEngine._build_prompt().
# Gate: after 30+ live trading days with decision logs, so there is enough context
#   to evaluate whether the Opus macro layer improves decision quality.
# Do NOT implement until the gate condition is met.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional


# ---------------------------------------------------------------------------
# Zone definitions
# ---------------------------------------------------------------------------

@dataclass
class Zone:
    """A price zone with associated buy weight."""
    label: str
    lower_pct: float   # % below reference price (positive = below)
    upper_pct: float
    weight: float      # relative allocation weight
    description: str

    def contains(self, current_price: float, reference_price: float) -> bool:
        lower = reference_price * (1 - self.upper_pct / 100)
        upper = reference_price * (1 - self.lower_pct / 100)
        return lower <= current_price < upper


DEFAULT_ZONES: List[Zone] = [
    Zone("Z1", lower_pct=0,  upper_pct=5,  weight=1.0, description="Near reference (0–5% below)"),
    Zone("Z2", lower_pct=5,  upper_pct=10, weight=2.0, description="Mild dip (5–10% below)"),
    Zone("Z3", lower_pct=10, upper_pct=15, weight=3.0, description="Moderate dip (10–15% below)"),
    Zone("Z4", lower_pct=15, upper_pct=25, weight=5.0, description="Deep dip (15–25% below)"),
    Zone("Z5", lower_pct=25, upper_pct=50, weight=8.0, description="Capitulation zone (25–50% below)"),
]


def get_active_zone(
    current_price: float,
    reference_price: float,
    zones: Optional[List[Zone]] = None,
) -> Optional[Zone]:
    """Return the zone containing current_price, or None if above reference."""
    for zone in (zones or DEFAULT_ZONES):
        if zone.contains(current_price, reference_price):
            return zone
    return None


# ---------------------------------------------------------------------------
# Accumulation state tracking
# ---------------------------------------------------------------------------

@dataclass
class AccumulationOrder:
    timestamp: datetime
    zone_label: str
    price: float
    base_amount: float    # BTC
    quote_spent: float    # USD
    weight: float
    dry_run: bool = False


@dataclass
class AccumulationState:
    total_btc: float = 0.0
    total_spent: float = 0.0
    orders: List[AccumulationOrder] = field(default_factory=list)

    @property
    def average_price(self) -> Optional[float]:
        return self.total_spent / self.total_btc if self.total_btc > 0 else None


class Accumulator:
    """
    Decides how much BTC to buy based on which price zone is active.

    Parameters
    ----------
    base_order_usd : float
        Dollar amount for a zone-weight-1.0 (Z1) order.
    reference_price : float
        Anchor price used to determine zone thresholds.
        Typically the recent ATH, 200-day MA, or manually set level.
    zones : list[Zone]
        Zone ladder. Defaults to DEFAULT_ZONES.
    """

    def __init__(
        self,
        base_order_usd: float,
        reference_price: float,
        zones: Optional[List[Zone]] = None,
    ):
        self._base_order_usd = base_order_usd
        self._reference_price = reference_price
        self._zones = zones or DEFAULT_ZONES
        self.state = AccumulationState()

    def order_size_usd(self, zone: Zone) -> float:
        return self._base_order_usd * zone.weight

    def should_buy(self, current_price: float) -> Optional[Zone]:
        """Return the active zone if conditions warrant a buy, else None."""
        return get_active_zone(current_price, self._reference_price, self._zones)

    def record_fill(
        self,
        zone: Zone,
        price: float,
        base_amount: float,
        quote_spent: float,
        dry_run: bool = False,
    ) -> AccumulationOrder:
        order = AccumulationOrder(
            timestamp=datetime.now(timezone.utc),
            zone_label=zone.label,
            price=price,
            base_amount=base_amount,
            quote_spent=quote_spent,
            weight=zone.weight,
            dry_run=dry_run,
        )
        if not dry_run:
            self.state.total_btc += base_amount
            self.state.total_spent += quote_spent
            self.state.orders.append(order)
        return order
