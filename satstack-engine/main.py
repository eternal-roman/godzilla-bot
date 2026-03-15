"""Entry point for SatStack Engine."""

import json
import logging
import os
import sys

from satstack_engine.accumulator import Accumulator
from satstack_engine.bot import SatStackBot
from satstack_engine.exchange import MockExchangeClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def load_config(path: str = "config.json") -> dict:
    with open(path) as f:
        return json.load(f)


def main():
    config = load_config()

    dry_run = config.get("dry_run", True)
    reference_price = config["reference_price"]
    base_order_usd = config["base_order_usd"]
    poll_interval = config.get("poll_interval_seconds", 60)

    if dry_run or config.get("use_mock_exchange", False):
        exchange = MockExchangeClient(price=config.get("mock_price", reference_price * 0.92))
        logging.getLogger().info("Using MOCK exchange (dry_run=%s)", dry_run)
    else:
        import ccxt
        ex = getattr(ccxt, config["exchange"])(
            {
                "apiKey": os.environ["EXCHANGE_API_KEY"],
                "secret": os.environ["EXCHANGE_SECRET"],
            }
        )
        from satstack_engine.exchange import ExchangeClient
        exchange = ExchangeClient(ex, symbol=config.get("symbol", "BTC/USDT"))

    accumulator = Accumulator(
        base_order_usd=base_order_usd,
        reference_price=reference_price,
        dry_run=dry_run,
    )

    bot = SatStackBot(
        exchange=exchange,
        accumulator=accumulator,
        poll_interval=poll_interval,
        max_orders=config.get("max_orders"),
    )

    bot.run()


if __name__ == "__main__":
    main()
