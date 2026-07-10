"""Core domain entities for the trading system."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from .value_objects import Price, Quantity, Money, TradingPair, TradeId
from .enums import TradeSide, TradeStatus, OrderType


@dataclass
class Trade:
    """Represents a trade order."""

    id: TradeId
    pair: TradingPair
    side: TradeSide
    quantity: Quantity
    price: Price
    order_type: OrderType
    status: TradeStatus
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    executed_at: Optional[datetime] = None
    executed_price: Optional[Price] = None
    stop_loss: Optional[Price] = None
    take_profit: Optional[Price] = None
    cancel_reason: Optional[str] = None
    fee_cost: float = 0.0  # single-leg fee paid (BUY=entry, SELL=exit)
    fee_currency: Optional[str] = None  # e.g. USD, BTC — None means assume quote
    venue_trade_id: Optional[str] = None  # exchange fill/trade id (dedupe key)
    venue_order_id: Optional[str] = None  # exchange order id
    client_order_id: Optional[str] = None  # local cl_ord_id when set

    @classmethod
    def create_market_buy(
        cls, pair: TradingPair, quantity: Quantity, price: Price,
        stop_loss: Optional[Price] = None, take_profit: Optional[Price] = None
    ) -> 'Trade':
        return cls(
            id=TradeId.generate(), pair=pair, side=TradeSide.BUY,
            quantity=quantity, price=price, order_type=OrderType.MARKET,
            status=TradeStatus.PENDING, stop_loss=stop_loss, take_profit=take_profit,
        )

    @classmethod
    def create_market_sell(
        cls, pair: TradingPair, quantity: Quantity, price: Price,
        stop_loss: Optional[Price] = None, take_profit: Optional[Price] = None
    ) -> 'Trade':
        return cls(
            id=TradeId.generate(), pair=pair, side=TradeSide.SELL,
            quantity=quantity, price=price, order_type=OrderType.MARKET,
            status=TradeStatus.PENDING, stop_loss=stop_loss, take_profit=take_profit,
        )

    @classmethod
    def create_limit_buy(
        cls, pair: TradingPair, quantity: Quantity, price: Price,
        stop_loss: Optional[Price] = None, take_profit: Optional[Price] = None
    ) -> 'Trade':
        return cls(
            id=TradeId.generate(), pair=pair, side=TradeSide.BUY,
            quantity=quantity, price=price, order_type=OrderType.LIMIT,
            status=TradeStatus.PENDING, stop_loss=stop_loss, take_profit=take_profit,
        )

    @classmethod
    def create_limit_sell(
        cls, pair: TradingPair, quantity: Quantity, price: Price,
        stop_loss: Optional[Price] = None, take_profit: Optional[Price] = None
    ) -> 'Trade':
        return cls(
            id=TradeId.generate(), pair=pair, side=TradeSide.SELL,
            quantity=quantity, price=price, order_type=OrderType.LIMIT,
            status=TradeStatus.PENDING, stop_loss=stop_loss, take_profit=take_profit,
        )

    def execute(self, executed_price: Price) -> None:
        if self.status != TradeStatus.PENDING:
            raise ValueError(f"Cannot execute trade in status {self.status}")
        self.status = TradeStatus.EXECUTED
        self.executed_at = datetime.now(timezone.utc)
        self.executed_price = executed_price

    def cancel(self, reason: str) -> None:
        if self.status != TradeStatus.PENDING:
            raise ValueError(f"Cannot cancel trade in status {self.status}")
        self.status = TradeStatus.CANCELLED
        self.cancel_reason = reason

    def calculate_value(self) -> Money:
        return Money(self.quantity.value * self.price.value, self.pair.quote)


@dataclass
class Position:
    """Represents a trading position."""

    asset: str
    quantity: Quantity
    entry_price: Price
    is_closed: bool = False
    exit_price: Optional[Price] = None
    realized_pnl: Optional[Money] = None
    stop_loss: Optional[Price] = None
    take_profit: Optional[Price] = None
    created_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    quote_currency: str = "USD"

    @property
    def trading_pair_symbol(self) -> str:
        """CCXT-style symbol for orders and tickers (e.g. BTC/USD, ETH/EUR)."""
        return f"{self.asset}/{self.quote_currency}"

    @property
    def cost_basis(self) -> Money:
        return Money(self.quantity.value * self.entry_price.value, self.quote_currency)

    def calculate_unrealized_pnl(self, current_price: Price) -> Money:
        if self.is_closed:
            return Money(0, self.quote_currency)
        current_value = self.quantity.value * current_price.value
        cost = self.quantity.value * self.entry_price.value
        return Money(current_value - cost, self.quote_currency)

    def calculate_pnl_percentage(self, current_price: Price) -> Decimal:
        """Calculate PnL as percentage points (e.g., 5.0 means 5%)."""
        if self.is_closed or self.entry_price.value == 0:
            return Decimal('0')
        return ((current_price.value - self.entry_price.value) / self.entry_price.value) * 100

    def calculate_current_value(self, current_price: Price) -> Money:
        return Money(self.quantity.value * current_price.value, self.quote_currency)

    def add_to_position(self, quantity: Quantity, price: Price) -> None:
        """Add to position using weighted-average entry price.

        NOTE: This uses weighted-average cost, NOT FIFO.  The FIFO cost-basis
        calculation lives in portfolio_tracker.py (``_compute_fifo_cost_basis``)
        and is used for P&L reporting.  This method is intentionally simpler
        because it only tracks the blended entry for stop-loss / take-profit
        placement, not for tax-lot accounting.
        """
        if self.is_closed:
            raise ValueError("Cannot add to a closed position")
        if quantity.is_zero():
            raise ValueError("Cannot add zero quantity to a position")
        total_cost = self.quantity.value * self.entry_price.value + quantity.value * price.value
        total_quantity = self.quantity.value + quantity.value
        self.quantity = Quantity(total_quantity)
        if total_quantity != 0:
            self.entry_price = Price(total_cost / total_quantity)

    def reduce(self, quantity: Quantity) -> None:
        """Reduce position quantity without closing it (partial exit).

        Entry price is preserved (remaining lots keep their cost basis).
        Raises if the reduction would be <= 0; callers should use
        ``close()`` for full exits.
        """
        if self.is_closed:
            raise ValueError("Cannot reduce a closed position")
        if quantity.is_zero():
            raise ValueError("Cannot reduce by zero quantity")
        if quantity.value >= self.quantity.value:
            raise ValueError(
                "Reduction quantity >= position quantity; use close() instead"
            )
        self.quantity = Quantity(self.quantity.value - quantity.value)

    def close(self, exit_price: Price) -> None:
        if self.is_closed:
            raise ValueError("Position is already closed")
        self.is_closed = True
        self.exit_price = exit_price
        self.closed_at = datetime.now(timezone.utc)
        exit_value = self.quantity.value * exit_price.value
        entry_value = self.quantity.value * self.entry_price.value
        self.realized_pnl = Money(exit_value - entry_value, self.quote_currency)


@dataclass
class MarketData:
    """Represents market data for a trading pair."""

    pair: TradingPair
    bid: Price
    ask: Price
    last: Price
    volume: Quantity
    timestamp: datetime
    high_24h: Optional[Price] = None
    low_24h: Optional[Price] = None
    vwap_24h: Optional[Price] = None

    def calculate_spread(self) -> Price:
        return Price(self.ask.value - self.bid.value)

    def calculate_spread_percentage(self) -> Decimal:
        mid = (self.bid.value + self.ask.value) / 2
        if mid == 0:
            return Decimal('0')
        return ((self.ask.value - self.bid.value) / mid) * 100

    def calculate_mid_price(self) -> Price:
        return Price((self.bid.value + self.ask.value) / 2)
