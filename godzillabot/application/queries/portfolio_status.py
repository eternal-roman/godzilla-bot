"""Portfolio status query and handler."""

from dataclasses import dataclass
from typing import List, Dict, Optional

from godzillabot.application.queries.base import Query, QueryHandler
from godzillabot.core.value_objects import Money, Percentage, Price, Quantity
from godzillabot.core.repositories import PositionRepository, MarketDataRepository
from godzillabot.core.entities import Position
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class PositionInfo:
    """Information about a single position."""
    asset: str
    quantity: Quantity
    entry_price: Price
    current_price: Price
    current_value: Money
    cost_basis: Money
    unrealized_pnl: Money
    unrealized_pnl_percentage: Percentage
    is_profitable: bool


@dataclass
class PortfolioSummary:
    """Portfolio summary information."""
    total_value: Money
    cash_balance: Money
    invested_value: Money
    total_unrealized_pnl: Money
    total_unrealized_pnl_percentage: Percentage
    positions: List[PositionInfo]
    holdings_breakdown: Dict[str, float]  # Asset -> percentage of portfolio
    
    def format_for_display(self) -> str:
        """Format portfolio for console display."""
        lines = []
        lines.append("CURRENT PORTFOLIO:")
        lines.append(f"PORTFOLIO VALUE: ${self.total_value.amount:,.2f} (${self.cash_balance.amount:,.2f} cash)")
        lines.append("")
        lines.append("HOLDINGS BREAKDOWN:")
        
        for position in self.positions:
            # Main position line
            lines.append(
                f"• {position.asset}: {position.quantity.value} "
                f"(${position.current_value.amount:,.2f} USD @ ${position.current_price.value:,.2f})"
            )
            
            # Cost basis line
            lines.append(
                f"  └─ Cost Basis: ${position.entry_price.value:,.2f} | "
                f"Total Invested: ${position.cost_basis.amount:,.2f}"
            )
            
            # P&L line
            pnl_symbol = "✓" if position.is_profitable else "⚠️"
            pnl_status = "PROFITABLE" if position.is_profitable else "BELOW COST BASIS"
            pnl_sign = "+" if position.unrealized_pnl.amount >= 0 else ""
            
            lines.append(
                f"  └─ Current Value: ${position.current_value.amount:,.2f} | "
                f"P&L: {pnl_sign}{position.unrealized_pnl_percentage.value:.1f}% "
                f"(${pnl_sign}{position.unrealized_pnl.amount:,.2f}) {pnl_symbol} {pnl_status}"
            )
        
        # Total P&L
        if self.total_unrealized_pnl.amount != 0:
            lines.append("")
            pnl_sign = "+" if self.total_unrealized_pnl.amount >= 0 else ""
            status = "✓ PROFITABLE" if self.total_unrealized_pnl.amount >= 0 else "⚠️ AT LOSS"
            lines.append(
                f"UNREALIZED P&L: ${pnl_sign}{self.total_unrealized_pnl.amount:,.2f} {status}"
            )
        
        return "\n".join(lines)


@dataclass
class GetPortfolioStatusQuery(Query):
    """Query to get portfolio status."""
    include_closed_positions: bool = False
    base_currency: str = "USD"


class GetPortfolioStatusQueryHandler(QueryHandler[GetPortfolioStatusQuery, PortfolioSummary]):
    """Handler for portfolio status query."""
    
    def __init__(
        self,
        position_repo: PositionRepository,
        market_data_repo: MarketDataRepository,
        get_balance_fn=None,  # Function to get exchange balance
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize handler."""
        self._position_repo = position_repo
        self._market_data_repo = market_data_repo
        self._get_balance_fn = get_balance_fn
        self._logger = logger or StructuredLogger(__name__)
    
    async def handle(self, query: GetPortfolioStatusQuery) -> PortfolioSummary:
        """Handle portfolio status query."""
        # Get open positions
        open_positions = await self._position_repo.find_open_positions()
        
        # Get cash balance
        cash_balance = await self._get_cash_balance(query.base_currency)
        
        # Calculate position information
        position_infos = []
        total_current_value = cash_balance
        total_invested_value = 0.0
        holdings_breakdown = {}
        
        for position in open_positions:
            # Get current market price
            from godzillabot.core.value_objects import TradingPair
            pair = TradingPair(position.asset, query.base_currency)
            market_data = await self._market_data_repo.get_latest(pair)
            
            if market_data:
                current_price = market_data.last
            else:
                # No fallback data allowed - must have live market data
                raise ValueError(f"No live market data available for {position.asset}. Cannot calculate portfolio without live prices.")
            
            # Calculate values
            current_value = float(position.quantity.value) * float(current_price.value)
            cost_basis = float(position.quantity.value) * float(position.entry_price.value)
            unrealized_pnl = current_value - cost_basis
            unrealized_pnl_pct = (unrealized_pnl / cost_basis * 100) if cost_basis > 0 else 0
            
            position_info = PositionInfo(
                asset=position.asset,
                quantity=position.quantity,
                entry_price=position.entry_price,
                current_price=current_price,
                current_value=Money(current_value, query.base_currency),
                cost_basis=Money(cost_basis, query.base_currency),
                unrealized_pnl=Money(unrealized_pnl, query.base_currency),
                unrealized_pnl_percentage=Percentage(unrealized_pnl_pct),
                is_profitable=unrealized_pnl >= 0
            )
            
            position_infos.append(position_info)
            total_current_value += current_value
            total_invested_value += cost_basis
        
        # Calculate holdings breakdown
        if total_current_value > 0:
            for position_info in position_infos:
                holdings_breakdown[position_info.asset] = (
                    float(position_info.current_value.amount) / total_current_value * 100
                )
            holdings_breakdown[query.base_currency] = cash_balance / total_current_value * 100
        
        # Calculate total P&L
        total_unrealized_pnl = total_current_value - cash_balance - total_invested_value
        total_unrealized_pnl_pct = (
            (total_unrealized_pnl / total_invested_value * 100) if total_invested_value > 0 else 0
        )
        
        return PortfolioSummary(
            total_value=Money(total_current_value, query.base_currency),
            cash_balance=Money(cash_balance, query.base_currency),
            invested_value=Money(total_invested_value, query.base_currency),
            total_unrealized_pnl=Money(total_unrealized_pnl, query.base_currency),
            total_unrealized_pnl_percentage=Percentage(total_unrealized_pnl_pct),
            positions=position_infos,
            holdings_breakdown=holdings_breakdown
        )
    
    async def _get_cash_balance(self, currency: str) -> float:
        """Get cash balance from exchange - no fallbacks allowed."""
        if not self._get_balance_fn:
            raise ValueError("No balance function configured - cannot get live balance data")
        
        try:
            balances = await self._get_balance_fn()
            if currency not in balances:
                raise ValueError(f"No live balance data for {currency}")
            return balances[currency]
        except Exception as e:
            self._logger.error(f"Failed to get live balance for {currency}: {e}")
            raise ValueError(f"Cannot get live balance for {currency}: {e}")