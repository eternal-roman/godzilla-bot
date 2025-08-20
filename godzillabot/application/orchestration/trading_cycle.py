"""Trading cycle orchestrator implementation."""

import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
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
from godzillabot.application.use_cases.monitor_positions import (
    MonitorPositionsUseCase,
    PositionMonitoringRequest
)
from godzillabot.application.commands.place_trade import PlaceTradeCommand
from godzillabot.application.commands.close_position import ClosePositionCommand
from godzillabot.application.commands.base import CommandBus
from godzillabot.application.queries.portfolio_status import GetPortfolioStatusQuery
from godzillabot.application.queries.base import QueryBus
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.infrastructure.logging import StructuredLogger, LogContext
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
    last_analysis: Optional[Dict[str, MarketAnalysisResult]] = None
    consecutive_errors: int = 0
    ai_decision_pending: bool = False


class AIService:
    """Interface for AI service."""
    
    async def get_trading_decision(
        self,
        market_analysis: Dict[str, MarketAnalysisResult],
        portfolio_status: Any
    ) -> Dict[str, Any]:
        """Get trading decision from AI."""
        raise NotImplementedError


class ExchangeService:
    """Interface for exchange service."""
    
    async def get_market_data(self, pair: TradingPair) -> Dict[str, Any]:
        """Get market data for a trading pair."""
        raise NotImplementedError
    
    async def get_balance(self, currency: str = None) -> Dict[str, float]:
        """Get account balance."""
        raise NotImplementedError


