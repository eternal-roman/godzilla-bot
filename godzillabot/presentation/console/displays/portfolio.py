"""Portfolio display for console application."""

from typing import Optional
from datetime import datetime

from godzillabot.shared.constants import Colors
from godzillabot.infrastructure.messaging.event_bus import EventHandler
from godzillabot.core.events import PositionUpdatedEvent
from godzillabot.application.queries.portfolio_status import PortfolioSummary


class PortfolioDisplay(EventHandler):
    """Display portfolio information in console."""
    
    def __init__(self):
        """Initialize portfolio display."""
        self._last_update: Optional[datetime] = None
        self._portfolio_summary: Optional[PortfolioSummary] = None
    
    async def handle(self, event: PositionUpdatedEvent) -> None:
        """Handle position update events."""
        self._last_update = datetime.now()
        # In a real implementation, we'd fetch updated portfolio here
    
    def display(self, portfolio: PortfolioSummary) -> None:
        """Display portfolio summary.
        
        Args:
            portfolio: Portfolio summary to display
        """
        self._portfolio_summary = portfolio
        
        print(f"\n{Colors.INFO}{'═' * 70}{Colors.RESET}")
        print(portfolio.format_for_display())
        print(f"{Colors.INFO}{'═' * 70}{Colors.RESET}\n")
    
    def display_compact(self, portfolio: PortfolioSummary) -> None:
        """Display compact portfolio summary.
        
        Args:
            portfolio: Portfolio summary to display
        """
        self._portfolio_summary = portfolio
        
        total_value = portfolio.total_value.amount
        cash = portfolio.cash_balance.amount
        pnl = portfolio.total_unrealized_pnl.amount
        pnl_pct = portfolio.total_unrealized_pnl_percentage.value
        
        pnl_color = Colors.SUCCESS if pnl >= 0 else Colors.ERROR
        pnl_sign = "+" if pnl >= 0 else ""
        
        print(
            f"{Colors.INFO}[Portfolio]{Colors.RESET} "
            f"Value: ${total_value:,.2f} | "
            f"Cash: ${cash:,.2f} | "
            f"P&L: {pnl_color}{pnl_sign}${pnl:,.2f} ({pnl_sign}{pnl_pct:.1f}%){Colors.RESET}"
        )
    
    def display_positions(self, portfolio: PortfolioSummary) -> None:
        """Display individual positions.
        
        Args:
            portfolio: Portfolio summary with positions
        """
        if not portfolio.positions:
            print(f"{Colors.INFO}[Positions]{Colors.RESET} No open positions")
            return
        
        print(f"\n{Colors.INFO}[Positions]{Colors.RESET}")
        print(f"{'Asset':<10} {'Quantity':>12} {'Entry':>10} {'Current':>10} {'P&L':>15} {'Status':<15}")
        print("─" * 80)
        
        for pos in portfolio.positions:
            pnl_color = Colors.SUCCESS if pos.is_profitable else Colors.ERROR
            pnl_sign = "+" if pos.unrealized_pnl.amount >= 0 else ""
            status = "PROFITABLE" if pos.is_profitable else "AT LOSS"
            
            print(
                f"{pos.asset:<10} "
                f"{pos.quantity.value:>12.6f} "
                f"${pos.entry_price.value:>9.2f} "
                f"${pos.current_price.value:>9.2f} "
                f"{pnl_color}{pnl_sign}${abs(pos.unrealized_pnl.amount):>8.2f} "
                f"({pnl_sign}{pos.unrealized_pnl_percentage.value:>5.1f}%){Colors.RESET} "
                f"{status:<15}"
            )
    
    def get_last_update(self) -> Optional[datetime]:
        """Get timestamp of last update."""
        return self._last_update