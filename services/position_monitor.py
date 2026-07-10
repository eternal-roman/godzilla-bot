"""Active position monitor: SL/TP execution, trailing stops, circuit breaker.

Runs on a fast loop (default 10s when WebSocket is active, 60s on REST)
to protect open positions between the slower trading analysis cycles.
Uses WebSocket real-time prices when available, falling back to REST.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from decimal import Decimal

from config import RiskConfig, TradingConfig
from exchange.kraken_adapter import KrakenExchangeAdapter
from persistence.repositories import PositionRepository, TradeRepository
from persistence.database import Database
from core.value_objects import TradingPair, Price, Quantity
from core.entities import Trade, Position
from services.fee_calculator import calculate_fees
from services.websocket_feed import KrakenWebSocketFeed
from constants import Colors, get_cash_balance

logger = logging.getLogger(__name__)


class PositionMonitor:
    """Monitors open positions and enforces SL/TP/trailing stops."""

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        position_repo: PositionRepository,
        trade_repo: TradeRepository,
        db: Database,
        risk_config: RiskConfig,
        trading_config: TradingConfig,
        ws_feed: Optional[KrakenWebSocketFeed] = None,
    ):
        self._exchange = exchange
        self._position_repo = position_repo
        self._trade_repo = trade_repo
        self._db = db
        self._risk_config = risk_config
        self._trading_config = trading_config
        self._ws_feed = ws_feed
        self._param_store = None
        self._portfolio_tracker = None
        self._shadow = None  # optional ShadowLedger

        # Trailing stop tracking: asset -> highest_price_since_entry
        self._high_watermarks: Dict[str, float] = {}

        # Price cache: asset -> latest price (populated by _check_single_position,
        # reused by the circuit breaker calculation to avoid double fetches).
        self._last_prices: Dict[str, float] = {}

        # Circuit breaker state
        self._portfolio_peak: float = 0.0
        self._halted: bool = False
        self._halt_peak: float = 0.0  # peak at time of halt

    def set_param_store(self, store) -> None:
        """Inject ParameterStore for live parameter lookups."""
        self._param_store = store

    def set_portfolio_tracker(self, tracker) -> None:
        """Inject PortfolioTracker for FIFO cost basis lookups."""
        self._portfolio_tracker = tracker

    def set_shadow_ledger(self, shadow) -> None:
        """Inject Phase-2 shadow ledger for fill postings."""
        self._shadow = shadow

    def _post_shadow(self, trade: Trade) -> None:
        if self._shadow is None:
            return
        try:
            from services.accounting.events import FillEvent
            ev = FillEvent.from_trade_entity(trade, venue='KRAKEN')
            res = self._shadow.post_fill(ev)
            if not res.ok:
                logger.warning(f"[Shadow] monitor post failed: {res.error}")
        except Exception as e:
            logger.debug(f"[Shadow] monitor skip: {e}")

    @property
    def is_halted(self) -> bool:
        """Check if trading is halted by circuit breaker."""
        return self._halted

    def halt(self, portfolio_value: float = 0.0) -> None:
        """Halt trading via circuit breaker.

        Permanent by design -- requires bot restart.
        """
        self._halted = True
        self._halt_peak = portfolio_value or self._portfolio_peak

    async def check_positions(self, dry_run: bool = True) -> List[Dict[str, Any]]:
        """Check all open positions against current prices.

        Args:
            dry_run: If True, log actions but do not execute.

        Returns:
            List of actions taken (for journal recording).
        """
        if self._halted:
            return []

        actions = []

        try:
            positions = await self._position_repo.find_open_positions()
            if not positions:
                return actions

            # Fetch current balances for portfolio value
            balances = await self._exchange.get_balance()
            cash = get_cash_balance(balances)

            total_position_value = 0.0

            for pos in positions:
                try:
                    result = await self._check_single_position(pos, balances, dry_run)
                    if result:
                        actions.append(result)

                    # Track position value for circuit breaker.
                    # Reuse the price cached by _check_single_position
                    # to avoid a redundant API call. Prefer the actual
                    # exchange balance (more accurate than DB quantity,
                    # and consistent with portfolio_tracker).
                    try:
                        cb_price = self._last_prices.get(pos.asset)
                        if cb_price is not None:
                            qty_exchange = balances.get(pos.asset)
                            qty = (
                                float(qty_exchange)
                                if qty_exchange is not None
                                else float(pos.quantity.value)
                            )
                            if qty > 0:
                                total_position_value += cb_price * qty
                    except Exception:
                        pass

                except Exception as e:
                    logger.error(
                        f"{Colors.ERROR}[Monitor]{Colors.RESET} "
                        f"Error checking {pos.asset}: {e}"
                    )

            # Circuit breaker check
            portfolio_value = cash + total_position_value
            await self._check_circuit_breaker(portfolio_value, positions, dry_run)

        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[Monitor]{Colors.RESET} "
                f"Position check error: {e}"
            )

        return actions

    async def _check_single_position(
        self,
        position: Position,
        balances: Dict[str, float],
        dry_run: bool,
    ) -> Optional[Dict[str, Any]]:
        """Check a single position for SL/TP/trailing stop triggers."""
        asset = position.asset
        symbol = position.trading_pair_symbol

        # Get current price -- prefer WebSocket for speed, fall back to REST
        # Reject WS prices older than MAX_PRICE_AGE_SEC to avoid stale data.
        MAX_PRICE_AGE_SEC = 30
        current_price = None
        if self._ws_feed and self._ws_feed.connected:
            tick = await self._ws_feed.get_price(symbol)
            if tick and tick.get("last"):
                ts = tick.get("timestamp") or tick.get("ts")
                stale = False
                if ts:
                    try:
                        tick_dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                        age = (datetime.now(timezone.utc) - tick_dt).total_seconds()
                        if age > MAX_PRICE_AGE_SEC:
                            stale = True
                            logger.debug(
                                f"WS price for {symbol} is {age:.0f}s old, "
                                f"falling back to REST"
                            )
                    except (ValueError, TypeError):
                        pass  # can't parse timestamp; use the price anyway
                if not stale:
                    current_price = float(tick["last"])

        if current_price is None:
            try:
                pair = TradingPair.from_symbol(symbol)
                market_data = await self._exchange.get_market_data(pair)
                current_price = float(market_data.last.value)
            except Exception as e:
                logger.debug(f"Cannot fetch price for {symbol}: {e}")
                return None

        # Cache the fetched price so the circuit breaker loop can reuse it
        # instead of making a redundant second API call.
        self._last_prices[asset] = current_price

        entry_price = float(position.entry_price.value)
        qty = float(position.quantity.value)

        if qty <= 0 or entry_price <= 0:
            return None

        # Update high watermark for trailing stop
        prev_high = self._high_watermarks.get(asset, entry_price)
        self._high_watermarks[asset] = max(prev_high, current_price)
        high_watermark = self._high_watermarks[asset]

        # Check stop loss
        if position.stop_loss:
            sl_price = float(position.stop_loss.value)
            if current_price <= sl_price:
                logger.warning(
                    f"{Colors.WARNING}[Monitor]{Colors.RESET} "
                    f"STOP LOSS triggered for {asset}: "
                    f"price ${current_price:,.4f} <= SL ${sl_price:,.4f}"
                )
                return await self._execute_exit(
                    position, current_price, 'STOP_LOSS', dry_run
                )

        # Check take profit
        if position.take_profit:
            tp_price = float(position.take_profit.value)
            if current_price >= tp_price:
                logger.info(
                    f"{Colors.SUCCESS}[Monitor]{Colors.RESET} "
                    f"TAKE PROFIT triggered for {asset}: "
                    f"price ${current_price:,.4f} >= TP ${tp_price:,.4f}"
                )
                return await self._execute_exit(
                    position, current_price, 'TAKE_PROFIT', dry_run
                )

        # Trailing stop logic.
        #
        # Historical note: ``trailing_stop_atr_multiplier`` is misnamed --
        # this scope doesn't have live ATR so the value is applied as a
        # scaling factor on ``trailing_stop_base_pct`` (fraction of price).
        # Effective trail distance = high * base_pct * mult.
        # Name retained for config back-compat; treat ``trail_mult`` as a
        # dimensionless multiplier on the base percentage distance.
        if getattr(self._risk_config, 'trailing_stop_enabled', False):
            default_mult = getattr(
                self._risk_config, 'trailing_stop_atr_multiplier', 1.5
            )
            default_base_pct = getattr(
                self._risk_config, 'trailing_stop_base_pct', 0.02
            )
            trail_mult = default_mult
            trail_base_pct = default_base_pct
            if self._param_store is not None:
                try:
                    trail_mult = self._param_store.get_float(
                        'risk.trailing_stop_atr_multiplier'
                    )
                except (KeyError, TypeError, ValueError):
                    trail_mult = default_mult
                try:
                    trail_base_pct = self._param_store.get_float(
                        'risk.trailing_stop_base_pct'
                    )
                except (KeyError, TypeError, ValueError):
                    trail_base_pct = default_base_pct
            trail_distance = high_watermark * trail_base_pct * trail_mult
            trailing_sl = high_watermark - trail_distance

            # Only use trailing stop if it's higher than the original stop loss
            original_sl = float(position.stop_loss.value) if position.stop_loss else 0
            if trailing_sl > original_sl and trailing_sl > entry_price:
                if current_price <= trailing_sl:
                    logger.info(
                        f"{Colors.SUCCESS}[Monitor]{Colors.RESET} "
                        f"TRAILING STOP triggered for {asset}: "
                        f"price ${current_price:,.4f} <= trail ${trailing_sl:,.4f} "
                        f"(high: ${high_watermark:,.4f})"
                    )
                    return await self._execute_exit(
                        position, current_price, 'TRAILING_STOP', dry_run
                    )

                # Update the stored stop loss to the trailing value
                if trailing_sl > original_sl:
                    position.stop_loss = Price(trailing_sl)
                    await self._position_repo.save(position)

        # Time-based exit: warn if position stale (>48h with < 1% gain)
        if position.created_at:
            age_hours = self._elapsed_hours(position.created_at)
            pnl_pct = (current_price - entry_price) / entry_price * 100
            if age_hours > 48 and abs(pnl_pct) < 1.0:
                logger.info(
                    f"{Colors.WARNING}[Monitor]{Colors.RESET} "
                    f"STALE position {asset}: {age_hours:.0f}h old, "
                    f"P&L: {pnl_pct:+.2f}% -- consider closing"
                )

        return None

    async def _execute_exit(
        self,
        position: Position,
        current_price: float,
        reason: str,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Execute a position exit (sell)."""
        asset = position.asset
        symbol = position.trading_pair_symbol
        qty = float(position.quantity.value)
        entry = float(position.entry_price.value)
        # Deduct exit fee from P&L (maker entry fee already embedded in cost basis)
        trade_value = Decimal(str(current_price)) * Decimal(str(qty))
        exit_fee = float(calculate_fees(trade_value, exit_type='taker').exit_fee_usd)
        pnl_usd = None
        pnl_pct = None
        if self._portfolio_tracker is not None:
            try:
                fifo = await self._portfolio_tracker.calculate_fifo_realized_pnl(
                    asset, qty, current_price, exit_fee,
                )
                if fifo and fifo.get('pnl_usd') is not None:
                    pnl_usd = float(fifo.get('pnl_usd') or 0.0)
                    pnl_pct = float(fifo.get('pnl_pct') or 0.0)
            except Exception as e:
                logger.debug(f"FIFO cost basis unavailable for {asset}: {e}")
        if pnl_usd is None:
            pnl_usd = (current_price - entry) * qty - exit_fee
            pnl_pct = pnl_usd / (entry * qty) * 100 if entry > 0 else 0

        # Compute hold duration from position open time
        hold_hours = 0.0
        if position.created_at:
            hold_hours = self._elapsed_hours(position.created_at)

        result = {
            'asset': asset,
            'pair_symbol': symbol,
            'action': 'SELL',
            'reason': reason,
            'price': current_price,
            'quantity': qty,
            'pnl_usd': pnl_usd,
            'pnl_pct': pnl_pct,
            'entry_price': entry,
            'hold_duration_hours': hold_hours,
        }

        if dry_run:
            logger.info(
                f"{Colors.WARNING}[DRY RUN]{Colors.RESET} "
                f"Would SELL {qty:.6f} {asset} @ ${current_price:,.4f} "
                f"| Reason: {reason} | P&L: {pnl_pct:+.2f}% (${pnl_usd:+,.2f})"
            )
        else:
            try:
                slip = getattr(
                    self._trading_config, 'max_market_slippage_pct', 0.0,
                )
                order = await self._exchange.execute_slippage_capped_remainder(
                    symbol, 'sell', qty, slip,
                )
                exec_price = order.get('average') or order.get('price') or current_price

                # Record the trade
                filled_qty = order.get('filled') or qty
                trade = Trade.create_market_sell(
                    pair=TradingPair.from_symbol(symbol),
                    quantity=Quantity(filled_qty),
                    price=Price(exec_price),
                )
                trade.execute(Price(exec_price))
                # Prefer actual Kraken fee from order response; fall back to estimate
                actual_fee = 0.0
                fee_currency = None
                fee_info = order.get('fee', {})
                if isinstance(fee_info, dict):
                    actual_fee = float(fee_info.get('cost', 0) or 0)
                    fee_currency = fee_info.get('currency')
                if actual_fee > 0:
                    trade.fee_cost = actual_fee
                else:
                    exec_value = Decimal(str(exec_price)) * Decimal(str(filled_qty))
                    trade.fee_cost = float(
                        calculate_fees(exec_value, exit_type='taker').exit_fee_usd
                    )
                if fee_currency:
                    trade.fee_currency = str(fee_currency).upper()
                # Prefer exchange order id as stable venue key when present
                oid = order.get('id')
                if oid:
                    trade.venue_order_id = str(oid)
                    trade.venue_trade_id = str(oid)

                # A-02: compute FIFO *before* persisting the sell so this fill
                # is not counted as a prior disposal (which zeroed basis).
                actual_fee = float(trade.fee_cost)
                exec_pnl_usd = None
                exec_pnl_pct = None
                if self._portfolio_tracker is not None:
                    try:
                        fifo = await self._portfolio_tracker.calculate_fifo_realized_pnl(
                            asset, filled_qty, exec_price, actual_fee,
                            exclude_trade_ids={str(trade.id)},
                        )
                        if fifo and fifo.get('under_relieved'):
                            logger.error(
                                f"[Monitor] FIFO under-relieved for {asset}; "
                                f"flagging P&L as unreliable"
                            )
                        if fifo and fifo.get('pnl_usd') is not None:
                            exec_pnl_usd = float(fifo.get('pnl_usd') or 0.0)
                            exec_pnl_pct = float(fifo.get('pnl_pct') or 0.0)
                    except Exception as e:
                        logger.debug(
                            f"FIFO cost basis unavailable for {asset}: {e}"
                        )
                if exec_pnl_usd is None:
                    exec_pnl_usd = (exec_price - entry) * filled_qty - actual_fee
                    exec_pnl_pct = (
                        exec_pnl_usd / (entry * filled_qty) * 100 if entry > 0 else 0
                    )

                # Close the position after PnL is fixed
                position.close(Price(exec_price))

                # Atomic write: trade + position in one transaction
                async with self._db.write_transaction():
                    await self._trade_repo.save(trade, commit=False)
                    await self._position_repo.save(position, commit=False)

                self._post_shadow(trade)

                pnl_usd = exec_pnl_usd
                pnl_pct = exec_pnl_pct
                result['pnl_usd'] = pnl_usd
                result['pnl_pct'] = pnl_pct

                logger.info(
                    f"{Colors.SUCCESS}[Monitor]{Colors.RESET} "
                    f"EXIT {asset}: {reason} @ ${exec_price:,.4f} "
                    f"| P&L: {pnl_pct:+.2f}% (${pnl_usd:+,.2f}) "
                    f"| Order: {order.get('id', 'N/A')}"
                )

                result['executed'] = True
                result['order_id'] = order.get('id')

            except Exception as e:
                logger.error(
                    f"{Colors.ERROR}[Monitor]{Colors.RESET} "
                    f"Exit execution failed for {asset}: {e}"
                )
                result['executed'] = False
                result['error'] = str(e)

        # Clean up watermark ONLY on successful execution (or dry run).
        # Transient exit failures must not reset the trailing-stop high or
        # the next cycle would re-baseline to the current (lower) price.
        if dry_run or result.get('executed'):
            self._high_watermarks.pop(asset, None)

        return result

    async def _check_circuit_breaker(
        self,
        portfolio_value: float,
        positions: List[Position],
        dry_run: bool,
    ) -> None:
        """Check if emergency circuit breaker should activate.

        Triggers if portfolio drops more than emergency_drawdown_pct from peak.
        """
        if portfolio_value <= 0:
            return

        # Circuit breaker halt is permanent by design -- requires bot restart.
        # No auto-reset on recovery.

        # Track portfolio peak
        if portfolio_value > self._portfolio_peak:
            self._portfolio_peak = portfolio_value

        if self._portfolio_peak <= 0:
            return

        drawdown_pct = (self._portfolio_peak - portfolio_value) / self._portfolio_peak
        emergency_threshold = getattr(
            self._risk_config, 'emergency_drawdown_pct', 0.10
        )

        if drawdown_pct >= emergency_threshold:
            logger.error(
                f"{Colors.ERROR}[CIRCUIT BREAKER]{Colors.RESET} "
                f"Portfolio drawdown {drawdown_pct:.1%} exceeds "
                f"emergency threshold {emergency_threshold:.0%}! "
                f"Peak: ${self._portfolio_peak:,.2f} -> "
                f"Current: ${portfolio_value:,.2f}"
            )

            if not dry_run:
                # Close all positions
                for pos in positions:
                    try:
                        symbol = pos.trading_pair_symbol
                        pair = TradingPair.from_symbol(symbol)
                        market_data = await self._exchange.get_market_data(pair)
                        current = float(market_data.last.value)
                        await self._execute_exit(pos, current, 'CIRCUIT_BREAKER', False)
                    except Exception as e:
                        logger.error(
                            f"{Colors.ERROR}[Monitor]{Colors.RESET} "
                            f"Circuit breaker exit failed for {pos.asset}: {e}"
                        )

            if not dry_run:
                self._halted = True
                self._halt_peak = self._portfolio_peak
                logger.error(
                    f"{Colors.ERROR}[CIRCUIT BREAKER]{Colors.RESET} "
                    f"Trading HALTED permanently. Bot restart required."
                )
            else:
                logger.error(
                    f"{Colors.ERROR}[CIRCUIT BREAKER][DRY RUN]{Colors.RESET} "
                    f"Would HALT trading. Manual review recommended."
                )
        elif drawdown_pct >= emergency_threshold * 0.7:
            logger.warning(
                f"{Colors.WARNING}[Monitor]{Colors.RESET} "
                f"Drawdown warning: {drawdown_pct:.1%} approaching "
                f"circuit breaker at {emergency_threshold:.0%}"
            )

    def set_portfolio_peak(self, value: float) -> None:
        """Ratchet the portfolio peak upward (never decreases).

        Called each cycle and on startup to track the all-time high
        for circuit-breaker drawdown detection.
        """
        if value > self._portfolio_peak:
            self._portfolio_peak = value

    @staticmethod
    def _elapsed_hours(dt: datetime) -> float:
        """Compute hours elapsed since *dt*, handling tz-aware and naive datetimes.

        Both operands are normalised to UTC before subtraction so that a
        timezone-aware ``created_at`` (common when read back from SQLite via
        ``datetime.fromisoformat``) never raises ``TypeError`` when compared
        against the current wall-clock time.
        """
        now = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            # Treat naive datetimes as UTC (matches SQLite CURRENT_TIMESTAMP)
            dt = dt.replace(tzinfo=timezone.utc)
        return (now - dt).total_seconds() / 3600
