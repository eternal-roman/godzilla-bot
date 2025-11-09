"""Command handler for console interface."""

from typing import Optional, Dict, Any
from datetime import datetime

from godzillabot.shared.constants import Colors
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.application.orchestration import TradingCycleOrchestrator
from godzillabot.application.commands.base import CommandBus
from godzillabot.application.queries.base import QueryBus
from godzillabot.application.commands.place_trade import PlaceTradeCommand
from godzillabot.application.commands.close_position import ClosePositionCommand
from godzillabot.application.queries.portfolio_status import PortfolioQuery
from godzillabot.application.queries.market_analysis import GetMarketAnalysisQuery
from godzillabot.core.value_objects import TradingPair, Quantity, Price
from godzillabot.core.enums import OrderType, OrderSide
from ..displays import PortfolioDisplay, MarketDisplay, TradeDisplay
from .parser import Command, CommandParser


class CommandHandler:
    """Handle parsed commands from console."""
    
    def __init__(
        self,
        orchestrator: TradingCycleOrchestrator,
        query_bus: QueryBus,
        command_bus: CommandBus,
        portfolio_display: PortfolioDisplay,
        market_display: MarketDisplay,
        trade_display: TradeDisplay
    ):
        """Initialize command handler.
        
        Args:
            orchestrator: Trading cycle orchestrator
            query_bus: Query bus for queries
            command_bus: Command bus for commands
            portfolio_display: Portfolio display component
            market_display: Market display component
            trade_display: Trade display component
        """
        self._orchestrator = orchestrator
        self._query_bus = query_bus
        self._command_bus = command_bus
        self._portfolio_display = portfolio_display
        self._market_display = market_display
        self._trade_display = trade_display
        self._logger = StructuredLogger(__name__)
        self._parser = CommandParser()
        
        # Command mapping
        self._commands = {
            'help': self._handle_help,
            'portfolio': self._handle_portfolio,
            'market': self._handle_market,
            'trades': self._handle_trades,
            'buy': self._handle_buy,
            'sell': self._handle_sell,
            'close': self._handle_close,
            'status': self._handle_status,
            'config': self._handle_config,
            'start': self._handle_start,
            'stop': self._handle_stop
        }
    
    async def handle(self, command: Command) -> None:
        """Handle a parsed command.
        
        Args:
            command: Parsed command to handle
        """
        if not command.name:
            return
        
        handler = self._commands.get(command.name)
        if handler:
            try:
                await handler(command)
            except Exception as e:
                self._logger.error(
                    f"{Colors.ERROR}[Error]{Colors.RESET} Command failed: {e}"
                )
        else:
            print(
                f"{Colors.WARNING}[Unknown]{Colors.RESET} "
                f"Unknown command: '{command.name}'. Type 'help' for available commands."
            )
    
    async def _handle_help(self, command: Command) -> None:
        """Handle help command."""
        print(self._parser.get_help())
    
    async def _handle_portfolio(self, command: Command) -> None:
        """Handle portfolio command."""
        try:
            # Query portfolio status
            query = PortfolioQuery()
            portfolio = await self._query_bus.execute(query)
            
            # Display based on options
            if command.kwargs.get('compact'):
                self._portfolio_display.display_compact(portfolio)
            else:
                self._portfolio_display.display(portfolio)
                
                if command.kwargs.get('positions'):
                    self._portfolio_display.display_positions(portfolio)
                    
        except Exception as e:
            print(f"{Colors.ERROR}[Error]{Colors.RESET} Failed to get portfolio: {e}")
    
    async def _handle_market(self, command: Command) -> None:
        """Handle market command."""
        try:
            # Determine which pairs to analyze
            if command.args:
                pairs = [TradingPair.from_string(arg) for arg in command.args]
            else:
                # Use configured pairs
                pairs = [
                    TradingPair.from_string(p) 
                    for p in self._orchestrator._settings.trading.pairs
                ]
            
            # Query market analysis
            query = GetMarketAnalysisQuery(pairs=pairs)
            analysis = await self._query_bus.execute(query)
            
            # Display analysis
            self._market_display.display_analysis(analysis)
            
        except Exception as e:
            print(f"{Colors.ERROR}[Error]{Colors.RESET} Failed to get market data: {e}")
    
    async def _handle_trades(self, command: Command) -> None:
        """Handle trades command."""
        try:
            from godzillabot.application.queries.base import Query
            from dataclasses import dataclass
            
            @dataclass
            class GetTradeHistoryQuery(Query):
                """Query for trade history."""
                limit: int = 10
                include_closed: bool = True
            
            # Try to get trade history if query handler exists
            try:
                query = GetTradeHistoryQuery(limit=10)
                # For now, use the display as we don't have the query handler implemented yet
                print(f"{Colors.INFO}[Trades]{Colors.RESET} Recent Trade History:")
                self._trade_display.display_recent()
            except Exception:
                # Fallback to display
                print(f"{Colors.INFO}[Trades]{Colors.RESET} Recent Trade History:")
                self._trade_display.display_recent()
            
        except Exception as e:
            print(f"{Colors.ERROR}[Error]{Colors.RESET} Failed to get trades: {e}")
    
    async def _handle_buy(self, command: Command) -> None:
        """Handle buy command."""
        await self._handle_trade(command, OrderSide.BUY)
    
    async def _handle_sell(self, command: Command) -> None:
        """Handle sell command."""
        await self._handle_trade(command, OrderSide.SELL)
    
    async def _handle_trade(self, command: Command, side: OrderSide) -> None:
        """Handle buy/sell trade commands."""
        try:
            # Validate arguments
            if len(command.args) < 2:
                print(
                    f"{Colors.ERROR}[Error]{Colors.RESET} "
                    f"Usage: {command.name} <pair> <amount> [options]"
                )
                return
            
            # Parse arguments
            pair = TradingPair.from_string(command.args[0])
            quantity = Quantity(float(command.args[1]))
            
            # Determine order type
            order_type_str = command.kwargs.get('type', 'market').lower()
            if order_type_str == 'market':
                order_type = OrderType.MARKET
            elif order_type_str == 'limit':
                order_type = OrderType.LIMIT
            else:
                print(f"{Colors.ERROR}[Error]{Colors.RESET} Invalid order type: {order_type_str}")
                return
            
            # Get price for limit orders
            limit_price = None
            if order_type == OrderType.LIMIT:
                if 'price' not in command.kwargs:
                    print(
                        f"{Colors.ERROR}[Error]{Colors.RESET} "
                        "Limit orders require --price parameter"
                    )
                    return
                limit_price = Price(float(command.kwargs['price']))
            
            # Get optional parameters
            stop_loss = None
            if 'stop-loss' in command.kwargs:
                stop_loss = Price(float(command.kwargs['stop-loss']))
            
            take_profit = None
            if 'take-profit' in command.kwargs:
                take_profit = Price(float(command.kwargs['take-profit']))
            
            confidence = float(command.kwargs.get('confidence', 0.0))
            
            # Create trade command
            trade_command = PlaceTradeCommand(
                pair=pair,
                side=side,
                quantity=quantity,
                order_type=order_type,
                limit_price=limit_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                confidence=confidence,
                strategy_id="manual",
                notes=f"Manual {side.value.lower()} from console"
            )
            
            print(
                f"{Colors.INFO}[Order]{Colors.RESET} "
                f"Placing {side.value.lower()} order for {quantity.value} {pair}..."
            )
            
            # Execute trade
            result = await self._command_bus.execute(trade_command)
            
            if result.status.value == "SUCCESS":
                # Handle both Price object and float (defensive)
                if result.executed_price:
                    if hasattr(result.executed_price, 'value'):
                        price_value = float(result.executed_price.value)
                    else:
                        price_value = float(result.executed_price)
                    print(
                        f"{Colors.SUCCESS}[Success]{Colors.RESET} "
                        f"Order executed at ${price_value:,.2f}"
                    )
                else:
                    print(
                        f"{Colors.SUCCESS}[Success]{Colors.RESET} "
                        f"Order executed (price not available)"
                    )
            else:
                print(
                    f"{Colors.ERROR}[Failed]{Colors.RESET} "
                    f"Order failed: {result.message}"
                )
                
        except Exception as e:
            print(f"{Colors.ERROR}[Error]{Colors.RESET} Trade command failed: {e}")
    
    async def _handle_close(self, command: Command) -> None:
        """Handle close position command."""
        try:
            # Validate arguments
            if not command.args:
                print(
                    f"{Colors.ERROR}[Error]{Colors.RESET} "
                    "Usage: close <asset> [options]"
                )
                return
            
            asset = command.args[0].upper()
            
            # Get optional quantity
            quantity = None
            if 'quantity' in command.kwargs:
                quantity = Quantity(float(command.kwargs['quantity']))
            
            # Create close command
            close_command = ClosePositionCommand(
                asset=asset,
                quantity=quantity,
                reason=command.kwargs.get('reason', 'manual_close')
            )
            
            print(
                f"{Colors.INFO}[Close]{Colors.RESET} "
                f"Closing position for {asset}..."
            )
            
            # Execute close
            result = await self._command_bus.execute(close_command)
            
            if result.success:
                pnl_color = Colors.SUCCESS if result.realized_pnl >= 0 else Colors.ERROR
                pnl_sign = "+" if result.realized_pnl >= 0 else ""
                
                print(
                    f"{Colors.SUCCESS}[Success]{Colors.RESET} "
                    f"Position closed at ${result.exit_price.value:,.2f} | "
                    f"P&L: {pnl_color}{pnl_sign}${abs(result.realized_pnl):,.2f}{Colors.RESET}"
                )
            else:
                print(
                    f"{Colors.ERROR}[Failed]{Colors.RESET} "
                    f"{result.message}"
                )
                
        except Exception as e:
            print(f"{Colors.ERROR}[Error]{Colors.RESET} Close command failed: {e}")
    
    async def _handle_status(self, command: Command) -> None:
        """Handle status command."""
        state = self._orchestrator._state_machine.current_state
        context = self._orchestrator._context
        
        print(f"\n{Colors.INFO}[Bot Status]{Colors.RESET}")
        print(f"State: {state.value}")
        print(f"Cycle: #{context.cycle_number}")
        print(f"Uptime: {datetime.now() - context.start_time}")
        print(f"Consecutive Errors: {context.consecutive_errors}")
        
        if context.last_market_fetch:
            print(f"Last Market Fetch: {datetime.now() - context.last_market_fetch} ago")
        
        if context.last_signal_evaluation:
            print(f"Last Signal Evaluation: {datetime.now() - context.last_signal_evaluation} ago")
    
    async def _handle_config(self, command: Command) -> None:
        """Handle config command."""
        settings = self._orchestrator._settings
        
        print(f"\n{Colors.INFO}[Configuration]{Colors.RESET}")
        print(f"Mode: {settings.trading.mode}")
        print(f"Pairs: {', '.join(settings.trading.pairs)}")
        print(f"Intervals: {', '.join(settings.trading.intervals)}")
        print(f"Confidence Threshold: {settings.trading.confidence_threshold:.1%}")
        print(f"Query Interval: {settings.trading.query_interval}s")
        print(f"Data Fetch Interval: {settings.trading.data_fetch_interval}s")
    
    async def _handle_start(self, command: Command) -> None:
        """Handle start command."""
        if self._orchestrator._running:
            print(f"{Colors.WARNING}[Warning]{Colors.RESET} Bot is already running")
        else:
            await self._orchestrator.start()
            print(f"{Colors.SUCCESS}[Started]{Colors.RESET} Trading bot started")
    
    async def _handle_stop(self, command: Command) -> None:
        """Handle stop command."""
        if not self._orchestrator._running:
            print(f"{Colors.WARNING}[Warning]{Colors.RESET} Bot is not running")
        else:
            await self._orchestrator.stop()
            print(f"{Colors.SUCCESS}[Stopped]{Colors.RESET} Trading bot stopped")