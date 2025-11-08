"""Trading console output for displaying trading decisions and status."""

from typing import Dict, Any, Optional

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class TradingOutput:
    """Console output for trading decisions and status."""
    
    def __init__(self, logger: StructuredLogger):
        """Initialize trading output.
        
        Args:
            logger: Logger for console output
        """
        self.logger = logger
    
    def cycle_start(self, cycle_number: int) -> None:
        """Log trading cycle start."""
        self.logger.info("")
        self.logger.info("=" * 60)
        self.logger.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Starting trading cycle")
        self.logger.info("=" * 60)
    
    def cycle_complete(self, cycle_number: int) -> None:
        """Log trading cycle completion."""
        self.logger.info(f"{Colors.SUCCESS}[Cycle {cycle_number}]{Colors.RESET} Trading cycle completed")
        self.logger.info("=" * 60)
        self.logger.info("")
    
    def cycle_wait(self, cycle_number: int, wait_seconds: int) -> None:
        """Log cycle wait period."""
        self.logger.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Next trading cycle in {wait_seconds} seconds...")
    
    def market_data(self, pairs: list, success: bool = True) -> None:
        """Log market data fetch."""
        if success:
            self.logger.info(f"{Colors.INFO}[Market Data]{Colors.RESET} Updated {len(pairs)} pairs")
        else:
            self.logger.error(f"{Colors.ERROR}[Market Data]{Colors.RESET} Fetch failed")
    
    def market_price(self, pair: str, price: float, spread: float) -> None:
        """Log market price update."""
        self.logger.info(
            f"  └─ {pair}: ${price:,.8f} (Spread: {spread:.3f}%)"
        )
    
    def trade(self, side: str, pair: str, volume: float, price: float, order_type: str, status: str = "executed") -> None:
        """Log trade execution."""
        side_color = Colors.SUCCESS if side.upper() == 'BUY' else Colors.ERROR
        order_tag = f"[{side.upper()} | {order_type}]"
        
        if status == "executed":
            self.logger.info(
                f"{side_color}{order_tag}{Colors.RESET} "
                f"{volume:.8f} {pair} @ ${price:.8f}"
            )
        else:
            self.logger.warning(
                f"{Colors.WARNING}{order_tag}{Colors.RESET} "
                f"{status} - {volume:.8f} {pair}"
            )
    
    def portfolio(self, total_value: float, pnl: float, positions: int) -> None:
        """Log portfolio status."""
        pnl_color = Colors.SUCCESS if pnl >= 0 else Colors.ERROR
        pnl_sign = "+" if pnl >= 0 else ""
        
        self.logger.info(
            f"{Colors.INFO}[Portfolio]{Colors.RESET} "
            f"Value: ${total_value:,.2f} | "
            f"P&L: {pnl_color}{pnl_sign}${abs(pnl):,.2f}{Colors.RESET} | "
            f"Positions: {positions}"
        )
    
    def analysis_start(self, pair: str) -> None:
        """Log analysis start."""
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[Analysis]{Colors.RESET} Analyzing market conditions for {pair}...")
    
    def analysis_result(self, pair: str, condition: str, signal: str, confidence: float) -> None:
        """Log analysis result."""
        signal_color = Colors.SUCCESS if signal == 'BUY' else Colors.ERROR if signal == 'SELL' else Colors.WARNING
        signal_icon = "▲" if signal == 'BUY' else "▼" if signal == 'SELL' else "━"
        
        self.logger.info(
            f"  └─ {pair}: {condition} | "
            f"{signal_color}{signal_icon} {signal}{Colors.RESET} "
            f"(Confidence: {confidence:.1%})"
        )
    
    def signal(self, action: str, pair: str, confidence: float, system: str, reasoning: str) -> None:
        """Log Turtle Trading signal."""
        action_color = Colors.SUCCESS if action == 'BUY' else Colors.ERROR if action == 'SELL' else Colors.WARNING
        
        self.logger.info(
            f"{action_color}[{action}]{Colors.RESET} Action: {action} | Confidence: {confidence:.1%} | System: {system}"
        )
        self.logger.info(f"  └─ Target: {pair}")
        
        clean_reasoning = ' '.join(str(reasoning).strip().split())
        self.logger.info(f"  └─ Reasoning: {clean_reasoning}")
    
    def workflow(self, from_state: str, to_state: str, reason: str = "") -> None:
        """Log workflow state transition."""
        self.logger.info("")
        self.logger.info("=" * 60)
        transition_arrow = "→"
        reason_text = f" | {reason}" if reason else ""
        
        self.logger.info(
            f"{Colors.INFO}[Workflow]{Colors.RESET} "
            f"{from_state} {transition_arrow} {to_state}{reason_text}"
        )
        self.logger.info("=" * 60)
    
    def error(self, message: str) -> None:
        """Log error."""
        self.logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} {message}")
    
    def warning(self, message: str) -> None:
        """Log warning."""
        self.logger.warning(f"{Colors.WARNING}[Warning]{Colors.RESET} {message}")
    
    def info(self, message: str) -> None:
        """Log info message."""
        self.logger.info(message)
    
    def system(self, message: str) -> None:
        """Log system message."""
        self.logger.system(f"{Colors.SYSTEM}[System]{Colors.RESET} {message}")
    
    def portfolio_display(self, portfolio_data: Dict[str, Any]) -> str:
        """Format portfolio for display."""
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

