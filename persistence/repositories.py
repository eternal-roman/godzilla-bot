"""Consolidated database repositories for trades, positions, and market data."""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from decimal import Decimal
from typing import Optional, List, Dict, Any
from constants import USD_EQUIVALENTS, USD_STABLECOINS
from core.value_objects import TradingPair, Price, Quantity, TradeId, Money
from core.entities import Trade, Position, MarketData
from core.enums import TradeSide, TradeStatus, OrderType
from .database import Database

logger = logging.getLogger(__name__)


class TradeRepository:
    """Repository for trade persistence."""

    def __init__(self, db: Database):
        self._db = db

    async def save(self, trade: Trade, *, commit: bool = True) -> None:
        await self._db.execute("""
            INSERT OR REPLACE INTO trades
            (id, pair_base, pair_quote, side, order_type, quantity, price,
             status, created_at, executed_at, executed_price, stop_loss, take_profit,
             cancel_reason, fee_cost, fee_currency, venue_trade_id, venue_order_id,
             client_order_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(trade.id), trade.pair.base, trade.pair.quote,
            trade.side.value, trade.order_type.value,
            float(trade.quantity.value), float(trade.price.value),
            trade.status.value, trade.created_at.isoformat(),
            trade.executed_at.isoformat() if trade.executed_at else None,
            float(trade.executed_price.value) if trade.executed_price else None,
            float(trade.stop_loss.value) if trade.stop_loss else None,
            float(trade.take_profit.value) if trade.take_profit else None,
            trade.cancel_reason,
            float(trade.fee_cost) if trade.fee_cost is not None else 0.0,
            trade.fee_currency,
            trade.venue_trade_id,
            trade.venue_order_id,
            trade.client_order_id,
        ))
        if commit:
            await self._db.commit()

    async def get(self, trade_id: str) -> Optional[Trade]:
        row = await self._db.fetchone("SELECT * FROM trades WHERE id = ?", (trade_id,))
        return self._row_to_trade(row) if row else None

    async def get_by_venue_trade_id(self, venue_trade_id: str) -> Optional[Trade]:
        """Lookup by exchange fill id (dedupe for history sync)."""
        if not venue_trade_id:
            return None
        row = await self._db.fetchone(
            "SELECT * FROM trades WHERE venue_trade_id = ?",
            (venue_trade_id,),
        )
        return self._row_to_trade(row) if row else None

    async def find_by_pair(self, base: str, quote: str) -> List[Trade]:
        rows = await self._db.fetchall(
            "SELECT * FROM trades WHERE pair_base = ? AND pair_quote = ? ORDER BY created_at DESC",
            (base, quote),
        )
        return [self._row_to_trade(r) for r in rows]

    async def get_trade_history_for_asset(
        self, asset: str, quotes: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Get trade history for an asset across USD-equivalent quotes.

        Queries USD, USDC, and USDT by default. All three are treated as
        USD-equivalent for FIFO cost basis (1 USDC/USDT ~= 1 USD).
        Only USD-family quotes are included to avoid mixing unrelated
        currencies (e.g. BTC/EUR).
        """
        if quotes is None:
            quotes = list(USD_EQUIVALENTS)
        if not quotes:
            return []
        placeholders = ','.join('?' * len(quotes))
        rows = await self._db.fetchall(
            f"SELECT * FROM trades WHERE pair_base = ? AND pair_quote IN ({placeholders}) "
            "AND status = 'EXECUTED' ORDER BY created_at ASC",
            (asset, *quotes),
        )
        result = []
        for r in rows:
            price = r['executed_price'] if r['executed_price'] is not None else r['price']
            qty = r['quantity']
            fee_ccy = None
            try:
                fee_ccy = r['fee_currency']
            except (IndexError, KeyError, TypeError):
                fee_ccy = None
            result.append({
                'id': r['id'], 'side': r['side'].lower(),
                'amount': qty,
                'price': price,
                'cost': price * qty,
                'fee': {
                    'cost': r['fee_cost'] if r['fee_cost'] is not None else 0,
                    'currency': fee_ccy,
                },
                'timestamp': r['created_at'],
                'pair': f"{r['pair_base']}/{r['pair_quote']}",
                'venue_trade_id': _optional_str(r, 'venue_trade_id'),
            })
        return result

    async def get_implicit_quote_trades(
        self, quote_asset: str,
    ) -> List[Dict[str, Any]]:
        """Get implicit trades of a quote currency from cross-pair trades.

        When someone BUYs BTC/USDC, they implicitly SELL USDC.
        When someone SELLs BTC/USDC, they implicitly BUY USDC.
        This method returns those implicit trades so FIFO cost basis
        for the quote currency (e.g. USDC) accounts for spending.
        """
        if quote_asset not in USD_STABLECOINS:
            raise ValueError(
                f"get_implicit_quote_trades called with non-stablecoin {quote_asset}"
            )
        rows = await self._db.fetchall(
            "SELECT * FROM trades WHERE pair_quote = ? "
            "AND status = 'EXECUTED' ORDER BY created_at ASC",
            (quote_asset,),
        )
        result = []
        for r in rows:
            price = r['executed_price'] if r['executed_price'] is not None else r['price']
            qty = r['quantity']
            # Amount of quote currency involved = base qty * price
            quote_amount = qty * price
            # Flip the side: BUY base = SELL quote, SELL base = BUY quote
            original_side = r['side'].lower()
            implicit_side = 'sell' if original_side == 'buy' else 'buy'
            result.append({
                'id': r['id'] + '_quote',
                'side': implicit_side,
                'amount': quote_amount,
                'price': 1.0,  # assumes USD-pegged stablecoin (USDC, USDT, DAI)
                'cost': quote_amount,
                'fee': {'cost': 0},  # fee already counted on the base side
                'timestamp': r['created_at'],
                'pair': f"{quote_asset}/USD",
            })
        return result

    def _row_to_trade(self, row) -> Trade:
        return Trade(
            id=TradeId(row['id']),
            pair=TradingPair(row['pair_base'], row['pair_quote']),
            side=TradeSide(row['side']),
            quantity=Quantity(row['quantity']),
            price=Price(row['price']),
            order_type=OrderType(row['order_type']),
            status=TradeStatus(row['status']),
            created_at=datetime.fromisoformat(row['created_at']) if isinstance(row['created_at'], str) else row['created_at'],
            executed_at=datetime.fromisoformat(row['executed_at']) if row['executed_at'] and isinstance(row['executed_at'], str) else row['executed_at'],
            executed_price=Price(row['executed_price']) if row['executed_price'] is not None else None,
            stop_loss=Price(row['stop_loss']) if row['stop_loss'] is not None else None,
            take_profit=Price(row['take_profit']) if row['take_profit'] is not None else None,
            cancel_reason=row['cancel_reason'] if row['cancel_reason'] is not None else None,
            fee_cost=Decimal(str(row['fee_cost'])) if row['fee_cost'] is not None else Decimal('0'),
            fee_currency=_optional_str(row, 'fee_currency'),
            venue_trade_id=_optional_str(row, 'venue_trade_id'),
            venue_order_id=_optional_str(row, 'venue_order_id'),
            client_order_id=_optional_str(row, 'client_order_id'),
        )


def _optional_str(row, key: str) -> Optional[str]:
    try:
        val = row[key]
        return str(val) if val is not None else None
    except (IndexError, KeyError, TypeError):
        return None


class PositionRepository:
    """Repository for position persistence."""

    def __init__(self, db: Database):
        self._db = db

    async def save(self, position: Position, *, commit: bool = True) -> None:
        quote_currency = position.quote_currency or 'USD'
        # The UNIQUE constraint on positions.asset only allows a single row
        # per asset. To preserve realized P&L history for previously-closed
        # positions when a new position is opened for the same asset, rename
        # any existing CLOSED row's asset key (archive it) BEFORE inserting
        # the new OPEN row. We suffix with the original closed_at timestamp.
        if not position.is_closed:
            existing_closed = await self._db.fetchone(
                "SELECT asset, closed_at FROM positions "
                "WHERE asset = ? AND is_closed = 1",
                (position.asset,),
            )
            if existing_closed:
                closed_ts = existing_closed.get('closed_at') or datetime.now(
                    timezone.utc
                ).isoformat()
                archive_key = f"{position.asset}#closed@{closed_ts}"
                await self._db.execute(
                    "UPDATE positions SET asset = ? "
                    "WHERE asset = ? AND is_closed = 1",
                    (archive_key, position.asset),
                )

        await self._db.execute("""
            INSERT INTO positions
            (asset, quantity, entry_price, is_closed, exit_price, realized_pnl,
             stop_loss, take_profit, created_at, closed_at, quote_currency)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(asset) DO UPDATE SET
                quantity = excluded.quantity,
                entry_price = excluded.entry_price,
                is_closed = excluded.is_closed,
                exit_price = excluded.exit_price,
                realized_pnl = excluded.realized_pnl,
                stop_loss = excluded.stop_loss,
                take_profit = excluded.take_profit,
                closed_at = excluded.closed_at,
                quote_currency = excluded.quote_currency
        """, (
            position.asset, float(position.quantity.value),
            float(position.entry_price.value), position.is_closed,
            float(position.exit_price.value) if position.exit_price else None,
            float(position.realized_pnl.amount) if position.realized_pnl else None,
            float(position.stop_loss.value) if position.stop_loss else None,
            float(position.take_profit.value) if position.take_profit else None,
            position.created_at.isoformat() if position.created_at else datetime.now(timezone.utc).isoformat(),
            position.closed_at.isoformat() if position.closed_at else None,
            quote_currency,
        ))
        if commit:
            await self._db.commit()

    async def find_by_asset(self, asset: str) -> Optional[Position]:
        row = await self._db.fetchone(
            "SELECT * FROM positions WHERE asset = ? AND is_closed = 0", (asset,))
        return self._row_to_position(row) if row else None

    async def find_open_positions(self) -> List[Position]:
        rows = await self._db.fetchall(
            "SELECT * FROM positions WHERE is_closed = 0 ORDER BY created_at DESC")
        return [self._row_to_position(r) for r in rows]

    async def infer_open_position_quotes_from_trades(self) -> int:
        """Align quote_currency with the latest executed trade per open position.

        Fixes legacy rows that defaulted to USD when the venue pair used another
        quote (e.g. EUR).
        """
        rows = await self._db.fetchall(
            "SELECT asset, quote_currency FROM positions WHERE is_closed = 0",
        )
        pending: List[tuple] = []
        for row in rows:
            asset = row['asset']
            t = await self._db.fetchone(
                """SELECT pair_quote FROM trades
                   WHERE pair_base = ? AND status = 'EXECUTED'
                   ORDER BY created_at DESC LIMIT 1""",
                (asset,),
            )
            if not t or not t.get('pair_quote'):
                continue
            q = t['pair_quote']
            if q == row['quote_currency']:
                continue
            pending.append((q, asset))
        if not pending:
            return 0
        async with self._db.write_transaction():
            for q, asset in pending:
                await self._db.execute(
                    "UPDATE positions SET quote_currency = ? WHERE asset = ? AND is_closed = 0",
                    (q, asset),
                )
        return len(pending)

    async def update(self, position: Position) -> None:
        await self.save(position)

    def _row_to_position(self, row) -> Position:
        created = None
        if row['created_at']:
            try:
                created = datetime.fromisoformat(row['created_at']) if isinstance(row['created_at'], str) else row['created_at']
            except (ValueError, TypeError):
                created = None

        closed = None
        try:
            if row['closed_at']:
                closed = (
                    datetime.fromisoformat(row['closed_at'])
                    if isinstance(row['closed_at'], str) else row['closed_at']
                )
        except (ValueError, TypeError, KeyError):
            closed = None

        # sqlite3.Row doesn't have .get() -- use try/except for optional columns
        stop_loss = None
        take_profit = None
        try:
            if row['stop_loss'] is not None:
                stop_loss = Price(row['stop_loss'])
        except (IndexError, KeyError):
            pass
        try:
            if row['take_profit'] is not None:
                take_profit = Price(row['take_profit'])
        except (IndexError, KeyError):
            pass

        quote_currency = 'USD'
        try:
            if row['quote_currency']:
                quote_currency = row['quote_currency']
        except (IndexError, KeyError):
            pass

        return Position(
            asset=row['asset'],
            quantity=Quantity(row['quantity']),
            entry_price=Price(row['entry_price']),
            is_closed=bool(row['is_closed']),
            exit_price=Price(row['exit_price']) if row['exit_price'] is not None else None,
            realized_pnl=Money(row['realized_pnl'], quote_currency) if row['realized_pnl'] is not None else None,
            stop_loss=stop_loss,
            take_profit=take_profit,
            created_at=created,
            closed_at=closed,
            quote_currency=quote_currency,
        )


class MarketDataRepository:
    """Repository for market data persistence."""

    def __init__(self, db: Database):
        self._db = db

    async def save(self, data: MarketData) -> None:
        await self._db.execute("""
            INSERT INTO market_data
            (pair_base, pair_quote, bid, ask, last, volume, timestamp, high_24h, low_24h, vwap_24h)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data.pair.base, data.pair.quote,
            float(data.bid.value), float(data.ask.value), float(data.last.value),
            float(data.volume.value), data.timestamp.isoformat(),
            float(data.high_24h.value) if data.high_24h else None,
            float(data.low_24h.value) if data.low_24h else None,
            float(data.vwap_24h.value) if data.vwap_24h else None,
        ))
        await self._db.commit()

    async def get_latest(self, base: str, quote: str) -> Optional[MarketData]:
        row = await self._db.fetchone(
            "SELECT * FROM market_data WHERE pair_base = ? AND pair_quote = ? "
            "ORDER BY timestamp DESC LIMIT 1", (base, quote))
        return self._row_to_market_data(row) if row else None

    async def save_ohlcv(self, pair: TradingPair, timeframe: str, candles: List[List]) -> int:
        """Save OHLCV candlestick data. Returns count saved."""
        saved = 0
        for candle in candles:
            try:
                ts, o, h, l, c, v = candle[:6]
                ts_dt = datetime.fromtimestamp(ts / 1000, tz=timezone.utc) if ts > 1e12 else datetime.fromtimestamp(ts, tz=timezone.utc)
                await self._db.execute("""
                    INSERT OR REPLACE INTO ohlcv_data
                    (pair_base, pair_quote, timeframe, timestamp, open, high, low, close, volume)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (pair.base, pair.quote, timeframe, ts_dt.isoformat(), o, h, l, c, v))
                saved += 1
            except Exception as e:
                logger.debug(f"Skip OHLCV candle: {e}")
        if saved:
            await self._db.commit()
        return saved

    async def get_recent_ohlcv(self, base: str, quote: str, timeframe: str, limit: int = 100) -> List[Dict]:
        rows = await self._db.fetchall(
            "SELECT * FROM (SELECT * FROM ohlcv_data WHERE pair_base = ? AND pair_quote = ? AND timeframe = ? "
            "ORDER BY timestamp DESC LIMIT ?) sub ORDER BY timestamp ASC", (base, quote, timeframe, limit))
        return [dict(r) for r in rows]

    def _row_to_market_data(self, row) -> MarketData:
        ts = row['timestamp']
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        return MarketData(
            pair=TradingPair(row['pair_base'], row['pair_quote']),
            bid=Price(row['bid']), ask=Price(row['ask']), last=Price(row['last']),
            volume=Quantity(row['volume']), timestamp=ts,
            high_24h=Price(row['high_24h']) if row['high_24h'] else None,
            low_24h=Price(row['low_24h']) if row['low_24h'] else None,
            vwap_24h=Price(row['vwap_24h']) if row['vwap_24h'] else None,
        )
