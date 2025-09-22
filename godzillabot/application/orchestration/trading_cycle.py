"""Trading cycle orchestrator with visual console interface."""

import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass

from godzillabot.core.value_objects import TradingPair
from godzillabot.core.enums import OrderSide
from godzillabot.shared.config import Settings
from godzillabot.application.use_cases.analyze_market import (
    AnalyzeMarketUseCase,
    MarketAnalysisRequest,
    MarketAnalysisResult,
    TechnicalSignal
)
from godzillabot.infrastructure.analysis.enhanced_market_data_service import EnhancedMarketDataService
from godzillabot.infrastructure.ai.multi_stage_ai_orchestrator import (
    MultiStageAIOrchestrator, AnalysisStage, QuickDecision
)
from godzillabot.application.use_cases.monitor_positions import (
    MonitorPositionsUseCase,
    PositionMonitoringRequest
)
from godzillabot.application.commands.place_trade import PlaceTradeCommand
from godzillabot.application.commands.close_position import ClosePositionCommand
from godzillabot.application.commands.base import CommandBus
from godzillabot.application.queries.portfolio_status import PortfolioQuery, PortfolioHandler
from godzillabot.application.queries.base import QueryBus
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.infrastructure.logging import (
    StructuredLogger, 
    LogContext, 
    DualLoggingAdapter, 
    ConsoleLogger
)
from godzillabot.shared.constants import Colors
from .trading_state import TradingState, TradingStateMachine


@dataclass
class TradingCycleConfig:
    """Configuration for trading cycle."""
    market_data_interval: int = 180  # 3 minutes
    ai_decision_interval: int = 2700  # 45 minutes
    position_monitoring_interval: int = 60  # 1 minute
    max_consecutive_errors: int = 5
    error_cooldown_seconds: int = 300  # 5 minutes


@dataclass
class TradingContext:
    """Context for current trading cycle."""
    cycle_number: int
    start_time: datetime
    last_market_fetch: Optional[datetime] = None
    last_ai_decision: Optional[datetime] = None
    last_market_analysis: Optional[datetime] = None
    market_analysis: Optional[Dict[str, MarketAnalysisResult]] = None
    ai_decision: Optional[Dict[str, Any]] = None
    ai_analysis_result: Optional[Any] = None  # Store complete AI analysis result
    consecutive_errors: int = 0


