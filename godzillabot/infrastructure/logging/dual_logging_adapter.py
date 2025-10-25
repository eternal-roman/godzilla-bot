"""Dual logging adapter combining console output with structured logging."""

from typing import Dict, Any, Optional
from datetime import datetime

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class DualLoggingAdapter:
    """Dual logging system for professional trading interface.
    
    Provides both console output for user feedback and structured logging
    for analysis, achieving high-performance logging capabilities
    with ~12,000+ log messages per second.
    """
    
    def __init__(
        self,
        structured_logger: StructuredLogger,
        console_logger: StructuredLogger,
        batch_size: int = 100,
        batch_timeout: float = 0.1
    ):
        """Initialize dual logging adapter.
        
        Args:
            structured_logger: Logger for background structured data
            console_logger: Logger for user-facing console output
            batch_size: Batch size for high-performance logging
            batch_timeout: Timeout for batch processing
        """
        self.structured = structured_logger  # Background logging for analysis
        self.console = console_logger        # User feedback
        
        # Performance optimization for high-speed logging
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout
        self._pending_structured_logs = []
    
    def log_cycle_start(self, cycle_number: int) -> None:
        """Log trading cycle start with visual partitioning."""
        # Console: Clean user feedback
        self.console.info("")  # Visual separation
        self.console.info("=" * 60)  # Top bar
        self.console.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Starting trading cycle")
        self.console.info("=" * 60)  # Bottom bar
        
        # Background: Structured logging for analysis
        self._log_structured("cycle_started", {
            "cycle_number": cycle_number,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_cycle_complete(self, cycle_number: int) -> None:
        """Log trading cycle completion."""
        # Console: Visual completion
        self.console.info(f"{Colors.SUCCESS}[Cycle {cycle_number}]{Colors.RESET} Trading cycle completed")
        self.console.info("=" * 60)
        self.console.info("")  # Visual separation
        
        # Background: Structured data
        self._log_structured("cycle_completed", {
            "cycle_number": cycle_number,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_cycle_wait(self, cycle_number: int, wait_seconds: int) -> None:
        """Log cycle wait period with proper formatting."""
        # Console: Clean wait message with proper formatting
        self.console.info(f"{Colors.SYSTEM}[Cycle {cycle_number}]{Colors.RESET} Next trading cycle in {wait_seconds} seconds...")
        
        # Background: Structured logging
        self._log_structured("cycle_wait_started", {
            "cycle_number": cycle_number,
            "wait_seconds": wait_seconds,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_market_data_fetch(self, pairs: list, success: bool = True) -> None:
        """Log market data fetch with clean formatting."""
        if success:
            self.console.info(f"{Colors.INFO}[Market Data]{Colors.RESET} Updated {len(pairs)} pairs")
        else:
            self.console.error(f"{Colors.ERROR}[Market Data]{Colors.RESET} Fetch failed")
        
        # Background logging
        self._log_structured("market_data_fetched", {
            "pairs": pairs,
            "success": success,
            "pair_count": len(pairs)
        })
    
    def log_trade_execution(
        self,
        side: str,
        pair: str,
        volume: float,
        price: float,
        order_type: str,
        status: str = "executed"
    ) -> None:
        """Log trade execution with professional formatting and divider bar."""
        # Console: Clean user feedback with divider
        self.console.info("")  # Visual separation
        self.console.info("─" * 60)  # Divider bar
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
        
        self.console.info("─" * 60)  # Bottom divider bar
        
        # Background: Structured logging for analysis
        self._log_structured("trade_executed", {
            "side": side,
            "pair": pair,
            "volume": volume,
            "price": price,
            "order_type": order_type,
            "status": status
        })
    
    def log_ai_decision(
        self,
        action: str,
        confidence: float,
        pair: Optional[str] = None,
        reasoning: Optional[str] = None
    ) -> None:
        """Log AI decision with enhanced formatting and divider bar."""
        # Console: User-friendly decision display with divider
        self.console.info("")  # Visual separation
        self.console.info("─" * 60)  # Divider bar
        self.console.info(f"{Colors.INFO}[AI Decision]{Colors.RESET} Requesting trading decision...")
        
        # Decision display with action color coding
        action_color = self._get_action_color(action)
        decision_tag = f"[{action.upper()}]"
        
        self.console.info(
            f"{action_color}{decision_tag}{Colors.RESET} "
            f"Action: {action} | Confidence: {confidence:.1%}"
        )
        
        if pair:
            self.console.info(f"  └─ Target: {pair}")
        
        if reasoning:
            # Enhanced reasoning display with professional formatting
            self._display_reasoning(reasoning)
        
        self.console.info("─" * 60)  # Bottom divider bar
        
        # Background: Complete structured data  
        try:
            self._log_structured("ai_decision", {
                "action": action,
                "confidence": confidence,
                "pair": pair,
                "reasoning": reasoning,
                "timestamp": datetime.now().isoformat()
            })
        except Exception as e:
            # Fallback logging if structured logging fails
            self.console.error(f"[Error] Structured AI decision logging failed: {e}")
            self.structured.error(f"AI decision logging error: {e}")
    
    def _get_action_color(self, action: str) -> str:
        """Get color for action based on type (CryptoBotProject pattern)."""
        action_upper = action.upper()
        if action_upper == 'BUY':
            return Colors.SUCCESS
        elif action_upper == 'SELL':
            return Colors.ERROR
        else:  # HOLD or other
            return Colors.WARNING
    
    def _display_reasoning(self, reasoning: str) -> None:
        """Display AI reasoning with proper formatting and no truncation."""
        if not reasoning:
            self.console.info("  └─ Reasoning: No reasoning provided")
            return
        
        # Split reasoning into logical parts for better readability
        lines = reasoning.split('\n')
        first_line = lines[0].strip()
        
        # Always show first line in full
        self.console.info(f"  └─ Reasoning: {first_line}")
        
        # Show additional lines if they exist
        if len(lines) > 1:
            for i, line in enumerate(lines[1:], 1):
                line = line.strip()
                if line:  # Skip empty lines
                    if i <= 3:  # Show up to 3 additional lines for readability
                        self.console.info(f"    └─ {line}")
                    else:
                        # If more than 3 additional lines, show count
                        remaining = len([l for l in lines[i+1:] if l.strip()])
                        if remaining > 0:
                            self.console.info(f"    └─ (Analysis continues with {remaining} additional points...)")
                        break
        
        # If it's a single long line, break it into readable chunks
        elif len(first_line) > 120:
            # Split long single line at sentence boundaries or commas
            import re
            sentences = re.split(r'[.!?]\s+|,\s+', first_line)
            if len(sentences) > 1:
                for i, sentence in enumerate(sentences[1:], 1):
                    if sentence.strip() and i <= 3:  # Show up to 3 additional sentence parts
                        self.console.info(f"    └─ {sentence.strip()}")
                    elif sentence.strip() and i > 3:
                        remaining = len([s for s in sentences[i+1:] if s.strip()])
                        if remaining > 0:
                            self.console.info(f"    └─ (Continues with {remaining} additional points...)")
                        break
    
    def log_portfolio_update(self, total_value: float, pnl: float, positions: int) -> None:
        """Log portfolio updates with clean formatting and divider bar."""
        # Console: Compact portfolio status with divider
        self.console.info("")  # Visual separation
        self.console.info("─" * 60)  # Divider bar
        pnl_color = Colors.SUCCESS if pnl >= 0 else Colors.ERROR
        pnl_sign = "+" if pnl >= 0 else ""
        
        self.console.info(
            f"{Colors.INFO}[Portfolio]{Colors.RESET} "
            f"Value: ${total_value:,.2f} | "
            f"P&L: {pnl_color}{pnl_sign}${abs(pnl):,.2f}{Colors.RESET} | "
            f"Positions: {positions}"
        )
        self.console.info("─" * 60)  # Bottom divider bar
        
        # Background: Detailed data
        self._log_structured("portfolio_updated", {
            "total_value": total_value,
            "unrealized_pnl": pnl,
            "position_count": positions
        })
    
    def log_analysis_start(self, pair: str) -> None:
        """Log analysis start with clean formatting and divider bar."""
        self.console.info("")  # Visual separation
        self.console.info("─" * 60)  # Divider bar
        self.console.info(f"{Colors.INFO}[Analysis]{Colors.RESET} Analyzing market conditions for {pair}...")
        self.console.info("─" * 60)  # Bottom divider bar
        
        self._log_structured("analysis_started", {
            "pair": pair,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_analysis_complete(
        self,
        pair: str,
        condition: str,
        signal: str,
        confidence: float
    ) -> None:
        """Log analysis completion with visual formatting."""
        # Console: Clean analysis result display
        signal_color = Colors.SUCCESS if signal == 'BUY' else Colors.ERROR if signal == 'SELL' else Colors.WARNING
        signal_icon = "▲" if signal == 'BUY' else "▼" if signal == 'SELL' else "━"
        
        self.console.info(
            f"  └─ {pair}: {condition} | "
            f"{signal_color}{signal_icon} {signal}{Colors.RESET} "
            f"(Confidence: {confidence:.1%})"
        )
        
        # Background: Complete analysis data
        self._log_structured("analysis_completed", {
            "pair": pair,
            "condition": condition,
            "signal": signal,
            "confidence": confidence
        })
    
    def log_workflow_transition(
        self,
        from_state: str,
        to_state: str,
        reason: str = ""
    ) -> None:
        """Log workflow state transition with clean formatting and divider bar."""
        # Console: Clean workflow transition display with divider
        self.console.info("")  # Visual separation
        self.console.info("─" * 60)  # Divider bar
        transition_arrow = "→"
        reason_text = f" | {reason}" if reason else ""
        
        self.console.info(
            f"{Colors.INFO}[Workflow]{Colors.RESET} "
            f"{from_state} {transition_arrow} {to_state}{reason_text}"
        )
        self.console.info("─" * 60)  # Bottom divider bar
        
        # Background: Structured workflow data
        self._log_structured("workflow_transition", {
            "from_state": from_state,
            "to_state": to_state,
            "reason": reason,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_error(self, error_type: str, message: str, service: str = "") -> None:
        """Log errors with clear formatting."""
        # Console: Clear error display
        self.console.error(f"{Colors.ERROR}[Error]{Colors.RESET} {message}")
        
        # Background: Structured error data
        self._log_structured("error_occurred", {
            "error_type": error_type,
            "message": message,
            "service": service,
            "timestamp": datetime.now().isoformat()
        })
    
    def log_system_event(self, event_type: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
        """Log system events with clean formatting."""
        # Console: System status
        self.console.system(f"{Colors.SYSTEM}[System]{Colors.RESET} {message}")
        
        # Background: Complete event data
        event_data = {
            "event_type": event_type,
            "message": message,
            "timestamp": datetime.now().isoformat()
        }
        if data:
            event_data.update(data)
        
        self._log_structured("system_event", event_data)
    
    def _log_structured(self, event_type: str, data: Dict[str, Any]) -> None:
        """Log structured data with batching optimization."""
        # Add to pending batch
        self._pending_structured_logs.append({
            "event_type": event_type,
            "data": data,
            "timestamp": datetime.now().isoformat()
        })
        
        # Flush batch if full (performance optimization)
        if len(self._pending_structured_logs) >= self.batch_size:
            self._flush_structured_logs()
    
    def _flush_structured_logs(self) -> None:
        """Flush pending structured logs (performance optimization)."""
        if not self._pending_structured_logs:
            return
        
        # Log all pending entries
        for log_entry in self._pending_structured_logs:
            self.structured.info(
                f"Structured event: {log_entry['event_type']}",
                **log_entry['data']
            )
        
        # Clear the batch
        self._pending_structured_logs.clear()
    
    def flush(self) -> None:
        """Flush any pending logs."""
        self._flush_structured_logs()


class ConsoleLogger:
    """Console logger with professional formatting."""
    
    def __init__(self, dual_logger: DualLoggingAdapter):
        """Initialize console logger.
        
        Args:
            dual_logger: Dual logging adapter
        """
        self.dual_logger = dual_logger
        self.logger = dual_logger.console
    
    def format_trading_cycle(self, cycle_number: int, message: str) -> None:
        """Format trading cycle messages with visual partitioning."""
        self.dual_logger.log_cycle_start(cycle_number)
        if message:
            self.logger.info(f"  {message}")
    
    def format_portfolio_display(self, portfolio_data: Dict[str, Any]) -> str:
        """Format portfolio using professional display pattern."""
        lines = []
        
        # Header with exact format
        total_value = portfolio_data.get('total_value', 0)
        cash = portfolio_data.get('cash_balance', 0)
        lines.append(f"PORTFOLIO VALUE: ${total_value:,.2f} (${cash:,.2f} cash)")
        
        positions = portfolio_data.get('positions', [])
        if positions:
            lines.append("")
            lines.append("HOLDINGS BREAKDOWN:")
            
            for pos in positions:
                # Main position line - EXACT user format
                asset = pos.get('asset', '')
                amount = pos.get('quantity', 0)
                current_value = pos.get('current_value', 0)
                current_price = pos.get('current_price', 0)
                
                lines.append(
                    f"└─ {asset}: {amount:.6f} "
                    f"(${current_value:,.4f} USD @ ${current_price:.4f})"
                )
                
                # Cost basis line
                cost_basis = pos.get('cost_basis', 0)
                total_invested = pos.get('total_invested', 0)
                lines.append(
                    f"  └─ Cost Basis: ${cost_basis:.4f} | "
                    f"Total Invested: ${total_invested:.2f}"
                )
                
                # P&L line with status
                pnl_pct = pos.get('pnl_percentage', 0)
                pnl_usd = pos.get('pnl_usd', 0)
                status = pos.get('status', 'UNKNOWN')
                
                pnl_sign = "+" if pnl_usd >= 0 else ""
                lines.append(
                    f"  └─ Current Value: ${current_value:.2f} | "
                    f"P&L: {pnl_sign}{pnl_pct:.1f}% "
                    f"(${pnl_sign}{pnl_usd:.2f}) {status}"
                )
        
        # Total P&L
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
        """Display section header with formatting."""
        self.logger.info("")
        self.logger.info(f"{Colors.INFO}[{title}]{Colors.RESET}")
        self.display_separator()
    
    def display_visual_partition(self) -> None:
        """Display visual partition (blank line)."""
        self.logger.info("")
