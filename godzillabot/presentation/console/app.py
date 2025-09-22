"""Main console application for GodzillaBot."""

import asyncio
import sys
from datetime import datetime
from typing import Optional
import argparse

from godzillabot.shared.config import ConfigLoader, Settings
from godzillabot.shared.constants import Colors
from godzillabot.shared.container import create_integrated_container
from godzillabot.infrastructure.logging import setup_logging, StructuredLogger
from godzillabot.application.orchestration import TradingCycleOrchestrator, TradingCycleConfig
from godzillabot.infrastructure.persistence.sqlite import SQLiteDatabase
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from .displays import BannerDisplay, PortfolioDisplay, MarketDisplay, TradeDisplay
from .commands import CommandParser, CommandHandler


class ConsoleApplication:
    """Main console application for GodzillaBot."""
    
    def __init__(self, settings: Settings, mode: str = "live"):
        """Initialize console application.
        
        Args:
            settings: Application settings
            mode: Trading mode (live, dry_run, backtest)
        """
        self._settings = settings
        self._mode = mode
        self._logger = StructuredLogger(__name__)
        self._running = False
        self._orchestrator: Optional[TradingCycleOrchestrator] = None
        self._event_bus: Optional[AsyncEventBus] = None
        self._exchange_service = None  # Track exchange service for cleanup
        self._database = None  # Track database for cleanup
        
        # Display components
        self._banner_display = BannerDisplay()
        self._portfolio_display = PortfolioDisplay()
        self._market_display = MarketDisplay()
        self._trade_display = TradeDisplay()
        
        # Command handling
        self._command_parser = CommandParser()
        self._command_handler: Optional[CommandHandler] = None
        
        # Note: Signal handlers are set up in main.py for immediate exit
    
    async def initialize(self) -> None:
        """Initialize all components."""
        try:
            # Display banner
            self._banner_display.show()
            
            self._logger.info(
                f"{Colors.SYSTEM}[System]{Colors.RESET} GodzillaBot v2.0.0 initializing..."
            )
            
            # Initialize event bus
            self._logger.info(f"{Colors.INFO}[Init]{Colors.RESET} Starting event bus...")
            self._event_bus = AsyncEventBus()
            await self._event_bus.start()
            
            # Initialize database
            self._logger.info(f"{Colors.INFO}[Init]{Colors.RESET} Initializing database...")
            db_path = "data/godzillabot.db"  # Default database path
            self._database = SQLiteDatabase(db_path)
            await self._database.initialize()
            
            # Initialize repositories
            from godzillabot.infrastructure.persistence.sqlite import (
                SQLiteTradeRepository,
                SQLitePositionRepository,
                SQLiteMarketDataRepository
            )
            
            trade_repo = SQLiteTradeRepository(self._database)
            position_repo = SQLitePositionRepository(self._database)
            market_repo = SQLiteMarketDataRepository(self._database)
            
            # Initialize exchange service - ALL modes use real Kraken
            self._logger.info(f"{Colors.INFO}[Init]{Colors.RESET} Connecting to Kraken...")
            
            from godzillabot.infrastructure.exchanges.kraken_adapter import KrakenExchangeAdapter
            from godzillabot.infrastructure.exchanges.paper_trading_adapter import PaperTradingAdapter
            import os
            
            # Get API credentials - required for ALL modes
            api_key = os.getenv('KRAKEN_API_KEY', '')
            api_secret = os.getenv('KRAKEN_SECRET_KEY', '')
            
            if not api_key or not api_secret:
                raise ValueError("Kraken API credentials required for ALL modes. Please check your .env file.")
            
            # Create real Kraken adapter for ALL modes
            real_kraken = KrakenExchangeAdapter(api_key=api_key, api_secret=api_secret)
            
            if self._mode == "live":
                # Live mode: Real Kraken trading with real money
                self._exchange_service = real_kraken
                self._logger.info(f"{Colors.SUCCESS}[Exchange]{Colors.RESET} Connected to Kraken (Live Trading)")
            else:
                # dry_run and backtest: Live data + simulated execution
                self._exchange_service = PaperTradingAdapter(real_kraken)
                mode_desc = "Paper Trading" if self._mode == "dry_run" else "Backtesting"
                self._logger.info(f"{Colors.SUCCESS}[Exchange]{Colors.RESET} Connected to Kraken (Live Data, {mode_desc})")
            await self._exchange_service.initialize()
            
            # Initialize AI service - ALL modes use real Grok AI
            self._logger.info(f"{Colors.INFO}[Init]{Colors.RESET} Connecting to Grok AI...")
            
            from godzillabot.infrastructure.ai.learning.adaptive_grok_adapter import AdaptiveGrokAIAdapter
            from godzillabot.infrastructure.ai.learning.decision_tracker import AIDecisionTracker
            from godzillabot.shared.trading_constants import TradingConstants
            from godzillabot.infrastructure.logging import DualLoggingAdapter, StructuredLogger
            import os
            
            # Get xAI API key - required for ALL modes
            xai_api_key = os.getenv('XAI_API_KEY', '')
            if not xai_api_key:
                raise ValueError("xAI API key required for ALL modes. Please check your .env file.")
            
            # Create trading constants and decision tracker
            trading_constants = TradingConstants(self._settings)
            decision_tracker = AIDecisionTracker()
            
            # Create dual logger for AI
            structured_logger = StructuredLogger("godzillabot.ai.structured")
            console_logger = StructuredLogger("godzillabot.ai.console")
            dual_logger = DualLoggingAdapter(structured_logger, console_logger)
            
            # Use adaptive Grok AI for ALL modes
            ai_service = AdaptiveGrokAIAdapter(
                api_key=xai_api_key,
                trading_constants=trading_constants,
                decision_tracker=decision_tracker,
                model=self._settings.ai.model,
                temperature=self._settings.ai.temperature,
                max_tokens=self._settings.ai.max_tokens,
                base_timeout=self._settings.ai.timeout,
                dual_logger=dual_logger
            )
            
            # Mode-specific logging
            if self._mode == "live":
                self._logger.info(f"{Colors.SUCCESS}[AI]{Colors.RESET} Connected to Grok AI (Live Trading)")
            elif self._mode == "dry_run":
                self._logger.info(f"{Colors.SUCCESS}[AI]{Colors.RESET} Connected to Grok AI (Live Decisions, Paper Trading)")
            else:  # backtest
                self._logger.info(f"{Colors.SUCCESS}[AI]{Colors.RESET} Connected to Grok AI (Live Decisions, Backtesting)")
            
            # Initialize technical analysis service
            from godzillabot.infrastructure.analysis.ta_service import TechnicalAnalysisService
            ta_service = TechnicalAnalysisService(
                market_data_repo=market_repo,
                exchange_service=self._exchange_service
            )
            
            # Initialize use cases
            from godzillabot.application.use_cases.analyze_market import AnalyzeMarketUseCase
            from godzillabot.application.use_cases.execute_trade import ExecuteTradeUseCase
            from godzillabot.application.use_cases.monitor_positions import MonitorPositionsUseCase
            
            analyze_market = AnalyzeMarketUseCase(
                market_data_repo=market_repo,
                ta_service=ta_service
            )
            
            execute_trade = ExecuteTradeUseCase(
                trade_repo=trade_repo,
                position_repo=position_repo,
                exchange_service=self._exchange_service,
                event_bus=self._event_bus
            )
            
            monitor_positions = MonitorPositionsUseCase(
                position_repo=position_repo,
                market_data_repo=market_repo,
                event_bus=self._event_bus
            )
            
            # Initialize command and query buses
            from godzillabot.application.commands.base import CommandBus
            from godzillabot.application.queries.base import QueryBus
            
            command_bus = CommandBus()
            query_bus = QueryBus()
            
            # Register command handlers
            from godzillabot.application.commands.place_trade import (
                PlaceTradeCommand,
                PlaceTradeCommandHandler
            )
            from godzillabot.application.commands.close_position import (
                ClosePositionCommand,
                ClosePositionCommandHandler
            )
            
            command_bus.register(
                PlaceTradeCommand,
                PlaceTradeCommandHandler(execute_trade)
            )
            
            command_bus.register(
                ClosePositionCommand,
                ClosePositionCommandHandler(position_repo, execute_trade, self._event_bus)
            )
            
            # Register query handlers
            from godzillabot.application.queries.portfolio_status import (
                PortfolioQuery,
                PortfolioHandler
            )
            from godzillabot.application.queries.market_analysis import (
                GetMarketAnalysisQuery,
                GetMarketAnalysisQueryHandler
            )
            
            # Create portfolio handler with trade history function
            from godzillabot.core.services.cost_basis_calculator import CostBasisCalculator
            from godzillabot.core.value_objects import TradingPair
            from decimal import Decimal
            
            cost_basis_calc = CostBasisCalculator()
            
            # Create trade history function
            async def get_trade_history(asset: str):
                """Get trade history from database for cost basis calculation."""
                try:
                    # Get all trades to find ones involving this asset
                    all_trades = await trade_repo.get_all()
                    
                    # Filter trades where the base asset matches the requested asset
                    relevant_trades = [
                        trade for trade in all_trades 
                        if trade.pair.base == asset and trade.status.value.lower() in ['executed', 'closed', 'filled']
                    ]
                    
                    # Convert trades to trade history format
                    trade_history = []
                    for trade in relevant_trades:
                        try:
                            # Keep as string to avoid float/Decimal mixing in cost basis calculator
                            price_usd = str(trade.executed_price.value) if trade.executed_price else str(trade.price.value)
                            amount = str(trade.quantity.value)
                            
                            if float(price_usd) <= 0:
                                continue
                            
                            trade_data = {
                                'id': str(trade.id),
                                'timestamp': trade.executed_at.timestamp() if trade.executed_at else trade.created_at.timestamp(),
                                'amount': amount,
                                'side': trade.side.value.lower(),
                                'price': price_usd,
                                'symbol': str(trade.pair),
                                'fee': {'cost': 0, 'currency': 'USD'},
                                'cost_usd': float(amount) * float(price_usd),  # Only for display, calculator will use strings
                                'fee_cost_usd': 0
                            }
                            trade_history.append(trade_data)
                        except Exception:
                            continue
                    
                    trade_history.sort(key=lambda x: x['timestamp'])
                    return trade_history
                except Exception:
                    return []
            
            async def get_btc_usd_rate():
                try:
                    market_data = await self._exchange_service.get_market_data(TradingPair('BTC', 'USD'))
                    return Decimal(str(market_data.last.value))
                except Exception:
                    return Decimal('100000')  # Fallback rate
            
            portfolio_handler = PortfolioHandler(
                position_repo=position_repo,
                market_data_repo=market_repo,
                cost_basis_calculator=cost_basis_calc,
                get_balance_fn=self._exchange_service.get_balance,
                get_trade_history_fn=get_trade_history,
                get_btc_usd_rate_fn=get_btc_usd_rate
            )
            
            query_bus.register(
                PortfolioQuery,
                portfolio_handler
            )
            
            query_bus.register(
                GetMarketAnalysisQuery,
                GetMarketAnalysisQueryHandler(analyze_market)
            )
            
            # Initialize orchestrator
            self._logger.info(f"{Colors.INFO}[Init]{Colors.RESET} Starting trading orchestrator with enhanced AI...")
            
            cycle_config = TradingCycleConfig(
                market_data_interval=self._settings.trading.data_fetch_interval,
                ai_decision_interval=self._settings.trading.query_interval,
                position_monitoring_interval=60
            )
            
            # Create enhanced AI services
            from godzillabot.infrastructure.analysis.enhanced_market_data_service import EnhancedMarketDataService
            from godzillabot.infrastructure.ai.multi_stage_ai_orchestrator import MultiStageAIOrchestrator
            from godzillabot.infrastructure.logging import DualLoggingAdapter, StructuredLogger
            
            # Create dual logger for enhanced services
            structured_logger = StructuredLogger("godzillabot.enhanced.structured")
            console_logger = StructuredLogger("godzillabot.enhanced.console")
            enhanced_dual_logger = DualLoggingAdapter(structured_logger, console_logger)
            
            # Create enhanced market data service
            enhanced_data_service = EnhancedMarketDataService(
                exchange_adapter=self._exchange_service,
                logger=StructuredLogger("enhanced_data_service")
            )
            
            # Create multi-stage AI orchestrator
            multi_stage_ai = MultiStageAIOrchestrator(
                ai_service=ai_service,
                enhanced_data_service=enhanced_data_service,
                dual_logger=enhanced_dual_logger,
                logger=StructuredLogger("multi_stage_ai")
            )
            
            self._orchestrator = TradingCycleOrchestrator(
                settings=self._settings,
                analyze_market_use_case=analyze_market,
                monitor_positions_use_case=monitor_positions,
                command_bus=command_bus,
                query_bus=query_bus,
                event_bus=self._event_bus,
                ai_service=ai_service,
                exchange_service=self._exchange_service,
                market_data_repo=market_repo,
                portfolio_handler=portfolio_handler,
                config=cycle_config,
                enhanced_data_service=enhanced_data_service,  # ✅ Enhanced services
                multi_stage_ai=multi_stage_ai  # ✅ Enhanced services
            )
            
            # Initialize command handler with simple buses for console commands
            # The orchestrator uses its own internal buses for trading operations
            self._command_handler = CommandHandler(
                orchestrator=self._orchestrator,
                query_bus=query_bus,  # Use simple bus for console queries
                command_bus=command_bus,  # Use simple bus for console commands
                portfolio_display=self._portfolio_display,
                market_display=self._market_display,
                trade_display=self._trade_display
            )
            
            # Subscribe displays to events
            self._setup_event_subscriptions()
            
            self._logger.success(
                f"{Colors.SUCCESS}[Ready]{Colors.RESET} GodzillaBot initialized successfully"
            )
            print()  # Visual separation
            
        except Exception as e:
            self._logger.error(
                f"{Colors.ERROR}[Error]{Colors.RESET} Failed to initialize: {e}"
            )
            raise
    
    def _setup_event_subscriptions(self) -> None:
        """Setup event subscriptions for displays."""
        from godzillabot.core.events import (
            TradeExecutedEvent,
            PositionUpdatedEvent,
            MarketDataFetchedEvent
        )
        
        # Portfolio display subscriptions
        self._event_bus.subscribe(
            PositionUpdatedEvent,
            self._portfolio_display
        )
        
        # Market display subscriptions
        self._event_bus.subscribe(
            MarketDataFetchedEvent,
            self._market_display
        )
        
        # Trade display subscriptions
        self._event_bus.subscribe(
            TradeExecutedEvent,
            self._trade_display
        )
    
    async def run(self) -> None:
        """Run the console application."""
        self._running = True
        
        try:
            # Start orchestrator
            await self._orchestrator.start()
            
            self._logger.info(
                f"{Colors.SUCCESS}[Running]{Colors.RESET} Bot is running in {self._mode} mode"
            )
            self._logger.info(
                f"{Colors.INFO}[Info]{Colors.RESET} Type 'help' for available commands"
            )
            print()  # Visual separation
            
            # Show prompt immediately to indicate readiness
            print(f"{Colors.SUCCESS}[Ready]{Colors.RESET} GodzillaBot is ready for commands.")
            print(f"{Colors.INFO}[Commands]{Colors.RESET} Available: help, status, portfolio, trade, exit")
            print()  # Visual separation
            sys.stdout.flush()  # Ensure output appears immediately
            
            # Start command loop
            await self._run_command_loop()
            
        except Exception as e:
            self._logger.error(
                f"{Colors.ERROR}[Error]{Colors.RESET} Application error: {e}"
            )
            raise
        # Note: No finally block - we want immediate exit on Ctrl+C
    
    async def _run_command_loop(self) -> None:
        """Run the interactive command loop."""
        import aioconsole
        
        while self._running:
            try:
                # Get user input
                command_str = await aioconsole.ainput(f"{Colors.INFO}>{Colors.RESET} ")
                
                if not command_str.strip():
                    continue
                
                # Parse command
                command = self._command_parser.parse(command_str)
                
                if command.name == "exit" or command.name == "quit":
                    self._running = False
                    break
                
                # Handle command
                await self._command_handler.handle(command)
                
            except KeyboardInterrupt:
                print(f"\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped")
                self._running = False
                return  # Exit immediately
            except Exception as e:
                self._logger.error(
                    f"{Colors.ERROR}[Error]{Colors.RESET} Command error: {e}"
                )
    
    async def shutdown(self) -> None:
        """Shutdown the application gracefully."""
        self._logger.info(
            f"\n{Colors.SYSTEM}[System]{Colors.RESET} Shutting down GodzillaBot..."
        )
        
        try:
            # Set short timeouts for shutdown to prevent hanging
            shutdown_timeout = 2.0  # 2 seconds max
            
            # Stop orchestrator with timeout
            if self._orchestrator:
                try:
                    await asyncio.wait_for(self._orchestrator.stop(), timeout=shutdown_timeout)
                except asyncio.TimeoutError:
                    self._logger.warning("Orchestrator shutdown timed out")
            
            # Close exchange service with timeout
            if self._exchange_service:
                try:
                    await asyncio.wait_for(self._exchange_service.close(), timeout=shutdown_timeout)
                    self._logger.info("Exchange service closed")
                except asyncio.TimeoutError:
                    self._logger.warning("Exchange service shutdown timed out")
                except Exception as e:
                    self._logger.warning(f"Exchange service shutdown error: {e}")
            
            # Close database with timeout
            if self._database:
                try:
                    await asyncio.wait_for(self._database.close(), timeout=shutdown_timeout)
                    self._logger.info("Database closed")
                except asyncio.TimeoutError:
                    self._logger.warning("Database shutdown timed out")
                except Exception as e:
                    self._logger.warning(f"Database shutdown error: {e}")
            
            # Stop event bus with timeout  
            if self._event_bus:
                try:
                    await asyncio.wait_for(self._event_bus.shutdown(timeout=1.0), timeout=shutdown_timeout)
                except asyncio.TimeoutError:
                    self._logger.warning("Event bus shutdown timed out")
            
            self._logger.success(
                f"{Colors.SUCCESS}[Shutdown]{Colors.RESET} GodzillaBot stopped"
            )
            
        except Exception as e:
            self._logger.error(
                f"{Colors.ERROR}[Error]{Colors.RESET} Error during shutdown: {e}"
            )
            # Don't re-raise - just exit


async def main():
    """Main entry point."""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="GodzillaBot - Crypto Trading Bot")
    parser.add_argument(
        "--mode",
        choices=["live", "dry_run", "backtest"],
        default="dry_run",
        help="Trading mode"
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to configuration file"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="Logging level"
    )
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(level=args.log_level)
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load_from_file(args.config)
    
    # Validate configuration
    config_loader.validate(settings)
    
    # Create and run application
    app = ConsoleApplication(settings, mode=args.mode)
    
    try:
        await app.initialize()
        await app.run()
    except KeyboardInterrupt:
        # Immediate exit on Ctrl+C - don't hang in shutdown
        print(f"\n{Colors.WARNING}[Interrupted]{Colors.RESET} Stopping GodzillaBot...")
        await app.shutdown()
        return
    except Exception as e:
        print(f"{Colors.ERROR}[Fatal]{Colors.RESET} {e}")
        import traceback
        traceback.print_exc()
        await app.shutdown()
        sys.exit(1)
    finally:
        # Ensure cleanup even on normal exit
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(main())