"""Simple logging adapter for console output."""

from typing import Dict, Any, Optional
from datetime import datetime

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class DualLoggingAdapter:
    """Simple logging adapter for console output and basic structured logging."""
    
    def __init__(
        self,
        structured_logger: StructuredLogger,
        console_logger: StructuredLogger
    ):
        """Initialize logging adapter.
        
        Args:
            structured_logger: Logger for structured data
            console_logger: Logger for console output
        """
        self.structured = structured_logger
        self.console = console_logger
    
    def log_cycle_start(self, cycle_number: int) -> None:
        """Log trading cycle start."""
        self.console.info("")
        self.console.info("=" * 60)
        self.console.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Starting trading cycle")
        self.console.info("=" * 60)
        self.structured.info(f"Cycle {cycle_number} started", cycle_number=cycle_number)
    
    def log_cycle_complete(self, cycle_number: int) -> None:
        """Log trading cycle completion."""
        self.console.info(f"{Colors.SUCCESS}[Cycle {cycle_number}]{Colors.RESET} Trading cycle completed")
        self.console.info("=" * 60)
        self.console.info("")
        self.structured.info(f"Cycle {cycle_number} completed", cycle_number=cycle_number)
    
    def log_cycle_wait(self, cycle_number: int, wait_seconds: int) -> None:
        """Log cycle wait period."""
        self.console.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Next trading cycle in {wait_seconds} seconds...")
        self.structured.info(f"Cycle {cycle_number} waiting", cycle_number=cycle_number, wait_seconds=wait_seconds)
    
    def log_market_data_fetch(self, pairs: list, success: bool = True) -> None:
        """Log market data fetch."""
        if success:
            self.console.info(f"{Colors.INFO}[Market Data]{Colors.RESET} Updated {len(pairs)} pairs")
        else:
            self.console.error(f"{Colors.ERROR}[Market Data]{Colors.RESET} Fetch failed")
        self.structured.info("Market data fetched", pairs=pairs, success=success)
    
    def log_trade_execution(
        self,
        side: str,
        pair: str,
        volume: float,
        price: float,
        order_type: str,
        status: str = "executed"
    ) -> None:
        """Log trade execution."""
        side_color = Colors.SUCCESS if side.upper() == 'BUY' else Colors.ERROR
        order_tag = f"[{side.upper()} | {order_type}]"
        
        if status == "executed":
            self.console.info(
                f"{side_color}{order_tag}{Colors.RESET} "
                f"{volume:.8f} {pair} @ ${price:.8f}"
            )
        else:
            self.console.warning(
                f"{Colors.WARNING}{order_tag}{Colors.RESET} "
                f"{status} - {volume:.8f} {pair}"
            )
        self.structured.info("Trade executed", side=side, pair=pair, volume=volume, price=price, order_type=order_type, status=status)
    
    def log_portfolio_update(self, total_value: float, pnl: float, positions: int) -> None:
        """Log portfolio updates."""
        pnl_color = Colors.SUCCESS if pnl >= 0 else Colors.ERROR
        pnl_sign = "+" if pnl >= 0 else ""
        
        self.console.info(
            f"{Colors.INFO}[Portfolio]{Colors.RESET} "
            f"Value: ${total_value:,.2f} | "
            f"P&L: {pnl_color}{pnl_sign}${abs(pnl):,.2f}{Colors.RESET} | "
            f"Positions: {positions}"
        )
        self.structured.info("Portfolio updated", total_value=total_value, unrealized_pnl=pnl, position_count=positions)
    
    def log_analysis_start(self, pair: str) -> None:
        """Log analysis start."""
        self.console.info("")
        self.console.info(f"{Colors.INFO}[Analysis]{Colors.RESET} Analyzing market conditions for {pair}...")
        self.structured.info("Analysis started", pair=pair)
    
    def log_analysis_complete(
        self,
        pair: str,
        condition: str,
        signal: str,
        confidence: float
    ) -> None:
        """Log analysis completion."""
        signal_color = Colors.SUCCESS if signal == 'BUY' else Colors.ERROR if signal == 'SELL' else Colors.WARNING
        signal_icon = "▲" if signal == 'BUY' else "▼" if signal == 'SELL' else "━"
        
        self.console.info(
            f"  └─ {pair}: {condition} | "
            f"{signal_color}{signal_icon} {signal}{Colors.RESET} "
            f"(Confidence: {confidence:.1%})"
        )
        self.structured.info("Analysis completed", pair=pair, condition=condition, signal=signal, confidence=confidence)
    
    def log_workflow_transition(
        self,
        from_state: str,
        to_state: str,
        reason: str = ""
    ) -> None:
        """Log workflow state transition."""
        self.console.info("")
        self.console.info("=" * 60)
        transition_arrow = "→"
        reason_text = f" | {reason}" if reason else ""
        
        self.console.info(
            f"{Colors.INFO}[Workflow]{Colors.RESET} "
            f"{from_state} {transition_arrow} {to_state}{reason_text}"
        )
        self.console.info("=" * 60)
        self.structured.info("Workflow transition", from_state=from_state, to_state=to_state, reason=reason)
    
    def log_error(self, error_type: str, message: str, service: str = "") -> None:
        """Log errors."""
        self.console.error(f"{Colors.ERROR}[Error]{Colors.RESET} {message}")
        self.structured.error("Error occurred", error_type=error_type, message=message, service=service)
    
    def log_system_event(self, event_type: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Log system events."""
        self.console.system(f"{Colors.SYSTEM}[System]{Colors.RESET} {message}")
        event_data = {"event_type": event_type, "message": message}
        if data:
            event_data.update(data)
        self.structured.info("System event", **event_data)
    
    def flush(self) -> None:
        """Flush any pending logs."""
        pass  # No batching, so nothing to flush


class ConsoleLogger:
    """Console logger wrapper."""
    
    def __init__(self, dual_logger: DualLoggingAdapter):
        """Initialize console logger."""
        self.dual_logger = dual_logger
        self.logger = dual_logger.console
    
    def format_trading_cycle(self, cycle_number: int, message: str) -> None:
        """Format trading cycle messages."""
        self.dual_logger.log_cycle_start(cycle_number)
        if message:
            self.logger.info(f"  {message}")
    
    def format_portfolio_display(self, portfolio_data: Dict[str, Any]) -> str:
        """Format portfolio display."""
        lines = []
        
        total_value = portfolio_data.get('total_value', 0)
        cash = portfolio_data.get('cash_balance', 0)
        lines.append(f"PORTFOLIO VALUE: ${total_value:,.2f} (${cash:,.2f} cash)")
        
        positions = portfolio_data.get('positions', [])
        if positions:
            lines.append("")
            lines.append("HOLDINGS BREAKDOWN:")
            
            for pos in positions:
                asset = pos.get('asset', '')
                amount = pos.get('quantity', 0)
                current_value = pos.get('current_value', 0)
                current_price = pos.get('current_price', 0)
                
                lines.append(
                    f"└─ {asset}: {amount:.6f} "
                    f"(${current_value:,.4f} USD @ ${current_price:.4f})"
                )
                
                cost_basis = pos.get('cost_basis', 0)
                total_invested = pos.get('total_invested', 0)
                lines.append(
                    f"  └─ Cost Basis: ${cost_basis:.4f} | "
                    f"Total Invested: ${total_invested:.2f}"
                )
                
                pnl_pct = pos.get('pnl_percentage', 0)
                pnl_usd = pos.get('pnl_usd', 0)
                status = pos.get('status', 'UNKNOWN')
                
                pnl_sign = "+" if pnl_usd >= 0 else ""
                lines.append(
                    f"  └─ Current Value: ${current_value:.2f} | "
                    f"P&L: {pnl_sign}{pnl_pct:.1f}% "
                    f"(${pnl_sign}{pnl_usd:.2f}) {status}"
                )
        
        total_pnl = portfolio_data.get('total_unrealized_pnl', 0)
        if total_pnl != 0:
            lines.append("")
            pnl_sign = "+" if total_pnl >= 0 else ""
            status = "📈 PROFITABLE" if total_pnl >= 0 else "⚠️ AT LOSS"
            lines.append(f"UNREALIZED P&L: ${pnl_sign}{total_pnl:.2f} {status}")
        
        return "\n".join(lines)
    
    def display_separator(self, length: int = 70) -> None:
        """Display visual separator."""
        self.logger.info("═" * length)
    
    def display_section_header(self, title: str) -> None:
        """Display section header."""
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[{title}]{Colors.RESET}")
        self.display_separator()
    
    def display_visual_partition(self) -> None:
        """Display visual partition."""
        self.logger.info("")
