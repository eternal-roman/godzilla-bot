"""Portfolio tracking with single-source P&L calculation.

Consolidates: portfolio value, cost basis (FIFO), unrealized P&L.
All P&L flows through this one module to avoid the old inconsistency bugs.
"""

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Collection

from constants import get_cash_balance, is_cash_asset, USD_STABLECOINS
from persistence.repositories import TradeRepository, PositionRepository
logger = logging.getLogger(__name__)


@dataclass
class PositionDetail:
    """Detailed position info for display."""
    asset: str
    quantity: float
    current_price: float
    current_value_usd: float
    cost_basis_per_unit: float
    total_invested_usd: float
    pnl_usd: float
    pnl_pct: float
    is_profitable: bool


@dataclass
class PortfolioSummary:
    """Complete portfolio summary."""
    total_value_usd: float
    cash_usd: float
    invested_usd: float
    unrealized_pnl_usd: float
    unrealized_pnl_pct: float
    positions: List[PositionDetail]
    is_profitable: bool


class PortfolioTracker:
    """Single source of truth for portfolio value and P&L."""

    def __init__(
        self,
        trade_repo: TradeRepository,
        position_repo: PositionRepository,
    ):
        self._trade_repo = trade_repo
        self._position_repo = position_repo
        self._shadow = None  # optional ShadowLedger (Phase 3 SoT for basis)

    def set_shadow_ledger(self, shadow) -> None:
        self._shadow = shadow

    async def get_portfolio_summary(
        self,
        market_prices: Dict[str, float],
        balances: Dict[str, float],
    ) -> PortfolioSummary:
        """Calculate complete portfolio summary.

        Args:
            market_prices: Current prices by pair symbol (e.g., {'ADA/USD': 0.65}).
            balances: Exchange balances by currency (e.g., {'USD': 5000, 'ADA': 1500}).

        Returns:
            PortfolioSummary with all positions and P&L.
        """
        cash = get_cash_balance(balances)
        positions_detail = []
        total_invested = 0.0
        total_current = 0.0
        # Total market value of all holdings (including unknown-basis
        # positions) used for ``total_value_usd`` so portfolio value is
        # always the full picture, independent of cost-basis coverage.
        total_market_value = 0.0

        # Build price lookup by base asset
        asset_prices = {}
        for symbol, price in market_prices.items():
            if '/' in symbol:
                base = symbol.split('/')[0]
                asset_prices[base] = price

        # Get open positions from database
        db_positions = await self._position_repo.find_open_positions()
        tracked_assets = set()

        for pos in db_positions:
            asset = pos.asset
            tracked_assets.add(asset)

            current_price = asset_prices.get(asset, 0.0)
            if current_price == 0:
                continue

            # Use actual exchange balance if available (more accurate than DB)
            if asset in balances:
                actual_qty = balances[asset]
            else:
                actual_qty = float(pos.quantity.value)
            if actual_qty is None or actual_qty <= 0:
                continue

            # Phase 3: shadow lot basis preferred over float FIFO walk
            cost_basis = await self._cost_basis_for(asset, actual_qty)

            current_value = actual_qty * current_price

            # When cost basis is unknown (no trade history), P&L is
            # indeterminate — report zeros rather than phantom profits.
            has_basis = cost_basis['total_cost'] > 0
            if has_basis:
                pnl_usd = current_value - cost_basis['total_cost']
                pnl_pct = (pnl_usd / cost_basis['total_cost'] * 100)
            else:
                pnl_usd = 0.0
                pnl_pct = 0.0

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=actual_qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=cost_basis['avg_price'],
                total_invested_usd=cost_basis['total_cost'],
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=has_basis and pnl_usd >= 0,
            ))

            # Only positions with a known cost basis contribute to the
            # aggregate unrealized P&L. Otherwise ``total_current`` would
            # include full market value while ``total_invested`` stayed 0,
            # inflating aggregate P&L by the entire value of the holding.
            total_market_value += current_value
            if has_basis:
                total_invested += cost_basis['total_cost']
                total_current += current_value

        # Check for exchange balances not tracked in DB (create entries)
        for asset, qty in balances.items():
            if is_cash_asset(asset) or asset in tracked_assets or qty <= 0:
                continue
            # Kraken suffixes non-spot balances lowercase (``.staked``,
            # ``.margin``, ``.funding``, ``.bonus``). Skip anything with a
            # dot in the name -- it can't be traded via spot.
            if '.' in asset:
                continue

            current_price = asset_prices.get(asset, 0.0)
            if current_price == 0:
                continue

            cost_basis = await self._cost_basis_for(asset, qty)
            current_value = qty * current_price

            has_basis = cost_basis['total_cost'] > 0
            if has_basis:
                pnl_usd = current_value - cost_basis['total_cost']
                pnl_pct = (pnl_usd / cost_basis['total_cost'] * 100)
            else:
                pnl_usd = 0.0
                pnl_pct = 0.0

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=cost_basis['avg_price'],
                total_invested_usd=cost_basis['total_cost'],
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=has_basis and pnl_usd >= 0,
            ))

            total_market_value += current_value
            if has_basis:
                total_invested += cost_basis['total_cost']
                total_current += current_value

        # Sort by value descending
        positions_detail.sort(key=lambda p: p.current_value_usd, reverse=True)

        # Total portfolio value includes ALL holdings (known- and
        # unknown-basis) so it reflects what the exchange actually holds.
        total_value = cash + total_market_value
        # Unrealized P&L only counts holdings with a known cost basis.
        unrealized_pnl = total_current - total_invested
        unrealized_pnl_pct = (unrealized_pnl / total_invested * 100) if total_invested > 0 else 0

        return PortfolioSummary(
            total_value_usd=total_value,
            cash_usd=cash,
            invested_usd=total_invested,
            unrealized_pnl_usd=unrealized_pnl,
            unrealized_pnl_pct=unrealized_pnl_pct,
            positions=positions_detail,
            is_profitable=unrealized_pnl >= 0,
        )

    async def _cost_basis_for(self, asset: str, qty: float) -> Dict[str, float]:
        """Prefer shadow open lots; fall back to float FIFO."""
        # ponytail: float FIFO when shadow missing/empty; drop FIFO once shadow is always injected and covers every held asset
        if self._shadow is not None:
            sb = self._shadow.open_basis(asset)
            if sb and sb.get("total_cost", 0) > 0:
                # Cap to exchange holding if shadow qty differs slightly
                if qty > 0 and sb["qty"] > 0:
                    ratio = min(1.0, qty / sb["qty"])
                    return {
                        "avg_price": sb["avg_price"],
                        "total_cost": sb["total_cost"] * ratio,
                    }
                return {"avg_price": sb["avg_price"], "total_cost": sb["total_cost"]}
        return await self._calculate_fifo_cost_basis(asset, qty)

    async def _calculate_fifo_cost_basis(
        self, asset: str, current_holding: float,
    ) -> Dict[str, float]:
        """Calculate FIFO cost basis for an asset from trade history.

        Returns dict with 'avg_price' and 'total_cost'.
        """
        try:
            trades = await self._trade_repo.get_trade_history_for_asset(asset)

            # For stablecoins used as quote currency (e.g. USDC), include
            # implicit sells/buys from cross-pair trades (BUY BTC/USDC = SELL USDC)
            if asset in USD_STABLECOINS:
                implicit = await self._trade_repo.get_implicit_quote_trades(asset)
                trades.extend(implicit)
                trades.sort(key=lambda t: t.get('timestamp') or '')

            if not trades:
                return {'avg_price': 0.0, 'total_cost': 0.0}

            # Separate buys and sells, sorted by time
            buys = sorted(
                [t for t in trades if t['side'] == 'buy'],
                key=lambda t: t['timestamp'] or '',
            )
            sells = sorted(
                [t for t in trades if t['side'] == 'sell'],
                key=lambda t: t['timestamp'] or '',
            )

            # Apply FIFO: match sells against oldest buys first
            total_sold = sum(t.get('amount', 0) or 0 for t in sells)
            remaining_sold = total_sold

            remaining_buys = []
            for buy in buys:
                buy_qty = buy.get('amount', 0) or 0
                buy_price = buy.get('price', 0) or 0
                buy_cost = buy_qty * buy_price
                fee_cost = 0
                fee_info = buy.get('fee', {})
                if isinstance(fee_info, dict):
                    fee_cost = fee_info.get('cost', 0) or 0

                if remaining_sold > 0:
                    if buy_qty <= remaining_sold:
                        remaining_sold -= buy_qty
                        continue  # fully sold
                    else:
                        # Partially sold
                        remaining_qty = buy_qty - remaining_sold
                        remaining_sold = 0
                        ratio = remaining_qty / buy_qty if buy_qty > 0 else 0
                        remaining_buys.append({
                            'qty': remaining_qty,
                            'cost': buy_cost * ratio + fee_cost * ratio,
                        })
                else:
                    remaining_buys.append({
                        'qty': buy_qty,
                        'cost': buy_cost + fee_cost,
                    })

            # Cap remaining buys to actual exchange holding.
            # Without this, withdrawals/transfers not recorded as sells
            # inflate the cost basis (e.g. FIFO thinks you hold 0.16 BTC
            # but the exchange only has 0.001 BTC -> -98% phantom loss).
            # Trim from the newest lots first to preserve FIFO ordering.
            total_qty = sum(b['qty'] for b in remaining_buys)
            if current_holding > 0 and total_qty > current_holding:
                excess = total_qty - current_holding
                # Remove excess from newest (last) lots first
                while excess > 1e-12 and remaining_buys:
                    last = remaining_buys[-1]
                    if last['qty'] <= excess + 1e-12:
                        excess -= last['qty']
                        remaining_buys.pop()
                    else:
                        ratio = (last['qty'] - excess) / last['qty']
                        last['cost'] *= ratio
                        last['qty'] -= excess
                        excess = 0

            total_cost = sum(b['cost'] for b in remaining_buys)
            total_qty = sum(b['qty'] for b in remaining_buys)
            avg_price = total_cost / total_qty if total_qty > 0 else 0

            return {'avg_price': avg_price, 'total_cost': total_cost}

        except Exception as e:
            logger.warning(f"FIFO cost basis error for {asset}: {e}")
            return {'avg_price': 0.0, 'total_cost': 0.0}

    async def calculate_fifo_realized_pnl(
        self,
        asset: str,
        sell_qty: float,
        exit_price: float,
        exit_fee: float = 0.0,
        exclude_trade_ids: Optional[Collection[str]] = None,
    ) -> Dict[str, float]:
        """Compute realized P&L for a sale using FIFO cost basis.

        Matches sell_qty against the oldest buy lots to determine the
        actual cost of the units being sold, then computes:
            realized_pnl = (exit_price * sell_qty) - fifo_cost - exit_fee

        Args:
            exclude_trade_ids: Trade ids to ignore when summing prior sells
                (use when the current sell was already persisted — A-02).

        Returns dict with 'pnl_usd', 'pnl_pct', 'qty_costed', 'under_relieved'.
        If under_relieved (sell_qty > lots available), pnl is still computed
        only on costed qty but ``under_relieved`` is True so callers fail closed.
        """
        empty = {
            'pnl_usd': 0.0, 'pnl_pct': 0.0,
            'qty_costed': 0.0, 'under_relieved': True,
        }
        try:
            trades = await self._trade_repo.get_trade_history_for_asset(asset)

            if asset in USD_STABLECOINS:
                implicit = await self._trade_repo.get_implicit_quote_trades(asset)
                trades.extend(implicit)
                trades.sort(key=lambda t: t.get('timestamp') or '')

            exclude: Set[str] = set(exclude_trade_ids or ())
            if exclude:
                trades = [t for t in trades if t.get('id') not in exclude]

            if not trades:
                return empty

            buys = sorted(
                [t for t in trades if t['side'] == 'buy'],
                key=lambda t: t['timestamp'] or '',
            )
            sells = sorted(
                [t for t in trades if t['side'] == 'sell'],
                key=lambda t: t['timestamp'] or '',
            )

            # Total previously sold (not including this new sale if excluded)
            total_previously_sold = sum(t.get('amount', 0) or 0 for t in sells)

            # Walk through buys, skipping lots consumed by prior sells
            remaining_prior = total_previously_sold
            fifo_cost = 0.0
            qty_costed = 0.0

            for buy in buys:
                buy_qty = buy.get('amount', 0) or 0
                buy_price = buy.get('price', 0) or 0
                fee_info = buy.get('fee', {})
                buy_fee = (fee_info.get('cost', 0) or 0) if isinstance(fee_info, dict) else 0
                original_buy_qty = buy.get('amount', 0) or 1

                if remaining_prior > 0:
                    if buy_qty <= remaining_prior:
                        remaining_prior -= buy_qty
                        continue
                    else:
                        buy_qty -= remaining_prior
                        remaining_prior = 0

                # This lot (or partial lot) is available for the current sale
                usable = min(buy_qty, sell_qty - qty_costed)
                if usable <= 0:
                    continue
                ratio = usable / original_buy_qty if original_buy_qty else 0
                fifo_cost += usable * buy_price + buy_fee * ratio
                qty_costed += usable

                if qty_costed >= sell_qty - 1e-12:
                    break

            under_relieved = qty_costed + 1e-12 < sell_qty
            if under_relieved:
                logger.error(
                    "FIFO under-relieved for %s: sell_qty=%.8f qty_costed=%.8f "
                    "(missing lots — fail closed, do not invent basis)",
                    asset, sell_qty, qty_costed,
                )
                # Cost only what we have; still report under_relieved for callers
                effective_qty = qty_costed
            else:
                effective_qty = sell_qty

            proceeds = exit_price * effective_qty
            # Scale exit fee to costed portion when under-relieved
            fee_used = exit_fee
            if under_relieved and sell_qty > 0:
                fee_used = exit_fee * (effective_qty / sell_qty)
            pnl_usd = proceeds - fifo_cost - fee_used
            pnl_pct = (pnl_usd / fifo_cost * 100) if fifo_cost > 0 else 0.0

            return {
                'pnl_usd': pnl_usd,
                'pnl_pct': pnl_pct,
                'qty_costed': qty_costed,
                'under_relieved': under_relieved,
            }

        except Exception as e:
            logger.warning(f"FIFO realized P&L error for {asset}: {e}")
            return empty
