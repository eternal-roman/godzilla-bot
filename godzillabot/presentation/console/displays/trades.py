"""Trade history display for console application."""

from typing import List, Optional
from datetime import datetime
from collections import deque

from godzillabot.shared.constants import Colors
from godzillabot.infrastructure.messaging.event_bus import EventHandler
from godzillabot.core.events import TradeExecutedEvent
from godzillabot.core.entities import Trade


class TradeDisplay(EventHandler):
    """Display trade information in console."""
    
    def __init__(self, max_trades: int = 10):
        """Initialize trade display.
        
        Args:
            max_trades: Maximum number of recent trades to keep
        """
        self._max_trades = max_trades
        self._recent_trades: deque = deque(maxlen=max_trades)
        self._last_update: Optional[datetime] = None
    
    async def handle(self, event: TradeExecutedEvent) -> None:
        """Handle trade executed events."""
        self._last_update = datetime.now()
        # Add trade info to recent trades
        self._recent_trades.append({
            'trade_id': event.trade_id,
            'executed_at': event.executed_at,
            'price': event.executed_price
        })
        
        # Display notification
        print(
            f"\n{Colors.SUCCESS}[Trade Executed]{Colors.RESET} "
            f"ID: {event.trade_id.value[:8]}... | "
            f"Price: ${event.executed_price.value:,.2f} | "
            f"Time: {event.executed_at.strftime('%H:%M:%S')}"
        )
    
    def display_history(self, trades: List[Trade]) -> None:
        """Display trade history.
        
        Args:
            trades: List of trades to display
        """
        if not trades:
            print(f"{Colors.INFO}[Trade History]{Colors.RESET} No trades to display")
            return
        
        print(f"\n{Colors.INFO}[Trade History]{Colors.RESET}")
        print(
            f"{'Time':<20} {'Pair':<12} {'Side':<6} {'Quantity':>12} "
            f"{'Price':>10} {'Fees':>8} {'P&L':>12} {'Status':<10}"
        )
        print("─" * 110)
        
        for trade in trades[-self._max_trades:]:
            # Format trade data
            time_str = trade.created_at.strftime('%Y-%m-%d %H:%M:%S')
            pair_str = str(trade.pair)
            side_str = trade.side.value
            quantity = trade.quantity.value
            price = trade.price.value
            fees = trade.fees.amount if trade.fees else 0
            
            # Determine P&L and color
            if trade.profit_loss:
                pnl = trade.profit_loss.amount
                pnl_color = Colors.SUCCESS if pnl >= 0 else Colors.ERROR
                pnl_sign = "+" if pnl >= 0 else ""
                pnl_str = f"{pnl_color}{pnl_sign}${abs(pnl):,.2f}{Colors.RESET}"
            else:
                pnl_str = "N/A"
            
            # Side color
            side_color = Colors.SUCCESS if side_str == "BUY" else Colors.ERROR
            
            # Status color
            status = trade.status.value
            if status == "EXECUTED":
                status_color = Colors.SUCCESS
            elif status == "FAILED":
                status_color = Colors.ERROR
            else:
                status_color = Colors.WARNING
            
            print(
                f"{time_str:<20} "
                f"{pair_str:<12} "
                f"{side_color}{side_str:<6}{Colors.RESET} "
                f"{quantity:>12.6f} "
                f"${price:>9.2f} "
                f"${fees:>7.2f} "
                f"{pnl_str:>12} "
                f"{status_color}{status:<10}{Colors.RESET}"
            )
    
    def display_summary(self, trades: List[Trade]) -> None:
        """Display trade summary statistics.
        
        Args:
            trades: List of trades for summary
        """
        if not trades:
            return
        
        # Calculate statistics
        total_trades = len(trades)
        winning_trades = sum(1 for t in trades if t.profit_loss and t.profit_loss.amount > 0)
        losing_trades = sum(1 for t in trades if t.profit_loss and t.profit_loss.amount < 0)
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
        
        total_pnl = sum(
            t.profit_loss.amount for t in trades 
            if t.profit_loss
        )
        
        total_fees = sum(
            t.fees.amount for t in trades 
            if t.fees
        )
        
        # Display summary
        print(f"\n{Colors.INFO}[Trade Summary]{Colors.RESET}")
        print(f"Total Trades: {total_trades} | Win Rate: {win_rate:.1f}%")
        print(f"Winning: {winning_trades} | Losing: {losing_trades}")
        
        pnl_color = Colors.SUCCESS if total_pnl >= 0 else Colors.ERROR
        pnl_sign = "+" if total_pnl >= 0 else ""
        
        print(
            f"Total P&L: {pnl_color}{pnl_sign}${abs(total_pnl):,.2f}{Colors.RESET} | "
            f"Total Fees: ${total_fees:,.2f}"
        )
    
    def display_recent(self) -> None:
        """Display recent trades from memory."""
        if not self._recent_trades:
            print(f"{Colors.INFO}[Recent Trades]{Colors.RESET} No recent trades")
            return
        
        print(f"\n{Colors.INFO}[Recent Trades]{Colors.RESET}")
        for trade_info in self._recent_trades:
            print(
                f"└─ {trade_info['executed_at'].strftime('%H:%M:%S')} - "
                f"${trade_info['price'].value:,.2f}"
            )
    
    def get_last_update(self) -> Optional[datetime]:
        """Get timestamp of last update."""
        return self._last_update