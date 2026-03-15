"""Exchange interface — thin abstraction over ccxt."""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)


class ExchangeClient:
    """
    Wrapper around a ccxt exchange instance.

    Parameters
    ----------
    exchange : ccxt.Exchange
        A configured ccxt exchange object (e.g. ccxt.coinbase()).
    symbol : str
        Trading pair, e.g. "BTC/USDT".
    """

    def __init__(self, exchange, symbol: str = "BTC/USDT"):
        self.exchange = exchange
        self.symbol = symbol

    def get_price(self) -> float:
        ticker = self.exchange.fetch_ticker(self.symbol)
        return float(ticker["last"])

    def place_market_buy(self, quote_amount: float) -> dict:
        """Place a market buy order for `quote_amount` USD worth of BTC."""
        logger.info("Placing market buy: $%.2f of %s", quote_amount, self.symbol)
        order = self.exchange.create_order(
            symbol=self.symbol,
            type="market",
            side="buy",
            amount=None,
            params={"quoteOrderQty": quote_amount},
        )
        return order

    def get_balance(self, currency: str = "BTC") -> float:
        balance = self.exchange.fetch_balance()
        return float(balance.get("free", {}).get(currency, 0))


class MockExchangeClient:
    """Deterministic mock for testing / dry-run mode."""

    def __init__(self, price: float = 50_000.0, symbol: str = "BTC/USDT"):
        self._price = price
        self.symbol = symbol
        self.orders: list[dict] = []

    def get_price(self) -> float:
        return self._price

    def set_price(self, price: float) -> None:
        self._price = price

    def place_market_buy(self, quote_amount: float) -> dict:
        order = {
            "id": f"mock_{len(self.orders) + 1}",
            "symbol": self.symbol,
            "side": "buy",
            "type": "market",
            "price": self._price,
            "cost": quote_amount,
            "amount": quote_amount / self._price,
            "status": "closed",
        }
        self.orders.append(order)
        return order

    def get_balance(self, currency: str = "BTC") -> float:
        if currency == "BTC":
            return sum(o["amount"] for o in self.orders)
        return 0.0
