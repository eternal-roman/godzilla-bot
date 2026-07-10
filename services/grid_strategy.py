"""Adaptive grid trading strategy for ranging/consolidating markets.

Places a grid of limit buy orders below the current price and limit sell
orders above it. When a buy fills, immediately places a sell one level up
(profit capture). When a sell fills, immediately places a buy one level
down (reload). Grid bounds and spacing are derived from Donchian channels
and ATR to adapt to current volatility.

Grid is recalibrated when:
  - Price breaks Donchian bounds
  - ATR changes > 20% from grid creation
  - Market regime shifts from ranging to trending
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from exchange.kraken_adapter import KrakenExchangeAdapter
from persistence.database import Database
from constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class GridLevel:
    """Represents a single grid level with its order.

    ``paired_buy_price`` records the actual buy fill price a counter-sell
    is matched against. It is only populated on counter-sells created from
    a real buy fill, so initial seeded sells (placed above entry with no
    prior buy) correctly report profit_usd == 0 instead of a fabricated
    "one level below" fiction.
    """
    level_index: int
    price: float
    side: str          # 'buy' or 'sell'
    quantity: float
    order_id: Optional[str] = None
    status: str = 'PENDING'  # PENDING, OPEN, FILLED, CANCELLED
    filled_at: Optional[datetime] = None
    profit_usd: float = 0.0
    paired_buy_price: Optional[float] = None
    is_counter: bool = False  # True if spawned by a fill (not initial grid)
    actual_fill_price: Optional[float] = None  # Average execution price when filled


@dataclass
class GridState:
    """Tracks the full state of an active grid."""
    pair: str
    upper_bound: float
    lower_bound: float
    grid_spacing: float
    num_levels: int
    qty_per_level: float
    capital_allocated: float
    creation_atr: float
    levels: List[GridLevel] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    is_active: bool = True
    total_profit_usd: float = 0.0
    fills_count: int = 0


class GridStrategy:
    """Adaptive grid trading strategy using limit orders."""

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        db: Database,
        cash_reserve_pct: float = 0.20,
        min_levels: int = 5,
        max_levels: int = 20,
        spacing_atr_multiplier: float = 0.5,
        param_store=None,
    ):
        self._exchange = exchange
        self._db = db
        self._min_levels = min_levels
        self._max_levels = max_levels
        self._spacing_atr_mult = spacing_atr_multiplier
        self._active_grids: Dict[str, GridState] = {}
        self._param_store = param_store

    @property
    def _eff_min_levels(self) -> int:
        if self._param_store:
            return self._param_store.get_int('strategy.grid.min_levels')
        return self._min_levels

    @property
    def _eff_max_levels(self) -> int:
        if self._param_store:
            return self._param_store.get_int('strategy.grid.max_levels')
        return self._max_levels

    @property
    def _eff_spacing_mult(self) -> float:
        if self._param_store:
            return self._param_store.get_float('strategy.grid.spacing_atr_mult')
        return self._spacing_atr_mult

    @property
    def active_grids(self) -> Dict[str, GridState]:
        """Get all active grid states."""
        return self._active_grids

    def has_active_grid(self, pair: str) -> bool:
        """Check if a grid is currently active for a pair."""
        grid = self._active_grids.get(pair)
        return grid is not None and grid.is_active

    def total_committed_capital_usd(self) -> float:
        """Sum of capital_allocated across active grids (for risk caps)."""
        return sum(
            g.capital_allocated for g in self._active_grids.values() if g.is_active
        )

    def committed_capital_for_pair(self, pair: str) -> float:
        """Capital already allocated to an active grid on this pair."""
        g = self._active_grids.get(pair)
        if g and g.is_active:
            return g.capital_allocated
        return 0.0

    async def initialize_db(self) -> None:
        """Create grid_orders table if it does not exist."""
        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS grid_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pair TEXT NOT NULL,
                grid_level INTEGER NOT NULL,
                side TEXT NOT NULL,
                price REAL NOT NULL,
                quantity REAL NOT NULL,
                exchange_order_id TEXT,
                status TEXT DEFAULT 'PENDING',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                filled_at TIMESTAMP,
                profit_usd REAL,
                paired_buy_price REAL
            )
        """)
        await self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_grid_pair_status "
            "ON grid_orders(pair, status)"
        )
        await self._db.commit()

    async def load_active_grids(self, pair: str) -> Optional[GridState]:
        """Reconstruct an active grid from persisted rows after a restart.

        Reads all OPEN/FILLED rows for the pair, rebuilds GridLevel objects
        (preserving paired_buy_price), restores total_profit_usd from closed
        levels, and stores the reconstructed state in self._active_grids.

        Returns the reconstructed GridState, or None if no rows are found.
        Note: upper_bound, lower_bound, grid_spacing and creation_atr are
        not persisted; callers should recalibrate before further use.
        """
        try:
            rows = await self._db.fetchall(
                """SELECT pair, grid_level, side, price, quantity,
                          exchange_order_id, status, filled_at,
                          profit_usd, paired_buy_price
                     FROM grid_orders
                    WHERE pair = ? AND status IN ('OPEN', 'FILLED')
                 ORDER BY grid_level ASC""",
                (pair,),
            )
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"load_active_grids query failed for {pair}: {e}"
            )
            return None

        if not rows:
            return None

        levels: List[GridLevel] = []
        total_profit = 0.0
        fills = 0
        prices: List[float] = []
        qtys: List[float] = []

        for row in rows:
            paired = row.get('paired_buy_price')
            filled_at_val = row.get('filled_at')
            filled_dt: Optional[datetime] = None
            if filled_at_val:
                try:
                    filled_dt = datetime.fromisoformat(str(filled_at_val))
                except (ValueError, TypeError):
                    filled_dt = None
            profit = float(row.get('profit_usd') or 0.0)
            status = row.get('status') or 'OPEN'
            price = float(row.get('price') or 0.0)
            qty = float(row.get('quantity') or 0.0)

            level = GridLevel(
                level_index=int(row.get('grid_level') or 0),
                price=price,
                side=row.get('side') or 'buy',
                quantity=qty,
                order_id=row.get('exchange_order_id'),
                status=status,
                filled_at=filled_dt,
                profit_usd=profit,
                paired_buy_price=(float(paired) if paired is not None else None),
                is_counter=(paired is not None and (row.get('side') == 'sell')),
            )
            levels.append(level)
            if status == 'FILLED':
                total_profit += profit
                fills += 1
            prices.append(price)
            qtys.append(qty)

        upper_bound = max(prices) if prices else 0.0
        lower_bound = min(prices) if prices else 0.0
        avg_qty = (sum(qtys) / len(qtys)) if qtys else 0.0
        sorted_prices = sorted(set(prices))
        if len(sorted_prices) >= 2:
            gaps = [
                sorted_prices[i + 1] - sorted_prices[i]
                for i in range(len(sorted_prices) - 1)
            ]
            grid_spacing = sum(gaps) / len(gaps) if gaps else 0.0
        else:
            grid_spacing = 0.0

        grid = GridState(
            pair=pair,
            upper_bound=upper_bound,
            lower_bound=lower_bound,
            grid_spacing=grid_spacing,
            num_levels=len(levels),
            qty_per_level=avg_qty,
            capital_allocated=sum(p * q for p, q in zip(prices, qtys)),
            creation_atr=0.0,
            levels=levels,
            total_profit_usd=total_profit,
            fills_count=fills,
        )
        self._active_grids[pair] = grid
        logger.info(
            f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
            f"Restored grid for {pair}: {len(levels)} levels "
            f"({fills} filled), total profit ${total_profit:+,.2f}"
        )
        return grid

    def calculate_grid(
        self,
        pair: str,
        current_price: float,
        donchian_upper: float,
        donchian_lower: float,
        atr: float,
        investable_cash: float,
    ) -> Optional[GridState]:
        """Calculate grid parameters from technical indicators.

        Args:
            pair: Trading pair symbol.
            current_price: Current market price.
            donchian_upper: Donchian channel upper (20-period high).
            donchian_lower: Donchian channel lower (20-period low).
            atr: Average True Range.
            investable_cash: Cash available for grid (after reserve).

        Returns:
            GridState with calculated levels, or None if grid is not viable.
        """
        if donchian_upper <= donchian_lower or atr <= 0 or current_price <= 0:
            logger.warning(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Invalid grid params: upper={donchian_upper}, "
                f"lower={donchian_lower}, atr={atr}"
            )
            return None

        # Grid spacing from ATR
        grid_spacing = atr * self._eff_spacing_mult
        if grid_spacing <= 0:
            return None

        # Number of grid levels from range (clamped to safe bounds)
        grid_range = donchian_upper - donchian_lower
        if grid_range <= 0:
            return None
        num_levels = int(grid_range / grid_spacing)
        num_levels = max(self._eff_min_levels, min(self._eff_max_levels, num_levels))
        if num_levels <= 0:
            return None

        # Recalculate spacing to fit exactly within bounds
        grid_spacing = grid_range / num_levels

        # Capital allocation per level
        capital_per_level = investable_cash / num_levels
        qty_per_level = capital_per_level / current_price

        # Minimum order size checks per asset (Kraken minimums)
        # Configurable via a lookup; defaults cover common pairs.
        MIN_ORDER_SIZES = {
            'BTC': 0.00005,
            'ETH': 0.001,
            'ADA': 1.0,
            'SOL': 0.01,
            'DOT': 0.1,
            'DOGE': 10.0,
            'XRP': 1.0,
            'LINK': 0.1,
        }
        base_asset = pair.split('/')[0] if '/' in pair else pair
        min_qty = MIN_ORDER_SIZES.get(base_asset)
        if min_qty is not None and qty_per_level < min_qty:
            logger.warning(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Qty per level too small: {qty_per_level:.8f} {base_asset} "
                f"(min: {min_qty})"
            )
            return None

        # Build grid levels
        levels = []
        for i in range(num_levels):
            level_price = donchian_lower + (i * grid_spacing)
            # Skip levels at exact current price to avoid immediate fills
            if abs(level_price - current_price) < grid_spacing * 0.01:
                continue
            side = 'buy' if level_price < current_price else 'sell'
            levels.append(GridLevel(
                level_index=i,
                price=round(level_price, 8),
                side=side,
                quantity=round(qty_per_level, 8),
            ))

        grid = GridState(
            pair=pair,
            upper_bound=donchian_upper,
            lower_bound=donchian_lower,
            grid_spacing=grid_spacing,
            num_levels=num_levels,
            qty_per_level=qty_per_level,
            capital_allocated=investable_cash,
            creation_atr=atr,
            levels=levels,
        )

        logger.info(
            f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
            f"Calculated grid for {pair}: {num_levels} levels, "
            f"spacing ${grid_spacing:,.2f}, qty {qty_per_level:.6f}/level, "
            f"range ${donchian_lower:,.2f}-${donchian_upper:,.2f}"
        )

        return grid

    async def deploy_grid(self, grid: GridState) -> bool:
        """Place all grid orders on the exchange.

        Attempts batch placement (single API call) first. If the exchange
        does not support batch orders or the batch call fails, falls back
        to sequential per-level placement automatically.

        Args:
            grid: Calculated grid state to deploy.

        Returns:
            True if grid was successfully deployed.
        """
        pair = grid.pair
        placed_count = 0

        # -- Attempt batch placement first (1 API call vs N) ---------------
        batch_success = False
        if hasattr(self._exchange, 'create_orders_batch'):
            try:
                order_requests = [
                    {
                        'symbol': pair,
                        'type': 'limit',
                        'side': level.side,
                        'amount': level.quantity,
                        'price': level.price,
                        'params': {'postOnly': True},
                    }
                    for level in grid.levels
                ]

                results = await self._exchange.create_orders_batch(order_requests)

                if len(results) < len(grid.levels):
                    logger.warning(
                        f"[Grid] Batch returned {len(results)} results for "
                        f"{len(grid.levels)} levels — falling back to sequential"
                    )
                    raise RuntimeError("Incomplete batch response")

                # Map returned order IDs back to grid levels
                for level, result in zip(grid.levels, results):
                    order_id = result.get('id') if isinstance(result, dict) else None
                    if order_id:
                        level.order_id = order_id
                        level.status = 'OPEN'
                        placed_count += 1

                        await self._db.execute(
                            """INSERT INTO grid_orders
                               (pair, grid_level, side, price, quantity,
                                exchange_order_id, status)
                               VALUES (?, ?, ?, ?, ?, ?, 'OPEN')""",
                            (pair, level.level_index, level.side,
                             level.price, level.quantity, order_id),
                        )
                    else:
                        level.status = 'CANCELLED'

                batch_success = True
                logger.info(
                    f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
                    f"Batch deployed {placed_count}/{grid.num_levels} orders for {pair}"
                )

            except Exception as e:
                logger.warning(
                    f"{Colors.WARNING}[Grid]{Colors.RESET} "
                    f"Batch placement failed ({e}), falling back to sequential"
                )

        # -- Sequential fallback (original per-level logic) ----------------
        if not batch_success:
            placed_count = 0
            for level in grid.levels:
                # Skip levels already placed by a partial batch attempt
                if level.status == 'OPEN':
                    placed_count += 1
                    continue
                try:
                    order = await self._exchange.create_limit_order(
                        symbol=pair,
                        side=level.side,
                        amount=level.quantity,
                        price=level.price,
                        post_only=True,
                    )

                    order_id = order.get('id')
                    if order_id:
                        level.order_id = order_id
                        level.status = 'OPEN'
                        placed_count += 1

                        await self._db.execute(
                            """INSERT INTO grid_orders
                               (pair, grid_level, side, price, quantity,
                                exchange_order_id, status)
                               VALUES (?, ?, ?, ?, ?, ?, 'OPEN')""",
                            (pair, level.level_index, level.side,
                             level.price, level.quantity, order_id),
                        )
                    else:
                        level.status = 'CANCELLED'

                except Exception as e:
                    logger.warning(
                        f"{Colors.WARNING}[Grid]{Colors.RESET} "
                        f"Failed to place level {level.level_index} "
                        f"({level.side} @ ${level.price:,.2f}): {e}"
                    )
                    level.status = 'CANCELLED'

        await self._db.commit()

        if placed_count > 0:
            self._active_grids[pair] = grid

        logger.info(
            f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
            f"Deployed {placed_count}/{grid.num_levels} orders for {pair}"
        )

        return placed_count > 0

    async def check_fills(self, pair: str) -> List[Dict[str, Any]]:
        """Check for filled grid orders and place counter-orders.

        When a buy fills, place a sell one level up.
        When a sell fills, place a buy one level down.

        Args:
            pair: Trading pair to check.

        Returns:
            List of fill events for journal recording.
        """
        grid = self._active_grids.get(pair)
        if not grid or not grid.is_active:
            return []

        fill_events = []

        for level in grid.levels:
            if level.status != 'OPEN' or not level.order_id:
                continue

            try:
                order_status = await self._exchange.fetch_order(
                    level.order_id, pair,
                )
                status = order_status.get('status', 'open')

                if status == 'closed':
                    # Order filled
                    level.status = 'FILLED'
                    level.filled_at = datetime.now(timezone.utc)
                    grid.fills_count += 1

                    fill_price = order_status.get('average') or level.price
                    fill_qty = order_status.get('filled') or level.quantity
                    level.actual_fill_price = float(fill_price)

                    # Calculate profit for sell fills only when this sell
                    # was actually paired with a real prior buy fill.
                    # Initial seeded sells (placed above entry on grid
                    # deployment) have no matching buy and must not report
                    # fabricated profit.
                    if level.side == 'sell' and level.paired_buy_price is not None:
                        profit = (fill_price - level.paired_buy_price) * fill_qty
                        level.profit_usd = profit
                        grid.total_profit_usd += profit

                    # Update DB
                    await self._db.execute(
                        """UPDATE grid_orders
                           SET status = 'FILLED', filled_at = ?, profit_usd = ?
                           WHERE exchange_order_id = ?""",
                        (datetime.now(timezone.utc).isoformat(), level.profit_usd,
                         level.order_id),
                    )

                    fee_info = order_status.get('fee') or {}
                    fee_cost = 0.0
                    fee_currency = None
                    if isinstance(fee_info, dict):
                        fee_cost = float(fee_info.get('cost', 0) or 0)
                        fee_currency = fee_info.get('currency')
                    fill_events.append({
                        'pair': pair,
                        'level': level.level_index,
                        'side': level.side,
                        'price': float(fill_price),
                        'quantity': float(fill_qty),
                        'profit_usd': level.profit_usd,
                        'order_id': level.order_id,
                        'fee_cost': fee_cost,
                        'fee_currency': fee_currency,
                        'source': 'grid',
                    })

                    logger.info(
                        f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
                        f"FILL: {level.side.upper()} {pair} "
                        f"level {level.level_index} @ ${fill_price:,.4f} "
                        f"| Profit: ${level.profit_usd:+,.2f}"
                    )

                    # Place counter-order
                    await self._place_counter_order(grid, level)

                elif status == 'canceled':
                    level.status = 'CANCELLED'

            except Exception as e:
                logger.debug(f"Grid fill check error for {level.order_id}: {e}")

        if fill_events:
            await self._db.commit()

        return fill_events

    async def _place_counter_order(
        self, grid: GridState, filled_level: GridLevel,
    ) -> None:
        """Place the opposite order after a grid fill.

        Buy fill -> sell one level up (paired_buy_price recorded for profit).
        Sell fill -> buy one level down.

        The filled level is left intact (status='FILLED') and the counter
        order is appended as a *new* GridLevel so the original fill record
        remains auditable.
        """
        # Use the actual average execution price recorded in check_fills
        # so paired_buy_price reflects reality, not the limit level price.
        fill_price = filled_level.actual_fill_price or filled_level.price
        if filled_level.side == 'buy':
            counter_price = fill_price + grid.grid_spacing
            counter_side = 'sell'
            paired_buy = fill_price
        else:
            counter_price = fill_price - grid.grid_spacing
            counter_side = 'buy'
            paired_buy = None

        # Ensure counter price is within grid bounds
        if counter_price > grid.upper_bound or counter_price < grid.lower_bound:
            logger.info(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Counter order at ${counter_price:,.2f} outside grid bounds, skipping"
            )
            return

        try:
            order = await self._exchange.create_limit_order(
                symbol=grid.pair,
                side=counter_side,
                amount=filled_level.quantity,
                price=counter_price,
                post_only=True,
            )

            order_id = order.get('id')
            if order_id:
                # Append a new GridLevel so the original filled level is
                # preserved (audit trail, F-05).
                new_level = GridLevel(
                    level_index=len(grid.levels),
                    price=round(counter_price, 8),
                    side=counter_side,
                    quantity=filled_level.quantity,
                    order_id=order_id,
                    status='OPEN',
                    paired_buy_price=paired_buy,
                    is_counter=True,
                )
                grid.levels.append(new_level)

                await self._db.execute(
                    """INSERT INTO grid_orders
                       (pair, grid_level, side, price, quantity,
                        exchange_order_id, status, paired_buy_price)
                       VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)""",
                    (grid.pair, new_level.level_index, counter_side,
                     counter_price, filled_level.quantity, order_id,
                     paired_buy),
                )

                logger.info(
                    f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
                    f"Counter: {counter_side.upper()} {grid.pair} "
                    f"@ ${counter_price:,.4f}"
                    + (f" (paired buy @ ${paired_buy:,.4f})" if paired_buy else "")
                )

        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Counter order failed: {e}"
            )

    def needs_recalibration(
        self,
        pair: str,
        current_price: float,
        current_atr: float,
        new_regime: str,
    ) -> bool:
        """Check if the grid needs recalibration.

        Returns True if:
          - Price broke above upper or below lower Donchian bound
          - ATR changed > 20% from grid creation
          - Regime shifted from ranging to trending

        Args:
            pair: Trading pair.
            current_price: Current market price.
            current_atr: Current ATR value.
            new_regime: Current market regime.

        Returns:
            True if grid should be recalibrated.
        """
        grid = self._active_grids.get(pair)
        if not grid or not grid.is_active:
            return False

        # Price outside grid bounds
        if current_price > grid.upper_bound or current_price < grid.lower_bound:
            logger.info(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Price ${current_price:,.2f} outside grid bounds "
                f"[${grid.lower_bound:,.2f}-${grid.upper_bound:,.2f}]"
            )
            return True

        # ATR changed significantly
        if grid.creation_atr > 0:
            atr_change = abs(current_atr - grid.creation_atr) / grid.creation_atr
            if atr_change > 0.20:
                logger.info(
                    f"{Colors.WARNING}[Grid]{Colors.RESET} "
                    f"ATR changed {atr_change:.0%} since grid creation"
                )
                return True

        # Regime shift to trending
        if new_regime in ('strong_uptrend', 'strong_downtrend', 'uptrend', 'downtrend'):
            logger.info(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"Regime shifted to {new_regime} -- grid no longer optimal"
            )
            return True

        return False

    async def cancel_grid(self, pair: str) -> None:
        """Cancel all open grid orders for a pair.

        Args:
            pair: Trading pair to cancel grid for.
        """
        grid = self._active_grids.get(pair)
        if not grid:
            return

        cancelled = 0
        for level in grid.levels:
            if level.status == 'OPEN' and level.order_id:
                try:
                    await self._exchange.cancel_order(level.order_id, pair)
                    level.status = 'CANCELLED'
                    cancelled += 1
                except Exception as e:
                    logger.debug(f"Cancel grid order failed: {e}")

        # Update DB
        await self._db.execute(
            "UPDATE grid_orders SET status = 'CANCELLED' "
            "WHERE pair = ? AND status = 'OPEN'",
            (pair,),
        )
        await self._db.commit()

        grid.is_active = False
        logger.info(
            f"{Colors.WARNING}[Grid]{Colors.RESET} "
            f"Cancelled grid for {pair}: {cancelled} orders, "
            f"total profit: ${grid.total_profit_usd:+,.2f} "
            f"from {grid.fills_count} fills"
        )

    async def cancel_all_grids(self) -> None:
        """Cancel all active grids."""
        pairs = list(self._active_grids.keys())
        for pair in pairs:
            await self.cancel_grid(pair)

    def get_grid_summary(self, pair: str) -> Optional[Dict[str, Any]]:
        """Get a summary of the active grid for a pair.

        Returns:
            Summary dict or None if no active grid.
        """
        grid = self._active_grids.get(pair)
        if not grid or not grid.is_active:
            return None

        open_orders = sum(1 for l in grid.levels if l.status == 'OPEN')
        filled_orders = sum(1 for l in grid.levels if l.status == 'FILLED')

        return {
            'pair': pair,
            'upper_bound': grid.upper_bound,
            'lower_bound': grid.lower_bound,
            'grid_spacing': grid.grid_spacing,
            'num_levels': grid.num_levels,
            'open_orders': open_orders,
            'filled_orders': filled_orders,
            'total_profit_usd': grid.total_profit_usd,
            'fills_count': grid.fills_count,
            'capital_allocated': grid.capital_allocated,
            'created_at': grid.created_at.isoformat(),
        }
