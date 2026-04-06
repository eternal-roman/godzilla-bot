"""Active position monitor: SL/TP execution, trailing stops, circuit breaker.

Runs on a fast loop (default 10s when WebSocket is active, 60s on REST)
to protect open positions between the slower trading analysis cycles.
Uses WebSocket real-time prices when available, falling back to REST.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any

from godzillabot.config import RiskConfig, TradingConfig
from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.persistence.repositories import PositionRepository, TradeRepository
from godzillabot.persistence.database import Database
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.entities import Trade, Position
from godzillabot.services.websocket_feed import KrakenWebSocketFeed
from godzillabot.constants import Colors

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

        # Trailing stop tracking: asset -> highest_price_since_entry
        self._high_watermarks: Dict[str, float] = {}

        # Price cache: asset -> latest price (populated by _check_single_position,
        # reused by the circuit breaker calculation to avoid double fetches).
        self._last_prices: Dict[str, float] = {}

        # Circuit breaker state
        self._portfolio_peak: float = 0.0
        self._halted: bool = False

    @property
    def is_halted(self) -> bool:
        """Check if trading is halted by circuit breaker."""
        return self._halted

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
            cash = balances.get('USD', 0.0)

            total_position_value = 0.0

            for pos in positions:
                try:
                    result = await self._check_single_position(pos, balances, dry_run)
                    if result:
                        actions.append(result)

                    # Track position value for circuit breaker.
                    # Reuse the price cached by _check_single_position
                    # to avoid a redundant API call.
                    try:
                        cb_price = self._last_prices.get(pos.asset)
                        if cb_price is not None:
                            qty = float(pos.quantity.value)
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

    # FUTURE_RESEARCH [HIGH — GATE]:
    # All SL/TP enforcement is software-only (poll-based). If the process is down
    # or network-partitioned, open positions are completely unprotected.
    # Concrete implementation sketch: after each buy fills successfully, place
    #   a native stop-loss order on the exchange via KrakenExchangeAdapter
    #   (kraken supports stop-loss-limit orders). Store the exchange order ID
    #   alongside the position. _check_single_position then verifies the native
    #   order is still live; re-places it if cancelled.  ~80 lines.
    # Gate: before first live (non-dry_run) trade — software-only SL/TP with
    #   real money is unacceptable; native exchange orders are required.
    # Do NOT implement until the gate condition is met.

    async def _check_single_position(
        self,
        position: Position,
        balances: Dict[str, float],
        dry_run: bool,
    ) -> Optional[Dict[str, Any]]:
        """Check a single position for SL/TP/trailing stop triggers."""
        asset = position.asset
        symbol = f"{asset}/USD"

        # Get current price -- prefer WebSocket for speed, fall back to REST
        current_price = None
        if self._ws_feed and self._ws_feed.connected:
            tick = await self._ws_feed.get_price(symbol)
            if tick and tick.get("last"):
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

        # Trailing stop logic
        if getattr(self._risk_config, 'trailing_stop_enabled', False):
            trail_mult = getattr(
                self._risk_config, 'trailing_stop_atr_multiplier', 1.5
            )
            trail_base_pct = self._risk_config.trailing_stop_base_pct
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
        symbol = f"{asset}/USD"
        qty = float(position.quantity.value)
        entry = float(position.entry_price.value)
        # FUTURE_RESEARCH [HIGH — GATE]:
        # PnL here is gross (no fee deduction). The journal and AI performance context
        # both consume this number, so every win-rate/expectancy figure is overstated.
        # Concrete implementation sketch: import calculate_fees from fee_calculator,
        #   compute fees on (qty * current_price) and (qty * entry), subtract from pnl_usd.
        #   ~5 lines. Also update pnl_pct to use net figure.
        # Gate: before first live (non-dry_run) trade — fee exclusion corrupts the
        #   learning signal and must be fixed before real capital is at risk.
        # Do NOT implement until the gate condition is met.
        pnl_usd = (current_price - entry) * qty
        pnl_pct = (current_price - entry) / entry * 100 if entry > 0 else 0

        # Compute hold duration from position open time
        hold_hours = 0.0
        if position.created_at:
            hold_hours = self._elapsed_hours(position.created_at)

        result = {
            'asset': asset,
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
                order = await self._exchange.create_order(
                    symbol=symbol, type='market', side='sell', amount=qty,
                )
                exec_price = order.get('average') or order.get('price') or current_price

                # Record the trade
                trade = Trade.create_market_sell(
                    pair=TradingPair.from_symbol(symbol),
                    quantity=Quantity(order.get('filled') or qty),
                    price=Price(exec_price),
                )
                trade.execute(Price(exec_price))
                await self._trade_repo.save(trade)

                # Close the position
                position.close(Price(exec_price))
                await self._position_repo.save(position)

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

        # Clean up watermark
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
                        symbol = f"{pos.asset}/USD"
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
                logger.error(
                    f"{Colors.ERROR}[CIRCUIT BREAKER]{Colors.RESET} "
                    f"Trading HALTED. Manual intervention required."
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
