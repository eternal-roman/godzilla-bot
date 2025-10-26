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
from godzillabot.infrastructure.services.asset_discovery_service import AssetDiscoveryService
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
        multi_stage_ai: Optional[MultiStageAIOrchestrator] = None,
        asset_discovery_service: Optional[AssetDiscoveryService] = None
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
        self._asset_discovery_service = asset_discovery_service
        
        # Dual logging setup for professional interface
        self._structured_logger = StructuredLogger(__name__ + ".structured")
        self._console_logger = StructuredLogger(__name__ + ".console")
        self._dual_logger = DualLoggingAdapter(
            structured_logger=self._structured_logger,
            console_logger=self._console_logger
        )
        self._console_logger_helper = ConsoleLogger(self._dual_logger)
        
        # Initialize state machine with dual logger
        self._state_machine = TradingStateMachine(dual_logger=self._dual_logger)
        self._context = TradingContext(cycle_number=0, start_time=datetime.now())
        
        # Standard logger for system messages
        self._logger = StructuredLogger(__name__)
        
        self._running = False
        self._cycle_task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        """Start the trading cycle with visual excellence."""
        if self._running:
            return
        
        self._running = True
        
        # Trading cycle will start with proper cycle numbering in _run_cycle()
        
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
                    self._state_machine.transition_to(TradingState.FETCHING_MARKET_DATA, "Fetching market data")
                    await self._fetch_market_data()
                    
                    # Visual partition between activities
                    self._dual_logger.console.info("")
                    
                    if self._should_analyze_market():
                        self._state_machine.transition_to(TradingState.ANALYZING_MARKET, "Analyzing market")
                        await self._analyze_markets()
                        
                        # Visual partition
                        self._dual_logger.console.info("")
                        
                        # Always request AI decision after market analysis - this is the core of the trading cycle
                        self._state_machine.transition_to(TradingState.REQUESTING_AI_DECISION, "Requesting AI decision")
                        await self._request_ai_decision()
                        
                        # Wait for AI response and then evaluate/execute - cycle doesn't proceed until AI responds
                        await self._evaluate_and_execute()
                        
                        # Visual partition before position monitoring
                        self._dual_logger.console.info("")
                        
                    # State transition to MONITORING_POSITIONS handled by _evaluate_and_execute or error handlers
                    # Only transition if not already in MONITORING_POSITIONS state
                    if self._state_machine.current_state != TradingState.MONITORING_POSITIONS:
                        self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Monitoring positions")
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
        """Market data fetch with professional formatting and asset discovery."""
        try:
            # Discover new assets from portfolio before fetching market data
            await self._discover_new_assets()
            
            # Get trading pairs from settings (may have been updated by asset discovery)
            pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
            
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
                        f"  └─ {pair_str}: ${data.last.value:,.8f} "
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
    
    async def _discover_new_assets(self) -> None:
        """Discover new assets from portfolio and add them to trading pairs."""
        if not self._asset_discovery_service:
            return
        
        try:
            # Get portfolio status to discover assets
            portfolio_status = await self._get_portfolio_status()
            if not portfolio_status:
                return
            
            # Extract asset names from portfolio
            portfolio_assets = []
            for position in portfolio_status.positions:
                portfolio_assets.append(position.asset)
            
            # Add cash balance as an asset if it's not USD
            if portfolio_status.cash_balance.currency != "USD":
                portfolio_assets.append(portfolio_status.cash_balance.currency)
            
            # Discover and add new assets
            newly_added_pairs = await self._asset_discovery_service.discover_and_add_assets(
                portfolio_assets=portfolio_assets,
                base_currency="USD"
            )
            
            # Reload settings if new pairs were added
            if newly_added_pairs:
                from godzillabot.shared.config import ConfigLoader
                config_loader = ConfigLoader()
                self._settings = config_loader.load_from_file('config.json')
                
                self._dual_logger.console.info(
                    f"{Colors.SUCCESS}[Asset Discovery]{Colors.RESET} "
                    f"Added {len(newly_added_pairs)} new trading pairs: {', '.join(newly_added_pairs)}"
                )
                
        except Exception as e:
            self._logger.warning(f"Asset discovery failed: {e}")
            # Don't raise - asset discovery failure shouldn't stop trading cycle
    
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
        """Sophisticated multi-stage AI decision request for all configured trading pairs."""
        try:
            if not self._context.market_analysis:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No analysis, monitoring")
                return
            
            # Get portfolio status for AI context
            portfolio_status = await self._get_portfolio_status()
            
            # Initialize storage for all pair decisions
            all_decisions = {}
            
            # Use sophisticated multi-stage AI if available
            if self._multi_stage_ai and self._enhanced_data_service:
                # Process all configured trading pairs with retry logic
                for pair_symbol in self._settings.trading.pairs:
                    try:
                        trading_pair = TradingPair.from_symbol(pair_symbol)
                        ai_result = None
                        max_retries = 3
                        retry_delay = 2.0  # seconds
                        
                        for attempt in range(max_retries):
                            try:
                                self._logger.info(f"Requesting AI decision for {pair_symbol} (attempt {attempt + 1}/{max_retries})")
                                
                                # Perform intelligent multi-stage analysis for this pair with timeout
                                ai_result = await asyncio.wait_for(
                                    self._multi_stage_ai.get_intelligent_trading_decision(
                                        pair=trading_pair,
                                        portfolio_status=portfolio_status,
                                        force_deep_analysis=False
                                    ),
                                    timeout=30.0  # 30 seconds max per request
                                )
                                
                                # Validate the result
                                if ai_result and (ai_result.deep_analysis or ai_result.quick_assessment):
                                    self._logger.info(f"Successfully received AI decision for {pair_symbol}")
                                    break
                                else:
                                    raise ValueError("AI returned None or invalid result")
                                    
                            except asyncio.TimeoutError:
                                error_msg = f"AI decision request timed out for {pair_symbol}"
                                self._logger.warning(f"{error_msg} (attempt {attempt + 1}/{max_retries})")
                                
                                if attempt < max_retries - 1:
                                    self._logger.info(f"Retrying AI decision for {pair_symbol} in {retry_delay}s...")
                                    await asyncio.sleep(retry_delay)
                                    retry_delay *= 1.5  # Exponential backoff
                                else:
                                    self._logger.error(f"All AI decision attempts timed out for {pair_symbol}")
                                    raise asyncio.TimeoutError(error_msg)
                                    
                            except Exception as pair_error:
                                self._logger.warning(f"AI decision attempt {attempt + 1} failed for {pair_symbol}: {pair_error}")
                                
                                if attempt < max_retries - 1:
                                    self._logger.info(f"Retrying AI decision for {pair_symbol} in {retry_delay}s...")
                                    await asyncio.sleep(retry_delay)
                                    retry_delay *= 1.5  # Exponential backoff
                                else:
                                    self._logger.error(f"All AI decision attempts failed for {pair_symbol}")
                                    raise pair_error
                        
                        # Convert to standard decision format
                        if ai_result and ai_result.deep_analysis and hasattr(ai_result.deep_analysis, 'confidence'):
                            deep_analysis = ai_result.deep_analysis
                            decision = {
                                'action': getattr(deep_analysis, 'action', 'HOLD'),
                                'confidence': getattr(deep_analysis, 'confidence', 0.5),
                                'reasoning': getattr(deep_analysis, 'reasoning', 'Deep analysis completed'),
                                'pair': str(trading_pair),
                                'strategy': getattr(deep_analysis, 'strategy', 'unknown'),
                                'risk_assessment': getattr(deep_analysis, 'risk_assessment', 'medium'),
                                'position_sizing': getattr(deep_analysis, 'position_sizing', 'standard'),
                                'entry_exit_levels': getattr(deep_analysis, 'entry_exit_levels', {})
                            }
                        elif ai_result and ai_result.quick_assessment and ai_result.quick_assessment.immediate_action and hasattr(ai_result.quick_assessment, 'confidence'):
                            immediate = ai_result.quick_assessment.immediate_action
                            decision = {
                                'action': immediate.get('action', 'HOLD'),
                                'confidence': immediate.get('quick_confidence', ai_result.quick_assessment.confidence if ai_result.quick_assessment else 0.5),
                                'reasoning': ai_result.quick_assessment.reasoning if ai_result.quick_assessment else 'Quick assessment completed',
                                'pair': str(trading_pair),
                                'urgency': immediate.get('urgency', 'medium')
                            }
                        else:
                            # This should not happen with retry logic, but keeping as safety
                            raise ValueError("AI analysis returned invalid result after retries")
                        
                        # Store decision for this pair
                        all_decisions[pair_symbol] = {
                            'decision': decision,
                            'ai_result': ai_result
                        }
                        
                    except Exception as pair_error:
                        # If all retries failed for this pair, skip it and continue with others
                        self._logger.error(f"Failed to get AI decision for {pair_symbol} after all retries: {pair_error}")
                        self._logger.info(f"Skipping {pair_symbol} and continuing with other pairs...")
                        continue
                
                # Check if we have any successful decisions
                if not all_decisions:
                    self._logger.error("No AI decisions were successfully obtained for any trading pairs")
                    self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "AI analysis failed for all pairs")
                    return
                
                # Store all decisions and select primary for execution
                self._context.ai_decision = all_decisions
                
                # Store the first successful analysis result for compatibility
                for pair_data in all_decisions.values():
                    if pair_data['ai_result'] is not None:
                        self._context.ai_analysis_result = pair_data['ai_result']
                        break
                
            else:
                # Fallback to legacy AI service - process all pairs
                all_decisions = {}
                for pair_symbol in self._settings.trading.pairs:
                    try:
                        decision = await self._ai_service.get_trading_decision(
                            market_analysis=self._context.market_analysis,
                            portfolio_status=portfolio_status,
                            trading_history=[]
                        )
                        # Ensure pair is set correctly
                        if decision:
                            decision['pair'] = pair_symbol
                        all_decisions[pair_symbol] = {'decision': decision, 'ai_result': None}
                    except Exception as pair_error:
                        self._logger.error(f"Legacy AI service failed for {pair_symbol}: {pair_error}")
                        all_decisions[pair_symbol] = {
                            'decision': {
                                'action': 'HOLD',
                                'confidence': 0.0,
                                'reasoning': f"Legacy AI failed for {pair_symbol}: {str(pair_error)}",
                                'pair': pair_symbol
                            },
                            'ai_result': None
                        }
                
                # Store all decisions
                self._context.ai_decision = all_decisions
            
            # Update timestamp CRITICAL: Prevent concurrent calls
            self._context.last_ai_decision = datetime.now()
            
            # Log AI decisions for all pairs with improved formatting
            self._log_multi_pair_ai_decisions(all_decisions)
            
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
                f"  └─ Target: {fallback_decision['pair']}"
            )
            # Show full reasoning without truncation
            self._display_full_reasoning(fallback_decision['reasoning'])
            
            # Continue to evaluation rather than jumping to monitoring
            # This allows the system to properly evaluate the fallback decision
    
    def _log_multi_pair_ai_decisions(self, all_decisions: Dict[str, Dict[str, Any]]) -> None:
        """Log AI decisions for all trading pairs with improved formatting."""
        
        for pair_symbol, pair_data in all_decisions.items():
            decision = pair_data.get('decision', {})
            action = decision.get('action', 'HOLD')
            confidence = decision.get('confidence', 0.0)
            reasoning = decision.get('reasoning', 'No reasoning provided')
            
            # Get action color
            action_color = Colors.SUCCESS if action == 'BUY' else Colors.ERROR if action == 'SELL' else Colors.WARNING
            
            # Main decision line
            self._dual_logger.console.info(
                f"{action_color}[{action}]{Colors.RESET} Action: {action} | Confidence: {confidence:.1%}"
            )
            self._dual_logger.console.info(f"  └─ Target: {pair_symbol}")
            
            # Full reasoning without truncation, with proper formatting
            self._display_full_reasoning(reasoning)
            
            # Add visual separation between pairs
            if list(all_decisions.keys()).index(pair_symbol) < len(all_decisions) - 1:
                self._dual_logger.console.info("")
    
    def _display_full_reasoning(self, reasoning: str) -> None:
        """Display AI reasoning with clean formatting and proper angle brackets."""
        if not reasoning or reasoning is None:
            self._dual_logger.console.info("  └─ Reasoning: No reasoning provided")
            return
        
        # Clean up the reasoning text
        reasoning = str(reasoning).strip()
        
        # Split by sentences (period, exclamation, question mark followed by space)
        import re
        sentences = re.split(r'[.!?]\s+', reasoning)
        
        # Filter out empty sentences and clean them
        clean_sentences = [s.strip() for s in sentences if s.strip()]
        
        if not clean_sentences:
            self._dual_logger.console.info("  └─ Reasoning: No reasoning provided")
            return
        
        # Display first sentence as main reasoning
        first_sentence = clean_sentences[0]
        if not first_sentence.endswith(('.', '!', '?')):
            first_sentence += '.'
        self._dual_logger.console.info(f"  └─ Reasoning: {first_sentence}")
        
        # Display additional sentences with angle brackets (up to 2 more for readability)
        for i, sentence in enumerate(clean_sentences[1:3], 1):
            if not sentence.endswith(('.', '!', '?')):
                sentence += '.'
            self._dual_logger.console.info(f"    └─ {sentence}")
        
        # If there are more sentences, show a summary
        if len(clean_sentences) > 3:
            remaining = len(clean_sentences) - 3
            self._dual_logger.console.info(f"    └─ (Analysis continues with {remaining} additional points...)")
    
    async def _evaluate_and_execute(self) -> None:
        """Trade evaluation and execution for all trading pairs."""
        try:
            # Transition to evaluation state
            self._state_machine.transition_to(TradingState.EVALUATING_DECISION, "Evaluating decisions")
            
            if not self._context.ai_decision:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No decisions, monitoring")
                return
            
            # Handle both new multi-pair format and legacy single decision format
            if isinstance(self._context.ai_decision, dict) and any(
                isinstance(v, dict) and 'decision' in v for v in self._context.ai_decision.values()
            ):
                # New multi-pair format
                all_decisions = self._context.ai_decision
                executed_any = False
                
                for pair_symbol, pair_data in all_decisions.items():
                    decision = pair_data.get('decision', {})
                    action = decision.get('action', 'HOLD')
                    confidence = decision.get('confidence', 0.0)
                    
                    # Check confidence threshold for this pair
                    if confidence < self._settings.trading.confidence_threshold:
                        self._dual_logger.console.info(
                            f"{Colors.WARNING}[Decision]{Colors.RESET} "
                            f"{pair_symbol}: Confidence {confidence:.1%} below threshold {self._settings.trading.confidence_threshold:.1%} - HOLDING"
                        )
                        continue
                    
                    # Execute trade if action is BUY or SELL
                    if action in ['BUY', 'SELL']:
                        try:
                            await self._execute_trade(decision)
                            executed_any = True
                        except Exception as trade_error:
                            self._logger.error(f"Failed to execute trade for {pair_symbol}: {trade_error}")
                            continue
                
                status_msg = "Trade evaluations complete" if executed_any else "All pairs held, monitoring positions"
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, status_msg)
                
            else:
                # Legacy single decision format (fallback)
                decision = self._context.ai_decision
                action = decision.get('action', 'HOLD')
                confidence = decision.get('confidence', 0.0)
                
                # Check confidence threshold
                if confidence < self._settings.trading.confidence_threshold:
                    self._dual_logger.console.info(
                        f"{Colors.WARNING}[Decision]{Colors.RESET} "
                        f"Confidence {confidence:.1%} below threshold {self._settings.trading.confidence_threshold:.1%} - HOLDING"
                    )
                    self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Low confidence, monitoring")
                    return
                
                # Execute trade if action is BUY or SELL
                if action in ['BUY', 'SELL']:
                    await self._execute_trade(decision)
                
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Evaluation complete")
            
        except Exception as e:
            self._dual_logger.log_error("trade_execution", str(e), "trading")
            self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, f"Execution error: {str(e)}")
    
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
                    request = PositionMonitoringRequest()
                    alerts = await self._monitor_positions_use_case.execute(request)
                    
                    # Handle any alerts
                    for alert in alerts:
                        self._dual_logger.console.warning(f"Position Alert: {alert.message}")
            
            self._state_machine.transition_to(TradingState.IDLE, "Monitoring complete")
            
        except Exception as e:
            self._dual_logger.log_error("position_monitoring", str(e), "monitoring")
            self._state_machine.transition_to(TradingState.IDLE, f"Monitoring error: {str(e)}")
    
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
        
        self._state_machine.transition_to(TradingState.IDLE, "Error handled")
    
    def _should_analyze_market(self) -> bool:
        """Check if market analysis should be performed."""
        if not self._context.last_market_analysis:
            return True
        
        time_since_analysis = datetime.now() - self._context.last_market_analysis
        return time_since_analysis.total_seconds() >= self._config.market_data_interval
    
    def _should_request_ai_decision(self) -> bool:
        """AI decisions should happen every cycle after market analysis."""
        return True  # Always request AI decision on every cycle with fresh market data
    
    async def _wait_for_next_cycle(self) -> None:
        """Wait before next cycle with appropriate interval."""
        # Use position monitoring interval as base (60 seconds)
        # Each cycle includes: market data → market analysis → AI decision → execution → position monitoring
        base_interval = self._config.position_monitoring_interval
        
        # Use proper cycle logging with consistent formatting
        self._dual_logger.log_cycle_wait(self._context.cycle_number, base_interval)
        await asyncio.sleep(base_interval)