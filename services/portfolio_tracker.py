"""Portfolio tracking with single-source P&L calculation.

Consolidates: portfolio value, cost basis (FIFO), unrealized P&L.
All P&L flows through this one module to avoid the old inconsistency bugs.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, List

from constants import get_cash_balance, is_cash_asset, USD_STABLECOINS
from persistence.repositories import TradeRepository, PositionRepository
logger = logging.getLogger(__name__)


@dataclass
class PositionDetail:
    """Detailed position info for display. All monetary fields use Decimal for exactness (ledger standards)."""
    asset: str
    quantity: Decimal
    current_price: Decimal
    current_value_usd: Decimal
    cost_basis_per_unit: Decimal
    total_invested_usd: Decimal
    pnl_usd: Decimal
    pnl_pct: Decimal
    is_profitable: bool


@dataclass
class PortfolioSummary:
    """Complete portfolio summary."""
    total_value_usd: Decimal
    cash_usd: Decimal
    invested_usd: Decimal
    unrealized_pnl_usd: Decimal
    unrealized_pnl_pct: Decimal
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

    async def get_portfolio_summary(
        self,
        market_prices: Dict[str, Decimal],
        balances: Dict[str, Decimal],
    ) -> PortfolioSummary:
        """Calculate complete portfolio summary using exact Decimal (ledger kernel standards).

        Args:
            market_prices: Current prices by pair symbol (Decimal values).
            balances: Exchange balances by currency (Decimal values).

        Returns:
            PortfolioSummary with all positions and P&L (exact monetary math).
        """
        # Normalize incoming to Decimal where monetary
        cash_bal = Decimal(str(get_cash_balance(balances)))
        positions_detail: List[PositionDetail] = []
        total_invested = Decimal('0')
        total_current = Decimal('0')
        # Total market value of all holdings (including unknown-basis
        # positions) used for ``total_value_usd`` so portfolio value is
        # always the full picture, independent of cost-basis coverage.
        total_market_value = Decimal('0')

        cash = _d(get_cash_balance({k: float(v) for k, v in balances.items()}))  # get_cash_balance still float-ish internally
        positions_detail: List[PositionDetail] = []
        total_invested = Decimal('0')
        total_current = Decimal('0')
        total_market_value = Decimal('0')

        # Build price lookup by base asset (as Decimal)
        asset_prices: Dict[str, Decimal] = {}
        for symbol, price in market_prices.items():
            if '/' in symbol:
                base = symbol.split('/')[0]
                asset_prices[base] = _d(price)

        db_positions = await self._position_repo.find_open_positions()
        tracked_assets = set()

        for pos in db_positions:
            asset = pos.asset
            tracked_assets.add(asset)

            current_price_f = asset_prices.get(asset, 0.0)
            if current_price_f == 0:
                continue
            current_price = Decimal(str(current_price_f))

            if asset in balances:
                actual_qty_f = balances[asset]
            else:
                actual_qty_f = float(pos.quantity.value)
            if actual_qty_f is None or actual_qty_f <= 0:
                continue
            actual_qty = Decimal(str(actual_qty_f))

            # Calculate cost basis from trade history (FIFO)
            cost_basis = await self._calculate_fifo_cost_basis(asset, float(actual_qty))

            current_value = actual_qty * current_price

            # When cost basis is unknown (no trade history), P&L is
            # indeterminate — report zeros rather than phantom profits.
            has_basis = Decimal(str(cost_basis['total_cost'])) > 0
            if has_basis:
                cb_total = Decimal(str(cost_basis['total_cost']))
                pnl_usd = current_value - cb_total
                pnl_pct = (pnl_usd / cb_total * 100) if cb_total > 0 else Decimal('0')
            else:
                pnl_usd = Decimal('0')
                pnl_pct = Decimal('0')

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=actual_qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=Decimal(str(cost_basis['avg_price'])),
                total_invested_usd=Decimal(str(cost_basis['total_cost'])),
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=has_basis and pnl_usd >= 0,
            ))

            total_market_value += current_value
            if has_basis:
                total_invested += Decimal(str(cost_basis['total_cost']))
                total_current += current_value

        # Untracked exchange balances
        for asset, qty_raw in balances.items():
            if is_cash_asset(asset) or asset in tracked_assets or _d(qty_raw) <= 0:
                continue
            if '.' in asset:
                continue

            current_price = asset_prices.get(asset, Decimal('0'))
            if current_price == 0:
                continue

            qty = _d(qty_raw)
            cost_basis = await self._calculate_fifo_cost_basis(asset, float(qty))
            cb_total = _d(cost_basis.get('total_cost', 0))
            cb_avg = _d(cost_basis.get('avg_price', 0))
            current_value = qty * current_price

            has_basis = cb_total > 0
            if has_basis:
                pnl_usd = current_value - cb_total
                pnl_pct = (pnl_usd / cb_total * 100) if cb_total > 0 else Decimal('0')
            else:
                pnl_usd = Decimal('0')
                pnl_pct = Decimal('0')

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=cb_avg,
                total_invested_usd=cb_total,
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=has_basis and pnl_usd >= 0,
            ))

            total_market_value += current_value
            if has_basis:
                total_invested += cb_total
                total_current += current_value

        positions_detail.sort(key=lambda p: p.current_value_usd, reverse=True)

        # Total portfolio value includes ALL holdings (known- and
        # unknown-basis) so it reflects what the exchange actually holds.
        total_value = cash_bal + total_market_value
        # Unrealized P&L only counts holdings with a known cost basis.
        unrealized_pnl = total_current - total_invested
        unrealized_pnl_pct = (unrealized_pnl / total_invested * 100) if total_invested > 0 else Decimal('0')

        return PortfolioSummary(
            total_value_usd=total_value,
            cash_usd=cash_bal,
            invested_usd=total_invested,
            unrealized_pnl_usd=unrealized_pnl,
            unrealized_pnl_pct=unrealized_pnl_pct,
            positions=positions_detail,
            is_profitable=unrealized_pnl >= 0,
        )

    async def _calculate_fifo_cost_basis(
        self, asset: str, current_holding: float,
    ) -> Dict[str, Decimal]:
        """Calculate FIFO cost basis for an asset from trade history.

        Returns dict with Decimal 'avg_price' and 'total_cost' (exact math).
        NOTE: Internal trade data still comes as float-ish from repo; all
        arithmetic is now Decimal to satisfy ledger exactness standards.
        """
        try:
            trades = await self._trade_repo.get_trade_history_for_asset(asset)

            if asset in USD_STABLECOINS:
                implicit = await self._trade_repo.get_implicit_quote_trades(asset)
                trades.extend(implicit)
                trades.sort(key=lambda t: t.get('timestamp') or '')

            if not trades:
                return {'avg_price': Decimal('0'), 'total_cost': Decimal('0')}

            buys = sorted(
                [t for t in trades if t['side'] == 'buy'],
                key=lambda t: t['timestamp'] or '',
            )
            sells = sorted(
                [t for t in trades if t['side'] == 'sell'],
                key=lambda t: t['timestamp'] or '',
            )

            total_sold = Decimal(str(sum(Decimal(str(t.get('amount', 0) or 0)) for t in sells)))
            remaining_sold = total_sold

            remaining_buys: List[Dict[str, Any]] = []
            for buy in buys:
                buy_qty = Decimal(str(buy.get('amount', 0) or 0))
                buy_price = Decimal(str(buy.get('price', 0) or 0))
                buy_cost = buy_qty * buy_price
                fee_cost = Decimal('0')
                fee_info = buy.get('fee', {})
                if isinstance(fee_info, dict):
                    fee_cost = Decimal(str(fee_info.get('cost', 0) or 0))

                if remaining_sold > 0:
                    if buy_qty <= remaining_sold:
                        remaining_sold -= buy_qty
                        continue
                    else:
                        remaining_qty = buy_qty - remaining_sold
                        remaining_sold = Decimal('0')
                        ratio = remaining_qty / buy_qty if buy_qty > 0 else Decimal('0')
                        remaining_buys.append({
                            'qty': remaining_qty,
                            'cost': buy_cost * ratio + fee_cost * ratio,
                        })
                else:
                    remaining_buys.append({
                        'qty': buy_qty,
                        'cost': buy_cost + fee_cost,
                    })

            total_qty = sum((b['qty'] for b in remaining_buys), Decimal('0'))
            if current_holding > 0 and total_qty > Decimal(str(current_holding)):
                excess = total_qty - Decimal(str(current_holding))
                while excess > Decimal('1e-12') and remaining_buys:
                    last = remaining_buys[-1]
                    if last['qty'] <= excess + Decimal('1e-12'):
                        excess -= last['qty']
                        remaining_buys.pop()
                    else:
                        ratio = (last['qty'] - excess) / last['qty']
                        last['cost'] = last['cost'] * ratio
                        last['qty'] -= excess
                        excess = Decimal('0')

            total_cost = sum((b['cost'] for b in remaining_buys), Decimal('0'))
            total_qty = sum((b['qty'] for b in remaining_buys), Decimal('0'))
            avg_price = total_cost / total_qty if total_qty > 0 else Decimal('0')

            return {'avg_price': avg_price, 'total_cost': total_cost}

        except Exception as e:
            logger.warning(f"FIFO cost basis error for {asset}: {e}")
            return {'avg_price': Decimal('0'), 'total_cost': Decimal('0')}

    async def calculate_fifo_realized_pnl(
        self, asset: str, sell_qty: float, exit_price: float, exit_fee: float = 0.0,
    ) -> Dict[str, Decimal]:
        """Compute realized P&L for a sale using FIFO cost basis (exact Decimal).

        See _calculate_fifo_cost_basis for details.
        """
        try:
            trades = await self._trade_repo.get_trade_history_for_asset(asset)

            if asset in USD_STABLECOINS:
                implicit = await self._trade_repo.get_implicit_quote_trades(asset)
                trades.extend(implicit)
                trades.sort(key=lambda t: t.get('timestamp') or '')

            if not trades:
                return {'pnl_usd': Decimal('0'), 'pnl_pct': Decimal('0')}

            buys = sorted([t for t in trades if t['side'] == 'buy'], key=lambda t: t['timestamp'] or '')
            sells = sorted([t for t in trades if t['side'] == 'sell'], key=lambda t: t['timestamp'] or '')

            total_previously_sold = Decimal(str(sum(Decimal(str(t.get('amount', 0) or 0)) for t in sells)))
            remaining_prior = total_previously_sold
            fifo_cost = Decimal('0')
            qty_costed = Decimal('0')
            d_sell_qty = Decimal(str(sell_qty))
            d_exit_price = Decimal(str(exit_price))
            d_exit_fee = Decimal(str(exit_fee))

            for buy in buys:
                buy_qty = Decimal(str(buy.get('amount', 0) or 0))
                buy_price = Decimal(str(buy.get('price', 0) or 0))
                fee_info = buy.get('fee', {})
                buy_fee = Decimal(str((fee_info.get('cost', 0) or 0) if isinstance(fee_info, dict) else 0))

                if remaining_prior > 0:
                    if buy_qty <= remaining_prior:
                        remaining_prior -= buy_qty
                        continue
                    else:
                        buy_qty -= remaining_prior
                        remaining_prior = Decimal('0')

                usable = min(buy_qty, d_sell_qty - qty_costed)
                if usable <= 0:
                    continue
                ratio = usable / (Decimal(str(buy.get('amount', 0) or 1)))
                fifo_cost += usable * buy_price + buy_fee * ratio
                qty_costed += usable

                if qty_costed >= d_sell_qty:
                    break

            proceeds = d_exit_price * d_sell_qty
            pnl_usd = proceeds - fifo_cost - d_exit_fee
            pnl_pct = (pnl_usd / fifo_cost * 100) if fifo_cost > 0 else Decimal('0')

            return {'pnl_usd': pnl_usd, 'pnl_pct': pnl_pct}

        except Exception as e:
            logger.warning(f"FIFO realized P&L error for {asset}: {e}")
            return {'pnl_usd': Decimal('0'), 'pnl_pct': Decimal('0')}