class TradingCycleOrchestrator:
    """Trading cycle orchestrator with professional console interface and dual logging."""
    
    def __init__(
        self,
        settings: Settings,
        analyze_market_use_case: AnalyzeMarketUseCase,
        monitor_positions_use_case: MonitorPositionsUseCase,
        command_bus: CommandBus,
        query_bus: QueryBus,
        event_bus: AsyncEventBus,
        ai_service,  # AI service for trading decisions
        exchange_service,  # Exchange service for market data  
        market_data_repo,  # Market data repository
        portfolio_handler: Optional[PortfolioHandler] = None,
        config: Optional[TradingCycleConfig] = None,
        enhanced_data_service: Optional[EnhancedMarketDataService] = None,
        multi_stage_ai: Optional[MultiStageAIOrchestrator] = None
    ):
        """Initialize orchestrator.
        
        Args:
            settings: Application settings
            analyze_market_use_case: Market analysis use case
            monitor_positions_use_case: Position monitoring use case
            command_bus: Command bus for executing commands
            query_bus: Query bus for executing queries
            event_bus: Event bus for publishing events
            ai_service: AI service for trading decisions
            exchange_service: Exchange service for market data
            market_data_repo: Market data repository
            portfolio_handler: Portfolio query handler with cost basis support
            config: Trading cycle configuration
        """
        self._settings = settings
        self._analyze_market = analyze_market_use_case
        self._monitor_positions_use_case = monitor_positions_use_case
        self._command_bus = command_bus
        self._query_bus = query_bus
        self._event_bus = event_bus
        self._ai_service = ai_service
        self._exchange_service = exchange_service
        self._market_data_repo = market_data_repo
        self._portfolio_handler = portfolio_handler
        self._config = config or TradingCycleConfig()
        
        # Enhanced AI-driven services
        self._enhanced_data_service = enhanced_data_service
        self._multi_stage_ai = multi_stage_ai
        
        self._state_machine = TradingStateMachine()
        self._context = TradingContext(cycle_number=0, start_time=datetime.now())
        
        # Dual logging setup for professional interface
        self._structured_logger = StructuredLogger(__name__ + ".structured")
        self._console_logger = StructuredLogger(__name__ + ".console")
        self._dual_logger = DualLoggingAdapter(
            structured_logger=self._structured_logger,
            console_logger=self._console_logger
        )
        self._console_logger_helper = ConsoleLogger(self._dual_logger)
        
        # Standard logger for system messages
        self._logger = StructuredLogger(__name__)
        
        self._running = False
        self._cycle_task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        """Start the trading cycle with visual excellence."""
        if self._running:
            return
        
        self._running = True
        
        # Startup message with visual formatting
        self._dual_logger.log_system_event(
            "trading_cycle_startup",
            "Trading Cycle starting with professional interface"
        )
        
        # Start the main cycle
        self._cycle_task = asyncio.create_task(self._run_cycle())
        
        try:
            await self._cycle_task
        except asyncio.CancelledError:
            self._logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Trading cycle stopped")
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} Trading cycle failed: {e}")
            raise
    
    async def stop(self) -> None:
        """Stop the trading cycle gracefully."""
        if not self._running:
            return
        
        self._running = False
        
        # Shutdown message
        self._dual_logger.log_system_event(
            "trading_cycle_shutdown",
            "Shutting down trading cycle"
        )
        
        if self._cycle_task and not self._cycle_task.done():
            self._cycle_task.cancel()
            try:
                await asyncio.wait_for(self._cycle_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._logger.warning("Trading cycle did not stop gracefully")
            except asyncio.CancelledError:
                pass  # Expected
        
        # Flush any pending logs
        self._dual_logger.flush()
    
    async def _run_cycle(self) -> None:
        """Trading cycle with professional visual interface."""
        while self._running and not self._state_machine.is_terminal():
            try:
                # Start new cycle with visual partitioning
                self._context.cycle_number += 1
                
                with LogContext(cycle=self._context.cycle_number):
                    # Cycle start with visual formatting
                    self._dual_logger.log_cycle_start(self._context.cycle_number)
                    
                    # Execute cycle steps - start with fetching market data
                    self._state_machine.transition_to(TradingState.FETCHING_MARKET_DATA, "Starting market data fetch")
                    await self._fetch_market_data()
                    
                    # Visual partition between activities
                    self._dual_logger.console.info("")
                    
                    if self._should_analyze_market():
                        self._state_machine.transition_to(TradingState.ANALYZING_MARKET, "Starting market analysis")
                        await self._analyze_markets()
                        
                        # Another visual partition
                        self._dual_logger.console.info("")
                        
                        if self._should_request_ai_decision():
                            self._state_machine.transition_to(TradingState.REQUESTING_AI_DECISION, "Market analysis complete, requesting AI decision")
                            await self._request_ai_decision()
                            await self._evaluate_and_execute()
                        else:
                            # Log when AI decision is skipped due to timing
                            time_since_last = datetime.now() - self._context.last_ai_decision if self._context.last_ai_decision else None
                            if time_since_last:
                                remaining_time = self._config.ai_decision_interval - time_since_last.total_seconds()
                                self._dual_logger.console.info(f"[AI Decision] Skipping AI call - {remaining_time:.0f} seconds remaining until next decision window")
                        
                        # Visual partition before position monitoring
                        self._dual_logger.console.info("")
                        
                    # State transition to MONITORING_POSITIONS handled by _evaluate_and_execute or error handlers
                    # Only transition if not already in MONITORING_POSITIONS state
                    if self._state_machine.current_state != TradingState.MONITORING_POSITIONS:
                        self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Starting position monitoring")
                    await self._monitor_positions()
                    
                    # Cycle completion
                    self._dual_logger.log_cycle_complete(self._context.cycle_number)
                    
                    # Reset error count on successful cycle
                    self._context.consecutive_errors = 0
                    
                    # Wait before next cycle
                    await self._wait_for_next_cycle()
                    
            except Exception as e:
                await self._handle_cycle_error(e)
    
    async def _fetch_market_data(self) -> None:
        """Market data fetch with professional formatting."""
        try:
            # Get trading pairs from settings
            pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
            
            # Logging - start
            self._dual_logger.console.info(
                f"{Colors.INFO}[Market Data]{Colors.RESET} Fetching latest prices..."
            )
            
            # Fetch market data for each pair
            market_data = {}
            for pair in pairs:
                try:
                    data = await self._exchange_service.get_market_data(pair)
                    if data:
                        # Store in repository
                        await self._market_data_repo.save(data)
                        market_data[str(pair)] = data
                except Exception as e:
                    self._logger.warning(f"Failed to fetch data for {pair}: {e}")
            
            if market_data:
                # Success logging with details
                self._dual_logger.log_market_data_fetch(list(market_data.keys()), True)
                
                # Show price summary
                for pair_str, data in market_data.items():
                    self._dual_logger.console.info(
                        f"  • {pair_str}: ${data.last.value:,.8f} "
                        f"(Spread: {data.calculate_spread_percentage().value:.3f}%)"
                    )
                
                # Market data fetched successfully - state transition handled by main cycle
            else:
                self._dual_logger.log_market_data_fetch([], False)
                self._state_machine.transition_to(TradingState.ERROR, "Market data fetch failed")
                
        except Exception as e:
            self._dual_logger.log_error("market_data_fetch", str(e), "market_data")
            self._state_machine.transition_to(TradingState.ERROR, f"Market data fetch error: {str(e)}")
            raise
    
    async def _analyze_markets(self) -> None:
        """Market analysis with clean visual display."""
        try:
            pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
            analysis_results = {}
            
            for pair in pairs:
                # Analysis start logging
                self._dual_logger.log_analysis_start(str(pair))
                
                request = MarketAnalysisRequest(
                    pair=pair,
                    timeframes=self._settings.trading.intervals
                )
                
                try:
                    result = await self._analyze_market.execute(request)
                    analysis_results[str(pair)] = result
                    
                    # Analysis completion logging
                    self._dual_logger.log_analysis_complete(
                        str(pair),
                        result.condition.value,
                        result.signal.value,
                        result.confidence
                    )
                    
                except Exception as e:
                    self._logger.error(f"Analysis failed for {pair}: {e}")
                    continue
            
            if analysis_results:
                # Store analysis results for AI decision
                self._context.market_analysis = analysis_results
                # State transition handled by main cycle
            else:
                # No significant signals - will skip AI decision step
                pass
                
        except Exception as e:
            self._dual_logger.log_error("market_analysis", str(e), "analysis")
            self._state_machine.transition_to(TradingState.ERROR, f"Market analysis error: {str(e)}")
    
    async def _request_ai_decision(self) -> None:
        """Sophisticated multi-stage AI decision request."""
        try:
            if not self._context.market_analysis:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No market analysis available, monitoring positions")
                return
            
            # Get portfolio status for AI context
            portfolio_status = await self._get_portfolio_status()
            
            # Use sophisticated multi-stage AI if available
            if self._multi_stage_ai and self._enhanced_data_service:
                # Get the primary trading pair for analysis
                primary_pair = TradingPair.from_symbol(self._settings.trading.pairs[0])
                
                # Perform intelligent multi-stage analysis
                ai_result = await self._multi_stage_ai.get_intelligent_trading_decision(
                    pair=primary_pair,
                    portfolio_status=portfolio_status,
                    force_deep_analysis=False
                )
                
                # Convert to standard decision format
                if ai_result.deep_analysis:
                    decision = {
                        'action': ai_result.deep_analysis.action,
                        'confidence': ai_result.deep_analysis.confidence,
                        'reasoning': ai_result.deep_analysis.reasoning,
                        'pair': str(primary_pair),
                        'strategy': ai_result.deep_analysis.strategy,
                        'risk_assessment': ai_result.deep_analysis.risk_assessment,
                        'position_sizing': ai_result.deep_analysis.position_sizing,
                        'entry_exit_levels': ai_result.deep_analysis.entry_exit_levels
                    }
                elif ai_result.quick_assessment and ai_result.quick_assessment.immediate_action:
                    immediate = ai_result.quick_assessment.immediate_action
                    decision = {
                        'action': immediate['action'],
                        'confidence': immediate.get('quick_confidence', ai_result.quick_assessment.confidence),
                        'reasoning': ai_result.quick_assessment.reasoning,
                        'pair': str(primary_pair),
                        'urgency': immediate.get('urgency', 'medium')
                    }
                else:
                    decision = {
                        'action': 'HOLD',
                        'confidence': ai_result.quick_assessment.confidence if ai_result.quick_assessment else 0.5,
                        'reasoning': ai_result.quick_assessment.reasoning if ai_result.quick_assessment else 'Quick assessment recommends holding',
                        'pair': str(primary_pair)
                    }
                
                # Store comprehensive AI result
                self._context.ai_analysis_result = ai_result
                
            else:
                # Fallback to legacy AI service
                decision = await self._ai_service.get_trading_decision(
                    market_analysis=self._context.market_analysis,
                    portfolio_status=portfolio_status,
                    trading_history=[]
                )
            
            # Store decision for evaluation and update timestamp
            self._context.ai_decision = decision
            self._context.last_ai_decision = datetime.now()  # CRITICAL: Update timestamp to prevent concurrent calls
            
            # Log AI decision for visibility
            action = decision.get('action', 'HOLD')
            confidence = decision.get('confidence', 0.0)
            reasoning = decision.get('reasoning', 'No reasoning provided')
            
            self._dual_logger.console.info(
                f"{Colors.SUCCESS}[AI Decision]{Colors.RESET} "
                f"Action: {action} | Confidence: {confidence:.1%}"
            )
            self._dual_logger.console.info(
                f"  • Target: {decision.get('pair', 'N/A')}"
            )
            self._dual_logger.console.info(
                f"  • Reasoning: {reasoning[:100]}{'...' if len(reasoning) > 100 else ''}"
            )
            
            # State transition to EVALUATING_DECISION handled by _evaluate_and_execute
            
        except Exception as e:
            # Log the actual error for investigation
            self._dual_logger.log_error("ai_decision", str(e), "ai_service")
            
            # Create a proper fallback decision instead of leaving None
            fallback_decision = {
                'action': 'HOLD',
                'confidence': 0.0,
                'reasoning': f"Failed to get AI decision: {str(e)}",
                'pair': self._settings.trading.pairs[0] if self._settings.trading.pairs else 'BTC/USD',
                'risk_assessment': 'high',
                'decision_id': f"fallback_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            }
            
            # Store fallback decision and update timestamp
            self._context.ai_decision = fallback_decision
            self._context.last_ai_decision = datetime.now()
            
            # Log fallback decision
            self._dual_logger.console.info(
                f"{Colors.WARNING}[HOLD]{Colors.RESET} Action: HOLD | Confidence: 0.0%"
            )
            self._dual_logger.console.info(
                f"  • Target: {fallback_decision['pair']}"
            )
            self._dual_logger.console.info(
                f"  • Reasoning: {fallback_decision['reasoning'][:100]}{'...' if len(fallback_decision['reasoning']) > 100 else ''}"
            )
            
            # Continue to evaluation rather than jumping to monitoring
            # This allows the system to properly evaluate the fallback decision
    
    async def _evaluate_and_execute(self) -> None:
        """Trade evaluation and execution."""
        try:
            # Transition to evaluation state
            self._state_machine.transition_to(TradingState.EVALUATING_DECISION, "Evaluating AI decision")
            
            if not self._context.ai_decision:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No AI decision available, monitoring positions")
                return
            
            decision = self._context.ai_decision
            action = decision.get('action', 'HOLD')
            confidence = decision.get('confidence', 0.0)
            
            # Check confidence threshold
            if confidence < self._settings.trading.confidence_threshold:
                self._dual_logger.console.info(
                    f"{Colors.WARNING}[Decision]{Colors.RESET} "
                    f"Confidence {confidence:.1%} below threshold {self._settings.trading.confidence_threshold:.1%} - HOLDING"
                )
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Confidence below threshold, monitoring positions")
                return
            
            # Execute trade if action is BUY or SELL
            if action in ['BUY', 'SELL']:
                await self._execute_trade(decision)
            
            self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Trade evaluation complete, monitoring positions")
            
        except Exception as e:
            self._dual_logger.log_error("trade_execution", str(e), "trading")
            self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, f"Trade execution error: {str(e)}, monitoring positions")
    
    async def _execute_trade(self, decision: Dict[str, Any]) -> None:
        """Trade execution with visual feedback."""
        try:
            action = decision.get('action')
            pair_str = decision.get('pair', self._settings.trading.pairs[0])
            quantity = decision.get('quantity')
            
            if not quantity:
                # Calculate position size based on portfolio
                portfolio_status = await self._get_portfolio_status()
                available_cash = float(portfolio_status.cash_balance.amount)
                position_value = available_cash * 0.1  # 10% position size
                
                # Get current price for quantity calculation
                pair = TradingPair.from_symbol(pair_str)
                market_data = await self._market_data_repo.get_latest(pair)
                if market_data:
                    price = float(market_data.last.value)
                    quantity = position_value / price
            
            # Convert quantity to float properly
            if hasattr(quantity, 'value'):
                # It's a Quantity object
                quantity_float = float(quantity.value)
            else:
                # It's already a number
                quantity_float = float(quantity) if quantity else 0.01
            
            # Create and execute trade command
            command = PlaceTradeCommand(
                pair=TradingPair.from_symbol(pair_str),
                side=OrderSide.BUY if action == 'BUY' else OrderSide.SELL,
                quantity=quantity_float,
                order_type='market',
                confidence=decision.get('confidence', 0.0),
                notes=decision.get('reasoning', '')  # Use 'notes' field for reasoning
            )
            
            result = await self._command_bus.execute(command)
            
            # Trade execution logging
            if result and hasattr(result, 'success') and result.success:
                self._dual_logger.log_trade_execution(
                    side=action,
                    pair=pair_str,
                    volume=quantity_float,
                    price=float(result.executed_price.value) if hasattr(result, 'executed_price') and result.executed_price else 0.0,
                    order_type='MARKET',
                    status='executed'
                )
            else:
                self._dual_logger.log_trade_execution(
                    side=action,
                    pair=pair_str,
                    volume=quantity_float,
                    price=0.0,
                    order_type='MARKET',
                    status='failed'
                )
                
        except Exception as e:
            self._dual_logger.log_error("trade_execution", str(e), "trading")
    
    async def _monitor_positions(self) -> None:
        """Position monitoring with visual display."""
        try:
            # Get portfolio status
            portfolio_status = await self._get_portfolio_status()
            
            if portfolio_status:
                # Portfolio logging
                self._dual_logger.log_portfolio_update(
                    total_value=float(portfolio_status.total_value.amount),
                    pnl=float(portfolio_status.total_unrealized_pnl.amount),
                    positions=len(portfolio_status.positions)
                )
                
                # Display detailed portfolio if there are positions
                if portfolio_status.positions:
                    self._display_portfolio(portfolio_status)
                    
                    # Call the position monitoring use case for alerts
                    from godzillabot.application.use_cases.monitor_positions import PositionMonitoringRequest
                    request = PositionMonitoringRequest(
                        assets=[pos.asset for pos in portfolio_status.positions]
                    )
                    alerts = await self._monitor_positions_use_case.execute(request)
                    
                    # Handle any alerts
                    for alert in alerts:
                        self._dual_logger.console.warning(f"Position Alert: {alert.message}")
            
            self._state_machine.transition_to(TradingState.IDLE, "Position monitoring complete, returning to idle")
            
        except Exception as e:
            self._dual_logger.log_error("position_monitoring", str(e), "monitoring")
            self._state_machine.transition_to(TradingState.IDLE, f"Position monitoring error: {str(e)}, returning to idle")
    
    def _display_portfolio(self, portfolio_status) -> None:
        """Display portfolio with professional formatting."""
        # Use the portfolio display formatting
        formatted_display = portfolio_status.format_for_display()
        
        # Display with visual partitioning
        self._dual_logger.console.info("")
        self._console_logger_helper.display_section_header("CURRENT PORTFOLIO")
        self._dual_logger.console.info(formatted_display)
        self._console_logger_helper.display_separator()
        self._dual_logger.console.info("")
    
    async def _get_portfolio_status(self):
        """Get portfolio status with accurate cost basis."""
        if self._portfolio_handler:
            from godzillabot.application.queries.portfolio_status import PortfolioQuery
            query = PortfolioQuery(
                include_closed_positions=False,
                base_currency="USD"
            )
            return await self._portfolio_handler.handle(query)
        else:
            # Fallback to regular portfolio status
            from godzillabot.application.queries.portfolio_status import PortfolioQuery
            query = PortfolioQuery(
                include_closed_positions=False,
                base_currency="USD"
            )
            return await self._query_bus.execute(query)
    
    async def _handle_cycle_error(self, error: Exception) -> None:
        """Error handling with visual feedback."""
        self._context.consecutive_errors += 1
        
        # Error logging
        self._dual_logger.log_error(
            error_type=type(error).__name__,
            message=str(error),
            service="trading_cycle"
        )
        
        if self._context.consecutive_errors >= self._config.max_consecutive_errors:
            self._dual_logger.log_system_event(
                "max_errors_reached",
                f"Maximum consecutive errors ({self._config.max_consecutive_errors}) reached. Entering cooldown."
            )
            
            await asyncio.sleep(self._config.error_cooldown_seconds)
            self._context.consecutive_errors = 0
        
        self._state_machine.transition_to(TradingState.IDLE, "Error handled, returning to idle")
    
    def _should_analyze_market(self) -> bool:
        """Check if market analysis should be performed."""
        if not self._context.last_market_analysis:
            return True
        
        time_since_analysis = datetime.now() - self._context.last_market_analysis
        return time_since_analysis.total_seconds() >= self._config.market_data_interval
    
    def _should_request_ai_decision(self) -> bool:
        """Check if AI decision should be requested."""
        if not self._context.last_ai_decision:
            return True
        
        time_since_decision = datetime.now() - self._context.last_ai_decision  
        return time_since_decision.total_seconds() >= self._config.ai_decision_interval
    
    async def _wait_for_next_cycle(self) -> None:
        """Wait before next cycle with appropriate interval."""
        # Use position monitoring interval as base (60 seconds)
        # This allows regular position monitoring while respecting AI decision intervals
        base_interval = self._config.position_monitoring_interval
        
        self._dual_logger.console.info(f"\n[Wait] Next cycle in {base_interval} seconds...")
        await asyncio.sleep(base_interval)