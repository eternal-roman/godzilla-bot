"""SatStack bot — orchestrates price polling and zone-weighted accumulation."""

from __future__ import annotations

import logging
import time
from typing import Optional

from .accumulator import Accumulator
from .exchange import ExchangeClient, MockExchangeClient
from .zones import DEFAULT_ZONES, Zone

logger = logging.getLogger(__name__)


class SatStackBot:
    """
    Main bot loop.

    Parameters
    ----------
    exchange : ExchangeClient | MockExchangeClient
        Exchange interface to query prices and execute orders.
    accumulator : Accumulator
        Accumulation engine that decides buy sizes per zone.
    poll_interval : int
        Seconds between price checks.
    max_orders : int | None
        Stop after this many orders (useful for testing). None = run forever.
    """

    def __init__(
        self,
        exchange,
        accumulator: Accumulator,
        poll_interval: int = 60,
        max_orders: Optional[int] = None,
    ):
        self.exchange = exchange
        self.accumulator = accumulator
        self.poll_interval = poll_interval
        self.max_orders = max_orders

    def run(self):
        logger.info("SatStack Engine started. Reference price: $%.2f", self.accumulator.reference_price)
        order_count = 0

        while True:
            try:
                price = self.exchange.get_price()
                logger.debug("Current price: $%.2f", price)

                order = self.accumulator.evaluate(price)

                if order and not order.dry_run:
                    self.exchange.place_market_buy(order.quote_spent)
                    order_count += 1
                    if self.max_orders and order_count >= self.max_orders:
                        logger.info("Reached max_orders=%d, stopping.", self.max_orders)
                        break

            except KeyboardInterrupt:
                logger.info("Interrupted by user.")
                break
            except Exception as exc:
                logger.error("Unexpected error: %s", exc, exc_info=True)

            time.sleep(self.poll_interval)

        summary = self.accumulator.summary()
        logger.info("Session summary: %s", summary)
        return summary
