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
# AI dependencies removed - using Turtle Trading signals directly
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
    market_data_interval: int = 3600  # 1 hour - check market data hourly
    signal_evaluation_interval: int = 3600  # 1 hour - evaluate Turtle Trading signals hourly
    position_monitoring_interval: int = 300  # 5 minutes - check positions frequently
    max_consecutive_errors: int = 5
    error_cooldown_seconds: int = 300  # 5 minutes


@dataclass
class TradingContext:
    """Context for current trading cycle."""
    cycle_number: int
    start_time: datetime
    last_market_fetch: Optional[datetime] = None
    last_signal_evaluation: Optional[datetime] = None
    last_market_analysis: Optional[datetime] = None
    market_analysis: Optional[Dict[str, MarketAnalysisResult]] = None
    trading_signals: Optional[Dict[str, Any]] = None  # Turtle Trading signals
    consecutive_errors: int = 0


class TradingCycleOrchestrator:
    """Trading cycle orchestrator with console interface and dual logging."""
    
    def __init__(
        self,
        settings: Settings,
        analyze_market_use_case: AnalyzeMarketUseCase,
        monitor_positions_use_case: MonitorPositionsUseCase,
        command_bus: CommandBus,
        query_bus: QueryBus,
        event_bus: AsyncEventBus,
        exchange_service,  # Exchange service for market data  
        market_data_repo,  # Market data repository
        portfolio_handler: Optional[PortfolioHandler] = None,
        config: Optional[TradingCycleConfig] = None,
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
        self._exchange_service = exchange_service
        self._market_data_repo = market_data_repo
        self._portfolio_handler = portfolio_handler
        self._config = config or TradingCycleConfig()
        self._asset_discovery_service = asset_discovery_service
        
        # Dual logging setup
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
        """Trading cycle with visual interface."""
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
                        
                        # Evaluate Turtle Trading signals from market analysis
                        self._state_machine.transition_to(TradingState.EVALUATING_SIGNALS, "Evaluating Turtle Trading signals")
                        await self._evaluate_turtle_signals()
                        
                        # Execute trades based on Turtle Trading signals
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
        """Market data fetch with formatting and asset discovery.
        
        Fetches both current ticker data and OHLCV historical candles for 4h and 1d timeframes.
        """
        try:
            # Discover new assets from portfolio before fetching market data
            await self._discover_new_assets()
            
            # Get trading pairs from settings (may have been updated by asset discovery)
            pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
            
            # Fetch market data for each pair
            market_data = {}
            for pair in pairs:
                try:
                    # Fetch current ticker data
                    data = await self._exchange_service.get_market_data(pair)
                    if data:
                        # Store in repository
                        await self._market_data_repo.save(data)
                        market_data[str(pair)] = data
                    
                    # Proactively fetch OHLCV data for 4h and 1d timeframes
                    # This ensures we have historical candles for Donchian Channels
                    await self._fetch_ohlcv_data(pair, ['4h', '1d'])
                    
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
    
    async def _fetch_ohlcv_data(self, pair: TradingPair, timeframes: List[str]) -> None:
        """Fetch OHLCV candlestick data for specified timeframes.
        
        Args:
            pair: Trading pair to fetch data for
            timeframes: List of timeframes (e.g., ['4h', '1d'])
        """
        try:
            symbol = f"{pair.base}/{pair.quote}"
            
            for timeframe in timeframes:
                try:
                    # Fetch OHLCV data from exchange
                    if hasattr(self._exchange_service, 'fetch_ohlcv'):
                        raw_ohlcv = await self._exchange_service.fetch_ohlcv(
                            symbol,
                            timeframe,
                            limit=400  # Fetch enough for 55-day periods (330 candles for 4h, 55 for 1d)
                        )
                    elif hasattr(self._exchange_service, '_exchange'):
                        ccxt_exchange = self._exchange_service._exchange
                        if ccxt_exchange:
                            raw_ohlcv = await ccxt_exchange.fetch_ohlcv(
                                symbol,
                                timeframe,
                                limit=400
                            )
                        else:
                            continue
                    else:
                        continue
                    
                    if raw_ohlcv:
                        # Convert to our format
                        ohlcv_data = []
                        for candle in raw_ohlcv:
                            ohlcv_data.append({
                                'timestamp': datetime.fromtimestamp(candle[0] / 1000),
                                'open': float(candle[1]),
                                'high': float(candle[2]),
                                'low': float(candle[3]),
                                'close': float(candle[4]),
                                'volume': float(candle[5])
                            })
                        
                        # Save to database
                        await self._market_data_repo.save_ohlcv(pair, timeframe, ohlcv_data)
                        self._logger.debug(
                            f"[OHLCV] Saved {len(ohlcv_data)} {timeframe} candles for {pair}"
                        )
                        
                except Exception as e:
                    self._logger.warning(f"Failed to fetch {timeframe} OHLCV for {pair}: {e}")
                    # Continue with other timeframes
                    continue
                    
        except Exception as e:
            self._logger.warning(f"Error fetching OHLCV data for {pair}: {e}")
            # Don't raise - OHLCV fetch failure shouldn't stop trading cycle
    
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
                    
                except ValueError as e:
                    # Donchian Channel calculation errors - log and continue
                    self._logger.warning(f"Analysis failed for {pair} (insufficient data?): {e}")
                    # Continue with other pairs - don't fail entire cycle
                    continue
                except Exception as e:
                    self._logger.error(f"Analysis failed for {pair}: {e}")
                    # Continue with other pairs - don't fail entire cycle
                    continue
            
            if analysis_results:
                # Store analysis results for AI decision
                self._context.market_analysis = analysis_results
                self._context.last_market_analysis = datetime.now()  # Track when analysis was done
                # State transition handled by main cycle
            else:
                # No significant signals - will skip AI decision step
                pass
                
        except Exception as e:
            self._dual_logger.log_error("market_analysis", str(e), "analysis")
            self._state_machine.transition_to(TradingState.ERROR, f"Market analysis error: {str(e)}")
    
    async def _evaluate_turtle_signals(self) -> None:
        """Evaluate Turtle Trading signals from market analysis."""
        try:
            if not self._context.market_analysis:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No analysis, monitoring")
                return
            
            # Convert market analysis results to trading decisions
            # Market analysis already contains Turtle Trading signals
            decisions = {}
            
            for pair_symbol, analysis in self._context.market_analysis.items():
                # Extract signal from Turtle Trading analysis
                signal = analysis.signal
                confidence = analysis.confidence
                
                # Convert TechnicalSignal to action
                if signal == TechnicalSignal.BUY:
                    action = 'BUY'
                elif signal == TechnicalSignal.SELL:
                    action = 'SELL'
                else:
                    action = 'HOLD'
                
                # Build decision from analysis
                decision = {
                    'action': action,
                    'confidence': confidence,
                    'reasoning': analysis.analysis,
                    'pair': pair_symbol,
                    'strategy': 'Turtle Trading',
                    'entry': float(analysis.suggested_entry.value) if analysis.suggested_entry else None,
                    'stop_loss': float(analysis.suggested_stop_loss.value) if analysis.suggested_stop_loss else None,
                    'take_profit': float(analysis.suggested_take_profit.value) if analysis.suggested_take_profit else None,
                    'turtle_system': analysis.technical_indicators.get('turtle_system', 'Unknown') if analysis.technical_indicators else 'Unknown'
                }
                
                decisions[pair_symbol] = {
                    'decision': decision,
                    'analysis': analysis
                }
            
            # Store signals in context
            self._context.trading_signals = decisions
            self._context.last_signal_evaluation = datetime.now()
            
            # Log summary
            self._log_turtle_signals(decisions)
                    
        except Exception as e:
            self._dual_logger.log_error("turtle_signal_evaluation", str(e), "turtle_trading")
            self._state_machine.transition_to(TradingState.ERROR, f"Signal evaluation error: {str(e)}")
    
    def _log_turtle_signals(self, decisions: Dict[str, Dict[str, Any]]) -> None:
        """Log Turtle Trading signals for all trading pairs."""
        self._logger.info(f"[Turtle Trading] Evaluated {len(decisions)} trading signals")
        
        for pair_symbol, pair_data in decisions.items():
            decision = pair_data.get('decision', {})
            action = decision.get('action', 'HOLD')
            confidence = decision.get('confidence', 0.0)
            reasoning = decision.get('reasoning', 'No reasoning provided')
            turtle_system = decision.get('turtle_system', 'Unknown')
            
            # Get action color
            action_color = Colors.SUCCESS if action == 'BUY' else Colors.ERROR if action == 'SELL' else Colors.WARNING
            
            # Main decision line
            self._dual_logger.console.info(
                f"{action_color}[{action}]{Colors.RESET} Action: {action} | Confidence: {confidence:.1%} | System: {turtle_system}"
            )
            self._dual_logger.console.info(f"  └─ Target: {pair_symbol}")
            
            # Display reasoning
            clean_reasoning = ' '.join(str(reasoning).strip().split())
            self._dual_logger.console.info(f"  └─ Reasoning: {clean_reasoning}")
            
            # Add visual separation between pairs
            if list(decisions.keys()).index(pair_symbol) < len(decisions) - 1:
                self._dual_logger.console.info("")
    
    def _display_full_reasoning(self, reasoning: str) -> None:
        """Display reasoning with clean formatting."""
        if not reasoning or reasoning is None:
            self._dual_logger.console.info("  └─ Reasoning: No reasoning provided")
            return
        
        # Clean up the reasoning text - remove extra whitespace and newlines
        clean_reasoning = ' '.join(str(reasoning).strip().split())
        
        # Display as a single clean line
        self._dual_logger.console.info(f"  └─ Reasoning: {clean_reasoning}")
    
    async def _evaluate_and_execute(self) -> None:
        """Trade evaluation and execution for all trading pairs."""
        try:
            # Transition to evaluation state
            self._state_machine.transition_to(TradingState.EVALUATING_DECISION, "Evaluating decisions")
            
            if not self._context.trading_signals:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No decisions, monitoring")
                return
            
            # Handle both new multi-pair format and legacy single decision format
            if isinstance(self._context.trading_signals, dict) and any(
                isinstance(v, dict) and 'decision' in v for v in self._context.trading_signals.values()
            ):
                # New multi-pair format
                all_decisions = self._context.trading_signals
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
                decision = self._context.trading_signals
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
                
                # Use max_position_size from config (default 0.1 = 10%)
                max_position_pct = self._settings.risk.max_position_size
                position_value = available_cash * max_position_pct
                
                # Get current price for quantity calculation
                pair = TradingPair.from_symbol(pair_str)
                market_data = await self._market_data_repo.get_latest(pair)
                if market_data:
                    price = float(market_data.last.value)
                    quantity = position_value / price
                else:
                    # Fallback: use entry price from decision if available
                    entry_price = decision.get('entry')
                    if entry_price:
                        quantity = position_value / entry_price
                    else:
                        raise ValueError(f"Cannot calculate quantity: no market data or entry price for {pair_str}")
            
            # Convert quantity to float properly
            if hasattr(quantity, 'value'):
                # It's a Quantity object
                quantity_float = float(quantity.value)
            else:
                # It's already a number
                if not quantity or quantity <= 0:
                    raise ValueError(f"Invalid quantity for {pair_str}: {quantity}")
                quantity_float = float(quantity)
            
            # Create and execute trade command with Turtle Trading stop_loss and take_profit
            from godzillabot.core.value_objects import Price
            
            stop_loss_price = None
            take_profit_price = None
            
            if decision.get('stop_loss'):
                stop_loss_price = Price(decision['stop_loss'])
            if decision.get('take_profit'):
                take_profit_price = Price(decision['take_profit'])
            
            command = PlaceTradeCommand(
                pair=TradingPair.from_symbol(pair_str),
                side=OrderSide.BUY if action == 'BUY' else OrderSide.SELL,
                quantity=quantity_float,
                order_type='market',
                stop_loss=stop_loss_price,
                take_profit=take_profit_price,
                confidence=decision.get('confidence', 0.0),
                notes=decision.get('reasoning', ''),
                strategy_id=decision.get('turtle_system', 'Turtle Trading')
            )
            
            result = await self._command_bus.execute(command)
            
            # Trade execution logging
            if result and hasattr(result, 'success') and result.success:
                executed_price = float(result.executed_price.value) if hasattr(result, 'executed_price') and result.executed_price else None
                if executed_price is None:
                    self._logger.warning(f"Trade executed but no execution price available for {pair_str}")
                    executed_price = decision.get('entry') or 0.0
                
                self._dual_logger.log_trade_execution(
                    side=action,
                    pair=pair_str,
                    volume=quantity_float,
                    price=executed_price,
                    order_type='MARKET',
                    status='executed'
                )
            else:
                # Failed trade - use attempted entry price if available, otherwise None
                attempted_price = decision.get('entry')
                self._dual_logger.log_trade_execution(
                    side=action,
                    pair=pair_str,
                    volume=quantity_float,
                    price=attempted_price if attempted_price else 0.0,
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
                    
                    # Handle any alerts - close positions if needed
                    for alert in alerts:
                        if alert.recommended_action == "CLOSE":
                            self._dual_logger.console.warning(
                                f"{Colors.WARNING}[Position Alert]{Colors.RESET} {alert.message}"
                            )
                            # Close the position
                            try:
                                await self._close_position_for_alert(alert)
                            except Exception as close_error:
                                self._logger.error(f"Failed to close position for alert: {close_error}")
                        else:
                            self._dual_logger.console.info(f"{Colors.INFO}[Position Alert]{Colors.RESET} {alert.message}")
            
            self._state_machine.transition_to(TradingState.IDLE, "Monitoring complete")
            
        except Exception as e:
            self._dual_logger.log_error("position_monitoring", str(e), "monitoring")
            self._state_machine.transition_to(TradingState.IDLE, f"Monitoring error: {str(e)}")
    
    def _display_portfolio(self, portfolio_status) -> None:
        """Display portfolio."""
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
    
    def _should_evaluate_signals(self) -> bool:
        """Turtle Trading signals should be evaluated every cycle after market analysis."""
        return True  # Always evaluate signals on every cycle with fresh market data
    
    async def _close_position_for_alert(self, alert: Any) -> None:
        """Close a position based on an alert."""
        try:
            from godzillabot.application.commands.close_position import ClosePositionCommand
            from godzillabot.core.value_objects import TradingPair
            
            # Extract asset from alert
            asset = alert.asset
            
            # Determine quote currency from trading pairs in settings
            # Find the pair that matches this asset
            quote_currency = 'USD'  # Default
            for pair_str in self._settings.trading.pairs:
                pair = TradingPair.from_symbol(pair_str)
                if pair.base == asset:
                    quote_currency = pair.quote
                    break
            
            pair = TradingPair(asset, quote_currency)
            
            command = ClosePositionCommand(
                pair=pair,
                reason=alert.alert_type
            )
            
            result = await self._command_bus.execute(command)
            
            if result and hasattr(result, 'success') and result.success:
                self._dual_logger.console.info(
                    f"{Colors.SUCCESS}[Position Closed]{Colors.RESET} "
                    f"{asset} closed due to {alert.alert_type}"
                )
            else:
                self._logger.warning(f"Failed to close position for {asset}")
                
        except Exception as e:
            self._logger.error(f"Error closing position for alert: {e}")
    
    async def _wait_for_next_cycle(self) -> None:
        """Wait before next cycle with appropriate interval."""
        # Use market_data_interval (hourly) as the main cycle interval
        # Each cycle includes: market data → market analysis → Turtle Trading signals → execution → position monitoring
        # Position monitoring happens every cycle, but market analysis only happens hourly
        cycle_interval = self._config.market_data_interval  # 3600 seconds (1 hour)
        
        # Use proper cycle logging with consistent formatting
        self._dual_logger.log_cycle_wait(self._context.cycle_number, cycle_interval)
        await asyncio.sleep(cycle_interval)