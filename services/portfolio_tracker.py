"""Portfolio tracking with single-source P&L calculation.

Consolidates: portfolio value, cost basis (FIFO), unrealized P&L.
All P&L flows through this one module to avoid the old inconsistency bugs.
"""

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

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
        # Include USD-equivalent stablecoins in cash total
        cash = balances.get('USD', 0.0) + balances.get('USDC', 0.0) + balances.get('USDT', 0.0)
        positions_detail = []
        total_invested = 0.0
        total_current = 0.0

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

            # Calculate cost basis from trade history (FIFO)
            cost_basis = await self._calculate_fifo_cost_basis(asset, actual_qty)

            current_value = actual_qty * current_price

            # When cost basis is unknown (no trade history), P&L is
            # indeterminate — report zeros rather than phantom profits.
            if cost_basis['total_cost'] == 0:
                pnl_usd = 0.0
                pnl_pct = 0.0
            else:
                pnl_usd = current_value - cost_basis['total_cost']
                pnl_pct = (pnl_usd / cost_basis['total_cost'] * 100)

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=actual_qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=cost_basis['avg_price'],
                total_invested_usd=cost_basis['total_cost'],
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=pnl_usd >= 0 if cost_basis['total_cost'] > 0 else False,
            ))

            total_invested += cost_basis['total_cost']
            total_current += current_value

        # Check for exchange balances not tracked in DB (create entries)
        for asset, qty in balances.items():
            if asset == 'USD' or asset in tracked_assets or qty <= 0:
                continue
            if '.STAKED' in asset:
                continue  # skip staked assets

            current_price = asset_prices.get(asset, 0.0)
            if current_price == 0:
                continue

            # Try to get cost basis from trade history
            cost_basis = await self._calculate_fifo_cost_basis(asset, qty)
            current_value = qty * current_price

            if cost_basis['total_cost'] == 0:
                pnl_usd = 0.0
                pnl_pct = 0.0
            else:
                pnl_usd = current_value - cost_basis['total_cost']
                pnl_pct = (pnl_usd / cost_basis['total_cost'] * 100)

            positions_detail.append(PositionDetail(
                asset=asset,
                quantity=qty,
                current_price=current_price,
                current_value_usd=current_value,
                cost_basis_per_unit=cost_basis['avg_price'],
                total_invested_usd=cost_basis['total_cost'],
                pnl_usd=pnl_usd,
                pnl_pct=pnl_pct,
                is_profitable=pnl_usd >= 0 if cost_basis['total_cost'] > 0 else False,
            ))

            total_invested += cost_basis['total_cost']
            total_current += current_value

        # Sort by value descending
        positions_detail.sort(key=lambda p: p.current_value_usd, reverse=True)

        total_value = cash + total_current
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
            if asset in ('USDC', 'USDT', 'DAI'):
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

            total_cost = sum(b['cost'] for b in remaining_buys)
            total_qty = sum(b['qty'] for b in remaining_buys)
            avg_price = total_cost / total_qty if total_qty > 0 else 0

            return {'avg_price': avg_price, 'total_cost': total_cost}

        except Exception as e:
            logger.warning(f"FIFO cost basis error for {asset}: {e}")
            return {'avg_price': 0.0, 'total_cost': 0.0}