class TradingCycleOrchestrator:
    """Orchestrates the trading cycle workflow."""
    
    def __init__(
        self,
        settings: Settings,
        analyze_market_use_case: AnalyzeMarketUseCase,
        monitor_positions_use_case: MonitorPositionsUseCase,
        command_bus: CommandBus,
        query_bus: QueryBus,
        event_bus: AsyncEventBus,
        ai_service: AIService,
        exchange_service: ExchangeService,
        market_data_repo,  # Add market data repository
        config: Optional[TradingCycleConfig] = None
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
            market_data_repo: Market data repository for persistence
            config: Trading cycle configuration
        """
        self._settings = settings
        self._analyze_market = analyze_market_use_case
        self._monitor_positions = monitor_positions_use_case
        self._command_bus = command_bus
        self._query_bus = query_bus
        self._event_bus = event_bus
        self._ai_service = ai_service
        self._exchange_service = exchange_service
        self._market_data_repo = market_data_repo
        self._config = config or TradingCycleConfig()
        
        self._state_machine = TradingStateMachine()
        self._context = TradingContext(cycle_number=0, start_time=datetime.now())
        self._logger = StructuredLogger(__name__)
        
        self._running = False
        self._cycle_task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        """Start the trading cycle."""
        if self._running:
            self._logger.warning("Trading cycle already running")
            return
        
        self._running = True
        self._logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Starting trading cycle orchestrator")
        
        # Start the main cycle
        self._cycle_task = asyncio.create_task(self._run_cycle())
    
    async def stop(self) -> None:
        """Stop the trading cycle immediately."""
        if not self._running:
            return
        
        self._logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Stopping trading cycle orchestrator")
        self._running = False
        
        # Transition to shutdown
        self._state_machine.transition_to(
            TradingState.SHUTDOWN,
            reason="Stop requested"
        )
        
        # Cancel cycle task immediately to prevent hanging
        if self._cycle_task and not self._cycle_task.done():
            self._cycle_task.cancel()
            try:
                await asyncio.wait_for(self._cycle_task, timeout=1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass  # Expected
    
    async def _run_cycle(self) -> None:
        """Main trading cycle loop."""
        while self._running and not self._state_machine.is_terminal():
            try:
                # Start new cycle
                self._context.cycle_number += 1
                
                with LogContext(cycle=self._context.cycle_number):
                    self._logger.info(
                        f"\n{Colors.INFO}[Cycle {self._context.cycle_number}]{Colors.RESET} Starting trading cycle"
                    )
                    
                    # Execute cycle steps
                    await self._fetch_market_data()
                    
                    if self._should_analyze_market():
                        await self._analyze_markets()
                        
                        # Handle subsequent steps based on current state
                        if self._state_machine.current_state == TradingState.REQUESTING_AI_DECISION:
                            await self._request_ai_decision()
                            await self._evaluate_and_execute()
                        elif self._state_machine.current_state == TradingState.MONITORING_POSITIONS:
                            await self._monitor_positions()
                    else:
                        # If no analysis needed, just monitor positions
                        await self._monitor_positions()
                    
                    # Reset error count on successful cycle
                    self._context.consecutive_errors = 0
                    
                    # Wait before next cycle
                    await self._wait_for_next_cycle()
                    
            except Exception as e:
                await self._handle_cycle_error(e)
    
    async def _fetch_market_data(self) -> None:
        """Fetch latest market data."""
        if not self._state_machine.transition_to(
            TradingState.FETCHING_MARKET_DATA,
            reason="Time to fetch market data"
        ):
            return
        
        try:
            self._logger.info(f"{Colors.INFO}[Market Data]{Colors.RESET} Fetching latest prices...")
            
            # Fetch data for all configured pairs
            for pair_str in self._settings.trading.pairs:
                pair = TradingPair.from_string(pair_str)
                market_data = await self._exchange_service.get_market_data(pair)
                # Save market data to repository so analysis can access it
                await self._market_data_repo.save(market_data)
            
            self._context.last_market_fetch = datetime.now()
            
            # Don't transition to IDLE here - let analysis happen next
            self._state_machine.transition_to(
                TradingState.ANALYZING_MARKET,
                reason="Market data fetched, starting analysis"
            )
            
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} Failed to fetch market data: {e}")
            self._state_machine.transition_to(
                TradingState.ERROR,
                reason=f"Market data fetch failed: {e}"
            )
            raise
    
    def _should_analyze_market(self) -> bool:
        """Check if market analysis is due."""
        if not self._context.last_market_fetch:
            return False
        
        time_since_fetch = (datetime.now() - self._context.last_market_fetch).seconds
        return time_since_fetch < 30  # Analyze shortly after fetching
    
    async def _analyze_markets(self) -> None:
        """Analyze markets for all trading pairs."""
        # Only transition if not already in ANALYZING_MARKET state
        if self._state_machine.current_state != TradingState.ANALYZING_MARKET:
            if not self._state_machine.transition_to(
                TradingState.ANALYZING_MARKET,
                reason="Analyzing market conditions"
            ):
                return
        
        try:
            self._logger.info(f"{Colors.INFO}[Analysis]{Colors.RESET} Analyzing market conditions...")
            
            analyses = {}
            for pair_str in self._settings.trading.pairs:
                pair = TradingPair.from_string(pair_str)
                
                request = MarketAnalysisRequest(
                    pair=pair,
                    timeframes=self._settings.trading.intervals
                )
                
                result = await self._analyze_market.execute(request)
                analyses[pair_str] = result
                
                # Log summary
                self._logger.info(
                    f"  • {pair}: {result.condition.value} | "
                    f"Signal: {result.signal.value} | "
                    f"Confidence: {result.confidence:.1%}"
                )
            
            self._context.last_analysis = analyses
            
            # Check if AI decision is needed
            if self._should_request_ai_decision():
                self._state_machine.transition_to(
                    TradingState.REQUESTING_AI_DECISION,
                    reason="Market analysis completed, requesting AI decision"
                )
            else:
                self._state_machine.transition_to(
                    TradingState.MONITORING_POSITIONS,
                    reason="Market analysis completed, proceeding to monitoring"
                )
            
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} Market analysis failed: {e}")
            self._state_machine.transition_to(
                TradingState.ERROR,
                reason=f"Analysis failed: {e}"
            )
            raise
    
    def _should_request_ai_decision(self) -> bool:
        """Check if AI decision is due."""
        if not self._context.last_analysis:
            return False
        
        if self._context.ai_decision_pending:
            return False
        
        if not self._context.last_ai_decision:
            return True
        
        time_since_decision = (datetime.now() - self._context.last_ai_decision).seconds
        return time_since_decision >= self._config.ai_decision_interval
    
    async def _request_ai_decision(self) -> None:
        """Request trading decision from AI."""
        # Verify we're in the correct state (should already be set by caller)
        if self._state_machine.current_state != TradingState.REQUESTING_AI_DECISION:
            self._logger.warning(f"AI decision requested from incorrect state: {self._state_machine.current_state}")
            if not self._state_machine.transition_to(
                TradingState.REQUESTING_AI_DECISION,
                reason="Correcting state for AI decision"
            ):
                return
        
        try:
            self._logger.info(f"{Colors.INFO}[AI Decision]{Colors.RESET} Requesting trading decision...")
            
            # Get current portfolio status
            portfolio_query = GetPortfolioStatusQuery()
            portfolio_status = await self._query_bus.execute(portfolio_query)
            
            # Request AI decision
            self._context.ai_decision_pending = True
            ai_decision = await self._ai_service.get_trading_decision(
                self._context.last_analysis,
                portfolio_status
            )
            
            self._context.last_ai_decision = datetime.now()
            
            # Store decision in context
            self._context.ai_decision = ai_decision
            
            self._logger.info(
                f"{Colors.SUCCESS}[AI Decision]{Colors.RESET} Received: "
                f"{ai_decision.get('action', 'HOLD')} "
                f"(Confidence: {ai_decision.get('confidence', 0):.1%})"
            )
            
            self._state_machine.transition_to(
                TradingState.EVALUATING_DECISION,
                reason="AI decision received"
            )
            
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} AI decision request failed: {e}")
            self._context.ai_decision_pending = False
            self._state_machine.transition_to(
                TradingState.ERROR,
                reason=f"AI decision failed: {e}"
            )
            raise
    
    async def _evaluate_and_execute(self) -> None:
        """Evaluate AI decision and execute if appropriate."""
        if self._state_machine.current_state != TradingState.EVALUATING_DECISION:
            return
        
        try:
            ai_decision = getattr(self._context, 'ai_decision', None)
            if not ai_decision:
                self._logger.warning("No AI decision to evaluate")
                self._state_machine.transition_to(TradingState.IDLE, reason="No decision")
                return
            
            action = ai_decision.get('action', 'HOLD')
            confidence = ai_decision.get('confidence', 0)
            pair_str = ai_decision.get('pair')
            
            # Check confidence threshold
            if confidence < self._settings.trading.confidence_threshold:
                self._logger.info(
                    f"{Colors.WARNING}[Skip]{Colors.RESET} Confidence below threshold: "
                    f"{confidence:.1%} < {self._settings.trading.confidence_threshold:.1%}"
                )
                self._state_machine.transition_to(
                    TradingState.IDLE,
                    reason="Confidence below threshold"
                )
                return
            
            # Execute trade if action is BUY or SELL
            if action in ['BUY', 'SELL'] and pair_str:
                self._state_machine.transition_to(
                    TradingState.EXECUTING_TRADE,
                    reason=f"Executing {action} trade"
                )
                
                pair = TradingPair.from_string(pair_str)
                analysis = self._context.last_analysis.get(pair_str)
                
                if analysis:
                    command = PlaceTradeCommand(
                        pair=pair,
                        side=OrderSide.BUY if action == 'BUY' else OrderSide.SELL,
                        quantity=ai_decision.get('quantity'),
                        order_type=ai_decision.get('order_type', 'MARKET'),
                        limit_price=analysis.suggested_entry,
                        stop_loss=analysis.suggested_stop_loss,
                        take_profit=analysis.suggested_take_profit,
                        confidence=confidence,
                        strategy_id="ai_strategy",
                        notes=ai_decision.get('reasoning', '')
                    )
                    
                    result = await self._command_bus.execute(command)
                    
                    if result.status.value == "SUCCESS":
                        self._logger.success(
                            f"{Colors.SUCCESS}[Trade Executed]{Colors.RESET} "
                            f"{action} {pair} @ {result.executed_price}"
                        )
                    else:
                        self._logger.warning(
                            f"{Colors.WARNING}[Trade Failed]{Colors.RESET} {result.message}"
                        )
            
            self._context.ai_decision_pending = False
            self._state_machine.transition_to(
                TradingState.IDLE,
                reason="Decision evaluation complete"
            )
            
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} Trade execution failed: {e}")
            self._context.ai_decision_pending = False
            self._state_machine.transition_to(
                TradingState.ERROR,
                reason=f"Execution failed: {e}"
            )
            raise
    
    async def _monitor_positions(self) -> None:
        """Monitor open positions."""
        # Only transition if not already in MONITORING_POSITIONS state
        if self._state_machine.current_state != TradingState.MONITORING_POSITIONS:
            if not self._state_machine.transition_to(
                TradingState.MONITORING_POSITIONS,
                reason="Monitoring positions"
            ):
                return
        
        try:
            request = PositionMonitoringRequest()
            alerts = await self._monitor_positions.execute(request)
            
            # Handle critical alerts
            for alert in alerts:
                if alert.alert_type == "STOP_LOSS_APPROACHING":
                    self._logger.warning(
                        f"{Colors.WARNING}[Alert]{Colors.RESET} "
                        f"Stop loss approaching for {alert.asset}: {alert.message}"
                    )
                elif alert.alert_type == "PROFIT_TARGET_REACHED":
                    self._logger.success(
                        f"{Colors.SUCCESS}[Alert]{Colors.RESET} "
                        f"Profit target reached for {alert.asset}: {alert.message}"
                    )
                    
                    # Consider closing position
                    if alert.recommended_action == "CLOSE":
                        command = ClosePositionCommand(
                            asset=alert.asset,
                            reason="profit_target_reached"
                        )
                        await self._command_bus.execute(command)
            
            self._state_machine.transition_to(
                TradingState.IDLE,
                reason="Position monitoring complete"
            )
            
        except Exception as e:
            self._logger.error(f"{Colors.ERROR}[Error]{Colors.RESET} Position monitoring failed: {e}")
            self._state_machine.transition_to(
                TradingState.ERROR,
                reason=f"Monitoring failed: {e}"
            )
            raise
    
    async def _handle_cycle_error(self, error: Exception) -> None:
        """Handle errors during cycle execution."""
        self._context.consecutive_errors += 1
        
        if self._context.consecutive_errors >= self._config.max_consecutive_errors:
            self._logger.error(
                f"{Colors.ERROR}[Critical]{Colors.RESET} "
                f"Max consecutive errors reached ({self._config.max_consecutive_errors}). "
                "Shutting down..."
            )
            self._running = False
            self._state_machine.transition_to(
                TradingState.SHUTDOWN,
                reason="Max errors exceeded"
            )
        else:
            # Use shorter cooldown in dry-run mode
            cooldown = 10 if self._settings.trading.mode == "dry_run" else self._config.error_cooldown_seconds
            
            self._logger.warning(
                f"{Colors.WARNING}[Error Recovery]{Colors.RESET} "
                f"Error {self._context.consecutive_errors}/{self._config.max_consecutive_errors}. "
                f"Waiting {cooldown}s before retry..."
            )
            
            # Reset to idle and wait (use shorter cooldown to prevent hanging)
            self._state_machine.transition_to(
                TradingState.IDLE,
                reason="Error recovery - ready for next cycle"
            )
            
            self._logger.info(f"{Colors.INFO}[Wait]{Colors.RESET} Pausing {cooldown}s for error recovery...")
            await asyncio.sleep(cooldown)
            self._logger.info(f"{Colors.SUCCESS}[Recovery]{Colors.RESET} Error recovery complete, resuming trading cycle")
    
    async def _wait_for_next_cycle(self) -> None:
        """Wait for next cycle based on intervals."""
        # Determine wait time
        wait_time = self._config.position_monitoring_interval
        
        # Check if market data fetch is due sooner
        if self._context.last_market_fetch:
            time_since_fetch = (datetime.now() - self._context.last_market_fetch).seconds
            time_until_fetch = max(0, self._config.market_data_interval - time_since_fetch)
            wait_time = min(wait_time, time_until_fetch)
        
        if wait_time > 0:
            self._logger.info(
                f"{Colors.INFO}[Cycle Complete]{Colors.RESET} "
                f"Waiting {wait_time}s until next cycle (State: IDLE = Ready for next action)..."
            )
            await asyncio.sleep(wait_time)