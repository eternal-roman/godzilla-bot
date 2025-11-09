"""Trading cycle orchestrator with visual console interface."""

import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Callable
from dataclasses import dataclass

from godzillabot.core.value_objects import TradingPair
from godzillabot.core.enums import OrderSide, OrderType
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
    TradingOutput
)
from godzillabot.infrastructure.services.turtle_trading_discovery import TurtleTradingDiscoveryService
from godzillabot.application.use_cases.evaluate_candidates import (
    EvaluateCandidatesUseCase,
    CandidateEvaluationRequest
)
from godzillabot.shared.constants import Colors
from .trading_state import TradingState, TradingStateMachine


@dataclass
class TradingCycleConfig:
    """Configuration for trading cycle."""
    market_data_interval: int = 3600  # 1 hour - check market data hourly
    signal_evaluation_interval: int = 3600  # 1 hour - evaluate Turtle Trading signals hourly
    position_monitoring_interval: int = 300  # 5 minutes - check positions frequently
    price_polling_interval: int = 120  # 2 minutes - price checks for profit spikes
    price_monitoring_interval: int = 900  # 15 minutes - periodic price display
    max_consecutive_errors: int = 5
    error_cooldown_seconds: int = 300  # 5 minutes
    # Timeout configurations (seconds)
    exchange_timeout: float = 30.0  # Exchange API calls
    database_timeout: float = 10.0  # Database operations
    analysis_timeout: float = 60.0  # Market analysis operations
    trade_execution_timeout: float = 30.0  # Trade execution
    portfolio_timeout: float = 90.0  # Portfolio status (includes Kraken API calls)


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
    
    # Pairs excluded from active trading (accumulation only - tracked but not traded)
    EXCLUDED_TRADING_PAIRS = {"BTC/USD"}  # BTC/USD is accumulation-only, revenue stored here periodically
    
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
        evaluate_candidates_use_case: Optional[EvaluateCandidatesUseCase] = None,
        turtle_discovery_service: Optional[TurtleTradingDiscoveryService] = None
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
            evaluate_candidates_use_case: Optional candidate evaluation use case
            turtle_discovery_service: Optional Turtle Trading discovery service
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
        self._evaluate_candidates = evaluate_candidates_use_case
        self._turtle_discovery_service = turtle_discovery_service
        
        # Trading output setup
        self._logger = StructuredLogger(__name__)
        self._output = TradingOutput(StructuredLogger(__name__ + ".console"))
        
        # Initialize state machine with trading output
        self._state_machine = TradingStateMachine(trading_output=self._output)
        self._context = TradingContext(cycle_number=0, start_time=datetime.now())
        
        self._running = False
        self._cycle_task: Optional[asyncio.Task] = None
        self._price_polling_task: Optional[asyncio.Task] = None
        self._price_monitoring_task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        """Start the trading cycle with visual excellence."""
        if self._running:
            return
        
        self._running = True
        
        # Trading cycle will start with proper cycle numbering in _run_cycle()
        
        # Start the main cycle
        self._cycle_task = asyncio.create_task(self._run_cycle())
        
        # Start high-frequency price polling for immediate profit-taking
        self._price_polling_task = asyncio.create_task(self._run_price_polling())
        
        # Start periodic price monitoring (every 15 minutes)
        self._price_monitoring_task = asyncio.create_task(self._run_price_monitoring())
        
        self._logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Price polling started (every {self._config.price_polling_interval}s for profit spikes)"
        )
        self._logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Price monitoring started (every {self._config.price_monitoring_interval}s for display)"
        )
        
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
        self._output.system("Shutting down trading cycle")
        
        # Cancel price polling task
        if self._price_polling_task and not self._price_polling_task.done():
            self._price_polling_task.cancel()
            try:
                await asyncio.wait_for(self._price_polling_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        
        # Cancel price monitoring task
        if self._price_monitoring_task and not self._price_monitoring_task.done():
            self._price_monitoring_task.cancel()
            try:
                await asyncio.wait_for(self._price_monitoring_task, timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        
        if self._cycle_task and not self._cycle_task.done():
            self._cycle_task.cancel()
            try:
                await asyncio.wait_for(self._cycle_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._logger.warning("Trading cycle did not stop gracefully")
            except asyncio.CancelledError:
                pass  # Expected
        
        # Flush any pending logs
        # No flush needed
    
    async def _run_cycle(self) -> None:
        """Trading cycle with visual interface and robust error handling."""
        while self._running and not self._state_machine.is_terminal():
            try:
                # Start new cycle with visual partitioning
                self._context.cycle_number += 1
                
                with LogContext(cycle=self._context.cycle_number):
                    # Cycle start with visual formatting
                    self._output.cycle_start(self._context.cycle_number)
                    
                    # Execute cycle steps - start with fetching market data
                    try:
                        self._state_machine.transition_to(TradingState.FETCHING_MARKET_DATA, "Fetching market data")
                        await self._fetch_market_data()
                    except Exception as e:
                        self._logger.error(f"Market data fetch failed: {e}", exc_info=True)
                        await self._handle_cycle_error(e)
                        continue
                    
                    # Visual partition between activities
                    self._output.info("")
                    
                    if self._should_analyze_market():
                        try:
                            self._state_machine.transition_to(TradingState.ANALYZING_MARKET, "Analyzing market")
                            await self._analyze_markets()
                            
                            # Visual partition
                            self._output.info("")
                            
                            # Evaluate Turtle Trading signals from market analysis
                            self._state_machine.transition_to(TradingState.EVALUATING_SIGNALS, "Evaluating Turtle Trading signals")
                            await self._evaluate_turtle_signals()
                            
                            # Execute trades based on Turtle Trading signals
                            await self._evaluate_and_execute()
                            
                            # Visual partition before position monitoring
                            self._output.info("")
                        except Exception as e:
                            self._logger.error(f"Market analysis/trading failed: {e}", exc_info=True)
                            # Continue to position monitoring even if analysis fails
                    
                    # State transition to MONITORING_POSITIONS handled by _evaluate_and_execute or error handlers
                    # Only transition if not already in MONITORING_POSITIONS state
                    try:
                        if self._state_machine.current_state != TradingState.MONITORING_POSITIONS:
                            self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Monitoring positions")
                        await self._monitor_positions()
                    except Exception as e:
                        self._logger.error(f"Position monitoring failed: {e}", exc_info=True)
                        # Continue to next cycle even if monitoring fails
                    
                    # Cycle completion
                    self._output.cycle_complete(self._context.cycle_number)
                    
                    # Reset error count on successful cycle
                    self._context.consecutive_errors = 0
                    
                    # Wait before next cycle
                    await self._wait_for_next_cycle()
                    
            except asyncio.CancelledError:
                # Task was cancelled - exit gracefully
                self._logger.info("Trading cycle cancelled")
                break
            except Exception as e:
                await self._handle_cycle_error(e)
                # Continue to next cycle even after error
    
    async def _fetch_market_data(self) -> None:
        """Market data fetch with formatting.
        
        Fetches both current ticker data and OHLCV historical candles for 4h and 1d timeframes.
        Fetches data for all configured trading pairs (including discovered candidates).
        """
        try:
            # Discover new assets from portfolio before fetching market data
            await self._discover_new_assets()
            
            # Use all configured trading pairs (includes discovered candidates)
            if not self._settings.trading.pairs:
                self._logger.warning("No trading pairs configured")
                return
            
            # Filter out excluded pairs for trading analysis (but still fetch basic data for portfolio tracking)
            trading_pairs = [
                pair for pair in self._settings.trading.pairs 
                if pair not in self.EXCLUDED_TRADING_PAIRS
            ]
            all_pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
            
            excluded_info = ""
            if self.EXCLUDED_TRADING_PAIRS:
                excluded = [p for p in self._settings.trading.pairs if p in self.EXCLUDED_TRADING_PAIRS]
                if excluded:
                    excluded_info = f" (excluding accumulation-only: {', '.join(excluded)})"
            
            self._logger.info(
                f"[Market Data] Fetching data for {len(all_pairs)} pairs{excluded_info}"
            )
            
            # Fetch market data for all pairs (including excluded ones for portfolio tracking)
            market_data = {}
            for pair in all_pairs:
                try:
                    # Fetch current ticker data with timeout (needed for portfolio tracking)
                    data = await asyncio.wait_for(
                        self._exchange_service.get_market_data(pair),
                        timeout=self._config.exchange_timeout
                    )
                    if data:
                        # Store in repository with timeout
                        await asyncio.wait_for(
                            self._market_data_repo.save(data),
                            timeout=self._config.database_timeout
                        )
                        market_data[str(pair)] = data
                    
                    # Only fetch OHLCV for trading pairs (exclude accumulation-only pairs)
                    if str(pair) in trading_pairs:
                        # Proactively fetch OHLCV historical candles for 4h and 1d timeframes with timeout
                        # This ensures Donchian Channel calculations have sufficient data
                        self._logger.info(
                            f"[OHLCV] Fetching historical candles for {pair} (4h, 1d) for Donchian Channel analysis"
                        )
                        await asyncio.wait_for(
                            self._fetch_ohlcv_data(pair, ['4h', '1d']),
                            timeout=self._config.exchange_timeout * 2  # OHLCV can take longer
                        )
                        self._logger.info(
                            f"[OHLCV] Successfully fetched historical candles for {pair}"
                        )
                    
                except asyncio.TimeoutError:
                    self._logger.warning(f"Timeout fetching data for {pair} (>{self._config.exchange_timeout}s)")
                    continue
                except Exception as e:
                    self._logger.warning(f"Failed to fetch data for {pair}: {e}")
            
            if market_data:
                # Success logging with details
                self._output.market_data(list(market_data.keys()))
                
                # Show price summary
                for pair_str, data in market_data.items():
                    self._output.market_price(
                        pair_str,
                        float(data.last.value),
                        float(data.calculate_spread_percentage().value)
                    )
                
                # Market data fetched successfully - state transition handled by main cycle
            else:
                self._output.market_data([])
                self._state_machine.transition_to(TradingState.ERROR, "Market data fetch failed")
                
        except Exception as e:
            self._output.error(f"Market data fetch error: {str(e)}")
            self._state_machine.transition_to(TradingState.ERROR, f"Market data fetch error: {str(e)}")
            raise
    
    async def _fetch_ohlcv_data(self, pair: TradingPair, timeframes: List[str]) -> None:
        """Fetch OHLCV candlestick data for specified timeframes.
        
        Fetches historical candles needed for Donchian Channel calculations:
        - System 1: 20-day entry (120 candles for 4h, 20 for 1d), 10-day exit (60 candles for 4h, 10 for 1d)
        - System 2: 55-day entry (330 candles for 4h, 55 for 1d), 20-day exit (120 candles for 4h, 20 for 1d)
        
        Args:
            pair: Trading pair to fetch data for
            timeframes: List of timeframes (e.g., ['4h', '1d'])
        """
        try:
            symbol = f"{pair.base}/{pair.quote}"
            
            # Calculate required candles: System 2 needs 330 candles for 4h (55 days * 6), 55 for 1d
            # Fetch extra for safety (400 candles covers all requirements)
            required_candles = 400
            
            for timeframe in timeframes:
                try:
                    self._logger.info(
                        f"[OHLCV] Fetching {required_candles} historical candles for {symbol} ({timeframe}) "
                        f"for Donchian Channel analysis"
                    )
                    
                    # Fetch OHLCV data from exchange with timeout
                    raw_ohlcv = None
                    if hasattr(self._exchange_service, 'fetch_ohlcv'):
                        raw_ohlcv = await asyncio.wait_for(
                            self._exchange_service.fetch_ohlcv(
                                symbol,
                                timeframe,
                                limit=required_candles  # Fetch enough for 55-day periods (330 candles for 4h, 55 for 1d)
                            ),
                            timeout=self._config.exchange_timeout
                        )
                    elif hasattr(self._exchange_service, '_exchange'):
                        ccxt_exchange = self._exchange_service._exchange
                        if ccxt_exchange:
                            raw_ohlcv = await asyncio.wait_for(
                                ccxt_exchange.fetch_ohlcv(
                                    symbol,
                                    timeframe,
                                    limit=400
                                ),
                                timeout=self._config.exchange_timeout
                            )
                        else:
                            continue
                    else:
                        continue
                    
                    if raw_ohlcv:
                        candles_fetched = len(raw_ohlcv)
                        self._logger.info(
                            f"[OHLCV] Fetched {candles_fetched} candles for {symbol} ({timeframe}). "
                            f"Required: {required_candles} for Donchian Channel calculations"
                        )
                        
                        # Verify we have enough candles for System 2 (330 for 4h, 55 for 1d)
                        min_required = 330 if timeframe == '4h' else 55
                        if candles_fetched < min_required:
                            self._logger.warning(
                                f"[OHLCV] Insufficient candles for {symbol} ({timeframe}): "
                                f"got {candles_fetched}, need at least {min_required} for System 2 analysis"
                            )
                        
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
                        
                        # Save to database with timeout
                        await asyncio.wait_for(
                            self._market_data_repo.save_ohlcv(pair, timeframe, ohlcv_data),
                            timeout=self._config.database_timeout
                        )
                        self._logger.debug(
                            f"[OHLCV] Saved {len(ohlcv_data)} {timeframe} candles for {pair}"
                        )
                        
                except asyncio.TimeoutError:
                    self._logger.warning(f"Timeout fetching {timeframe} OHLCV for {pair} (>{self._config.exchange_timeout}s)")
                    continue
                except Exception as e:
                    self._logger.warning(f"Failed to fetch {timeframe} OHLCV for {pair}: {e}")
                    # Continue with other timeframes
                    continue
                    
        except Exception as e:
            self._logger.warning(f"Error fetching OHLCV data for {pair}: {e}")
            # Don't raise - OHLCV fetch failure shouldn't stop trading cycle
    
    async def _discover_new_assets(self) -> None:
        """Discover new assets from portfolio and add them to trading pairs.
        
        DISABLED: Asset discovery is disabled to prevent adding non-allowed trading pairs.
        Only ADA/USD and ZEC/USD are allowed for trading.
        """
        # Asset discovery disabled - only ADA/USD and ZEC/USD are allowed
        # This prevents wasting API calls on assets we won't trade
        return
        
        # OLD CODE (disabled):
        # if not self._asset_discovery_service:
        #     return
        # 
        # try:
        #     # Get portfolio status to discover assets with timeout
        #     portfolio_status = await asyncio.wait_for(
        #         self._get_portfolio_status(),
        #         timeout=self._config.database_timeout
        #     )
        #     if not portfolio_status:
        #         return
        #     
        #     # Extract asset names from portfolio
        #     portfolio_assets = []
        #     for position in portfolio_status.positions:
        #         portfolio_assets.append(position.asset)
        #     
        #     # Add cash balance as an asset if it's not USD
        #     if portfolio_status.cash_balance.currency != "USD":
        #         portfolio_assets.append(portfolio_status.cash_balance.currency)
        #     
        #     # Discover and add new assets
        #     newly_added_pairs = await self._asset_discovery_service.discover_and_add_assets(
        #         portfolio_assets=portfolio_assets,
        #         base_currency="USD"
        #     )
        #     
        #     # Reload settings if new pairs were added
        #     if newly_added_pairs:
        #         from godzillabot.shared.config import ConfigLoader
        #         config_loader = ConfigLoader()
        #         self._settings = config_loader.load_from_file('config.json')
        #         
        #         self._output.info(
        #             f"{Colors.SUCCESS}[Asset Discovery]{Colors.RESET} "
        #             f"Added {len(newly_added_pairs)} new trading pairs: {', '.join(newly_added_pairs)}"
        #         )
        #     
        # except Exception as e:
        #     self._logger.warning(f"Asset discovery failed: {e}")
        #     # Don't raise - asset discovery failure shouldn't stop trading cycle
    
    async def _analyze_markets(self) -> None:
        """Market analysis with clean visual display.
        
        Analyzes all configured trading pairs (including discovered candidates) using Donchian Channels
        and Turtle Trading strategy. Ensures historical candles are available for analysis.
        """
        try:
            # Use all configured trading pairs (includes discovered candidates)
            # Filter out excluded pairs (e.g., BTC/USD is accumulation-only)
            trading_pairs = [
                pair for pair in self._settings.trading.pairs 
                if pair not in self.EXCLUDED_TRADING_PAIRS
            ]
            
            if not trading_pairs:
                self._logger.warning("No trading pairs configured for analysis (excluding accumulation-only pairs)")
                return
            
            pairs = [TradingPair.from_symbol(pair) for pair in trading_pairs]
            
            excluded_info = ""
            if self.EXCLUDED_TRADING_PAIRS:
                excluded = [p for p in self._settings.trading.pairs if p in self.EXCLUDED_TRADING_PAIRS]
                if excluded:
                    excluded_info = f" (excluding accumulation-only: {', '.join(excluded)})"
            
            self._logger.info(
                f"[Analysis] Analyzing {len(pairs)} trading pairs: {', '.join(trading_pairs)}{excluded_info} "
                f"using Donchian Channels and Turtle Trading strategy"
            )
            analysis_results = {}
            
            for pair in pairs:
                # Analysis start logging
                self._output.analysis_start(str(pair))
                
                request = MarketAnalysisRequest(
                    pair=pair,
                    timeframes=self._settings.trading.intervals
                )
                
                try:
                    result = await asyncio.wait_for(
                        self._analyze_market.execute(request),
                        timeout=self._config.analysis_timeout
                    )
                    analysis_results[str(pair)] = result
                    
                    # Analysis completion logging
                    self._output.analysis_result(str(pair), result.condition.value, result.signal.value, result.confidence)
                    
                except asyncio.TimeoutError:
                    self._logger.warning(f"Analysis timeout for {pair} (>{self._config.analysis_timeout}s)")
                    continue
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
            self._output.error(f"Market analysis error: {str(e)}")
            self._state_machine.transition_to(TradingState.ERROR, f"Market analysis error: {str(e)}")
    
    async def _evaluate_turtle_signals(self) -> None:
        """Evaluate Turtle Trading signals from market analysis."""
        try:
            if not self._context.market_analysis:
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "No analysis, monitoring")
                return
            
            # Convert market analysis results to trading decisions
            # Market analysis already contains Turtle Trading signals
            # Filter out excluded pairs (e.g., BTC/USD is accumulation-only)
            decisions = {}
            
            for pair_symbol, analysis in self._context.market_analysis.items():
                # Skip excluded pairs (shouldn't be in analysis, but double-check for safety)
                if pair_symbol in self.EXCLUDED_TRADING_PAIRS:
                    continue
                # Extract signal from Turtle Trading analysis
                signal = analysis.signal
                confidence = analysis.confidence
                
                # Get original turtle signal from technical indicators
                turtle_signal_value = None
                if analysis.technical_indicators:
                    turtle_signal_value = analysis.technical_indicators.get('turtle_signal')
                
                # DEBUG: Log turtle signal value for troubleshooting
                if turtle_signal_value == 'EXIT_LONG':
                    self._logger.debug(
                        f"[Signal Debug] {pair_symbol}: Detected EXIT_LONG signal "
                        f"(turtle_signal_value={turtle_signal_value})"
                    )
                
                # Convert TechnicalSignal to action
                # CRITICAL: System only supports LONG positions (buying assets)
                # SELL_SHORT signals from Turtle Trading are filtered out - we don't support short selling
                # SELL signals are only used for closing existing long positions (handled by MonitorPositionsUseCase)
                if signal == TechnicalSignal.BUY:
                    # Check if we already have a position - if so, don't allow new BUY
                    # (Exit signals should be handled first via MonitorPositionsUseCase)
                    has_position = False
                    if self._portfolio_handler and hasattr(self._portfolio_handler, '_position_repo'):
                        try:
                            from godzillabot.core.value_objects import TradingPair
                            
                            # Extract base asset from pair symbol (e.g., "ADA/USD" -> "ADA")
                            pair = TradingPair.from_symbol(pair_symbol)
                            base_asset = pair.base
                            
                            # Check for existing position
                            position_repo = self._portfolio_handler._position_repo
                            position = await position_repo.find_by_asset(base_asset)
                            
                            if position and not position.is_closed:
                                has_position = True
                                self._logger.info(
                                    f"[Signal Conflict] {pair_symbol}: BUY signal detected but position already exists - "
                                    f"converting to HOLD (exit signals handled separately by MonitorPositionsUseCase)"
                                )
                        except Exception as e:
                            self._logger.warning(
                                f"Failed to check position for {pair_symbol} BUY signal: {e}"
                            )
                    
                    if has_position:
                        action = 'HOLD'
                    else:
                        action = 'BUY'
                elif signal == TechnicalSignal.SELL:
                    # SELL_SHORT signals should be ignored - system doesn't support short positions
                    # Only BUY_LONG signals are actionable for opening new positions
                    # SELL signals are only for closing existing positions (handled separately)
                    self._logger.info(
                        f"[Signal Filter] {pair_symbol}: SELL_SHORT signal ignored - "
                        f"system only supports long positions (buying assets)"
                    )
                    action = 'HOLD'
                else:
                    # CRITICAL FIX: Check if this is an EXIT_LONG signal
                    # EXIT_LONG signals should ALWAYS convert to SELL (don't block on position verification)
                    # MonitorPositionsUseCase will handle actual position closing and will fail gracefully if no position
                    if turtle_signal_value == 'EXIT_LONG':
                        # ALWAYS convert EXIT_LONG to SELL action
                        # The execution layer and MonitorPositionsUseCase will verify position exists
                        # This ensures exit signals are never ignored due to position lookup failures
                        action = 'SELL'
                        
                        self._logger.info(
                            f"[Exit Signal] {pair_symbol}: EXIT_LONG detected (confidence={confidence:.1%}) - "
                            f"converting to SELL action. Position verification will occur during execution."
                        )
                        
                        # Optional: Log position status for diagnostics (but don't block on it)
                        if self._portfolio_handler and hasattr(self._portfolio_handler, '_position_repo'):
                            try:
                                from godzillabot.core.utils.asset_utils import get_base_asset
                                from godzillabot.core.value_objects import TradingPair
                                
                                pair = TradingPair.from_symbol(pair_symbol)
                                base_asset = pair.base
                                
                                position_repo = self._portfolio_handler._position_repo
                                position = await position_repo.find_by_asset(base_asset)
                                
                                if position and not position.is_closed:
                                    self._logger.info(
                                        f"[Exit Signal] ✓ Confirmed: {pair_symbol} has open position "
                                        f"(qty={position.quantity.value}, entry=${position.entry_price.value:.4f})"
                                    )
                                else:
                                    self._logger.warning(
                                        f"[Exit Signal] ⚠️ Warning: {pair_symbol} EXIT_LONG signal but no open position found. "
                                        f"(position={'exists but closed' if position else 'not found'}). "
                                        f"SELL action will be attempted but may fail during execution."
                                    )
                            except Exception as e:
                                self._logger.debug(
                                    f"[Exit Signal] Position check failed for {pair_symbol}: {e} (proceeding with SELL anyway)"
                                )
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
            
            # Check if we have any actionable signals (BUY for new positions, SELL for exit signals)
            actionable_signals = [
                (pair, data['decision'])
                for pair, data in decisions.items()
                if data['decision'].get('action') in ['BUY', 'SELL']  # BUY for new positions, SELL for exit signals
                and data['decision'].get('confidence', 0.0) >= self._settings.trading.confidence_threshold
            ]
            
            # If no actionable signals, evaluate candidates
            if not actionable_signals and self._evaluate_candidates:
                await self._evaluate_candidate_pairs(decisions.keys())
                    
        except Exception as e:
            self._output.error(f"Turtle signal evaluation error: {str(e)}")
            self._state_machine.transition_to(TradingState.ERROR, f"Signal evaluation error: {str(e)}")
    
    async def _evaluate_candidate_pairs(self, current_pairs: List[str]) -> None:
        """Evaluate alternative trading candidates when current pairs lack signals.
        
        Only evaluates candidates when:
        - Current pairs don't have actionable signals
        - Candidate evaluation is enabled
        - Respects API rate limits
        
        Args:
            current_pairs: List of current trading pair symbols
        """
        try:
            self._logger.info(
                f"[Candidate Evaluation] Current pairs ({', '.join(current_pairs)}) "
                f"lack actionable signals. Evaluating alternative candidates..."
            )
            
            # Create evaluation request
            request = CandidateEvaluationRequest(
                exclude_pairs=list(current_pairs),
                max_candidates=10,  # Evaluate top 10 candidates
                min_confidence_threshold=self._settings.trading.confidence_threshold
            )
            
            # Evaluate candidates with timeout
            result = await asyncio.wait_for(
                self._evaluate_candidates.execute(request),
                timeout=self._config.analysis_timeout * 2  # Allow more time for batch evaluation
            )
            
            if result.candidates_with_signals > 0:
                self._output.info("")
                self._output.info(f"{Colors.INFO}[Candidate Discovery]{Colors.RESET} Found {result.candidates_with_signals} candidates with signals:")
                
                # Display top candidates
                for i, candidate in enumerate(result.top_candidates[:5], 1):  # Show top 5
                    self._output.info(
                        f"  {i}. {candidate['pair']}: {candidate['signal']} "
                        f"(confidence: {candidate['confidence']:.1%}, score: {candidate['score']:.2f})"
                    )
                    if candidate.get('reasoning'):
                        self._output.info(f"     └─ {candidate['reasoning'][:100]}...")
                
                self._logger.info(
                    f"[Candidate Evaluation] Top candidate: {result.top_candidates[0]['pair']} "
                    f"({result.top_candidates[0]['signal']}, confidence: {result.top_candidates[0]['confidence']:.1%})"
                )
            else:
                self._logger.info(
                    f"[Candidate Evaluation] No candidates found with signals above "
                    f"{self._settings.trading.confidence_threshold:.1%} threshold"
                )
                
        except asyncio.TimeoutError:
            self._logger.warning(
                f"[Candidate Evaluation] Evaluation timeout (>{self._config.analysis_timeout * 2}s)"
            )
        except Exception as e:
            self._logger.warning(f"[Candidate Evaluation] Failed to evaluate candidates: {e}")
            # Don't raise - candidate evaluation failure shouldn't stop trading cycle
    
    def _log_turtle_signals(self, decisions: Dict[str, Dict[str, Any]]) -> None:
        """Log Turtle Trading signals for all trading pairs."""
        self._logger.info(f"[Turtle Trading] Evaluated {len(decisions)} trading signals")
        
        for pair_symbol, pair_data in decisions.items():
            decision = pair_data.get('decision', {})
            action = decision.get('action', 'HOLD')
            confidence = decision.get('confidence', 0.0)
            reasoning = decision.get('reasoning', 'No reasoning provided')
            turtle_system = decision.get('turtle_system', 'Unknown')
            
            # Use signal() method for consistent formatting
            clean_reasoning = ' '.join(str(reasoning).strip().split())
            self._output.signal(action, pair_symbol, confidence, turtle_system, clean_reasoning)
            
            # Add visual separation between pairs
            if list(decisions.keys()).index(pair_symbol) < len(decisions) - 1:
                self._output.info("")
    
    def _display_full_reasoning(self, reasoning: str) -> None:
        """Display reasoning with clean formatting."""
        if not reasoning or reasoning is None:
            self._output.info("  └─ Reasoning: No reasoning provided")
            return
        
        # Clean up the reasoning text - remove extra whitespace and newlines
        clean_reasoning = ' '.join(str(reasoning).strip().split())
        
        # Display as a single clean line
        self._output.info(f"  └─ Reasoning: {clean_reasoning}")
    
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
                    # Skip excluded pairs (e.g., BTC/USD is accumulation-only)
                    if pair_symbol in self.EXCLUDED_TRADING_PAIRS:
                        continue
                    
                    decision = pair_data.get('decision', {})
                    action = decision.get('action', 'HOLD')
                    confidence = decision.get('confidence', 0.0)
                    
                    # Check confidence threshold for this pair
                    if confidence < self._settings.trading.confidence_threshold:
                        self._output.info(
                            f"{Colors.WARNING}[Decision]{Colors.RESET} "
                            f"{pair_symbol}: Confidence {confidence:.1%} below threshold {self._settings.trading.confidence_threshold:.1%} - HOLDING"
                        )
                        continue
                    
                    # Execute trade if action is BUY or SELL
                    # BUY: Opens new long position (BUY_LONG signals)
                    # SELL: Closes existing long position (EXIT_LONG signals)
                    # Note: SELL_SHORT signals are filtered out - system only supports long positions
                    if action in ['BUY', 'SELL']:
                        try:
                            await asyncio.wait_for(
                                self._execute_trade(decision),
                                timeout=self._config.trade_execution_timeout
                            )
                            executed_any = True
                        except asyncio.TimeoutError:
                            self._logger.error(f"Trade execution timeout for {pair_symbol} (>{self._config.trade_execution_timeout}s)")
                            continue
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
                    self._output.info(
                        f"{Colors.WARNING}[Decision]{Colors.RESET} "
                        f"Confidence {confidence:.1%} below threshold {self._settings.trading.confidence_threshold:.1%} - HOLDING"
                    )
                    self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Low confidence, monitoring")
                    return
                
                # Execute trade if action is BUY or SELL
                # BUY: Opens new long position (BUY_LONG signals)
                # SELL: Closes existing long position (EXIT_LONG signals)
                # Note: SELL_SHORT signals are filtered out - system only supports long positions
                if action in ['BUY', 'SELL']:
                    await asyncio.wait_for(
                        self._execute_trade(decision),
                        timeout=self._config.trade_execution_timeout
                    )
                
                self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, "Evaluation complete")
            
        except Exception as e:
            self._output.error(f"Trade execution error: {str(e)}")
            self._state_machine.transition_to(TradingState.MONITORING_POSITIONS, f"Execution error: {str(e)}")
    
    async def _execute_trade(self, decision: Dict[str, Any]) -> None:
        """Trade execution with visual feedback."""
        try:
            action = decision.get('action')
            pair_str = decision.get('pair', self._settings.trading.pairs[0])
            
            # Validate pair is in configured trading pairs (includes discovered candidates)
            if pair_str not in self._settings.trading.pairs:
                self._logger.error(
                    f"TRADE BLOCKED: {pair_str} is not in configured trading pairs. "
                    f"Current pairs: {', '.join(self._settings.trading.pairs)}"
                )
                self._output.error(
                    f"Trade blocked: {pair_str} is not in configured trading pairs. "
                    f"Add it to config.json to enable trading."
                )
                raise ValueError(
                    f"Trading pair {pair_str} is not configured. "
                    f"Configured pairs: {', '.join(self._settings.trading.pairs)}"
                )
            
            # Early balance check for BUY orders - fail fast before doing calculations
            is_buy = action == 'BUY'
            if is_buy:
                try:
                    balances = await asyncio.wait_for(
                        self._exchange_service.get_balance(),
                        timeout=self._config.exchange_timeout
                    )
                    pair = TradingPair.from_symbol(pair_str)
                    quote_currency = pair.quote  # USD for most pairs
                    
                    # Check USD/USDT balance (cash equivalents)
                    available_cash = balances.get('USD', 0.0) + balances.get('USDT', 0.0) + balances.get('USDC', 0.0)
                    
                    if available_cash <= 0:
                        error_msg = (
                            f"Insufficient {quote_currency} balance for BUY order. "
                            f"Available: ${available_cash:.2f}"
                        )
                        self._logger.error(f"[Balance Check] {error_msg}")
                        self._output.error(error_msg)
                        raise ValueError(error_msg)
                    
                    self._logger.info(
                        f"[Balance Check] Available {quote_currency} balance: ${available_cash:.2f}"
                    )
                except asyncio.TimeoutError:
                    self._logger.warning(
                        f"[Balance Check] Timeout checking balance, proceeding with trade execution"
                    )
                    # Don't fail on timeout - let ExecuteTradeUseCase handle balance validation
                except Exception as e:
                    self._logger.warning(
                        f"[Balance Check] Could not check balance: {e}, proceeding with trade execution"
                    )
                    # Don't fail on balance check error - let ExecuteTradeUseCase handle validation
            
            quantity = decision.get('quantity')
            market_data = None  # Initialize for use in limit price calculation
            
            if not quantity:
                # Calculate position size based on portfolio
                # Use portfolio_timeout since portfolio status involves multiple Kraken API calls for cost basis
                portfolio_status = await asyncio.wait_for(
                    self._get_portfolio_status(),
                    timeout=self._config.portfolio_timeout
                )
                available_cash = float(portfolio_status.cash_balance.amount)
                
                # Use max_position_size from config (default 0.1 = 10%)
                max_position_pct = self._settings.risk.max_position_size
                position_value = available_cash * max_position_pct
                
                # Get current price for quantity calculation with timeout
                pair = TradingPair.from_symbol(pair_str)
                market_data = await asyncio.wait_for(
                    self._market_data_repo.get_latest(pair),
                    timeout=self._config.database_timeout
                )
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
            else:
                # Quantity provided, but we still need market_data for limit price if entry not available
                pair = TradingPair.from_symbol(pair_str)
                if not decision.get('entry'):
                    # Fetch market data for limit price fallback
                    try:
                        market_data = await asyncio.wait_for(
                            self._market_data_repo.get_latest(pair),
                            timeout=self._config.database_timeout
                        )
                    except Exception:
                        market_data = None  # Will use entry price or raise error
            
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
            from godzillabot.core.value_objects import Price, Quantity
            
            stop_loss_price = None
            take_profit_price = None
            limit_price = None
            
            # Extract entry price for limit order
            # For immediate execution: BUY orders need limit_price >= ask, SELL orders need limit_price <= bid
            entry_price = decision.get('entry')
            
            if entry_price:
                limit_price = Price(entry_price)
                
                # Ensure limit price will execute immediately by checking against current market
                if market_data:
                    if is_buy:
                        # For BUY: ensure limit_price >= ask for immediate execution
                        ask_price = float(market_data.ask.value)
                        if limit_price.value < ask_price:
                            self._logger.info(
                                f"Entry price {limit_price.value} below ask {ask_price} for {pair_str}. "
                                f"Using ask price for immediate execution."
                            )
                            limit_price = Price(ask_price)
                    else:
                        # For SELL: ensure limit_price <= bid for immediate execution
                        bid_price = float(market_data.bid.value)
                        if limit_price.value > bid_price:
                            self._logger.info(
                                f"Entry price {limit_price.value} above bid {bid_price} for {pair_str}. "
                                f"Using bid price for immediate execution."
                            )
                            limit_price = Price(bid_price)
            else:
                # Fallback: use appropriate market price for immediate execution
                if not market_data:
                    # Fetch fresh market data
                    try:
                        market_data = await asyncio.wait_for(
                            self._market_data_repo.get_latest(pair),
                            timeout=self._config.database_timeout
                        )
                    except Exception as e:
                        raise ValueError(f"Cannot create limit order: no entry price or market data for {pair_str}: {e}")
                
                if market_data:
                    if is_buy:
                        # BUY orders: use ask price for immediate execution
                        limit_price = Price(float(market_data.ask.value))
                        self._logger.info(f"Using ask price {limit_price.value} for BUY limit order on {pair_str}")
                    else:
                        # SELL orders: use bid price for immediate execution
                        limit_price = Price(float(market_data.bid.value))
                        self._logger.info(f"Using bid price {limit_price.value} for SELL limit order on {pair_str}")
                else:
                    raise ValueError(f"Cannot create limit order: no market data available for {pair_str}")
            
            if decision.get('stop_loss'):
                stop_loss_price = Price(decision['stop_loss'])
            if decision.get('take_profit'):
                take_profit_price = Price(decision['take_profit'])
            
            command = PlaceTradeCommand(
                pair=TradingPair.from_symbol(pair_str),
                side=OrderSide.BUY if action == 'BUY' else OrderSide.SELL,
                quantity=Quantity(quantity_float),
                order_type=OrderType.LIMIT,
                limit_price=limit_price,
                stop_loss=stop_loss_price,
                take_profit=take_profit_price,
                confidence=decision.get('confidence', 0.0),
                notes=decision.get('reasoning', ''),
                strategy_id=decision.get('turtle_system', 'Turtle Trading')
            )
            
            result = await self._command_bus.execute(command)
            
            # Trade execution logging
            # Check result status - TradeExecutionResult has 'status' attribute
            if result and hasattr(result, 'status') and result.status.value == "SUCCESS":
                # Handle both Price object, float, or string (defensive)
                executed_price = None
                if hasattr(result, 'executed_price') and result.executed_price:
                    if hasattr(result.executed_price, 'value'):
                        executed_price = float(result.executed_price.value)
                    elif isinstance(result.executed_price, (int, float)):
                        executed_price = float(result.executed_price)
                    elif isinstance(result.executed_price, str):
                        try:
                            executed_price = float(result.executed_price)
                        except (ValueError, TypeError):
                            self._logger.warning(
                                f"Could not parse executed_price: {result.executed_price}"
                            )
                
                if executed_price is None:
                    self._logger.warning(f"Trade executed but no execution price available for {pair_str}")
                    executed_price = decision.get('entry') or 0.0
                
                self._output.trade(action, pair_str, quantity_float, executed_price, 'LIMIT', 'executed'
                )
            else:
                # Failed trade - use attempted entry price if available, otherwise None
                attempted_price = decision.get('entry')
                self._output.trade(action, pair_str, quantity_float, attempted_price if attempted_price else 0.0, 'LIMIT', 'failed'
                )
                
        except Exception as e:
            error_msg = f"Trade execution error: {type(e).__name__}: {str(e)}"
            self._output.error(error_msg)
            self._logger.error(
                f"Trade execution failed for {pair_str if 'pair_str' in locals() else 'unknown pair'}",
                error_type=type(e).__name__,
                error_message=str(e),
                exc_info=True
            )
    
    async def _cleanup_stale_positions(self) -> None:
        """Clean up stale positions that aren't Donchian trading candidates.
        
        Removes positions that:
        1. Don't have actual balance on exchange
        2. Aren't in configured trading pairs (not Donchian candidates)
        """
        try:
            from godzillabot.core.utils.asset_utils import get_base_asset
            
            # Get position repository from portfolio handler
            if not self._portfolio_handler or not hasattr(self._portfolio_handler, '_position_repo'):
                # Can't access position repo, skip cleanup
                self._logger.debug("Cannot access position repository for cleanup")
                return
            
            position_repo = self._portfolio_handler._position_repo
            
            # Get all open positions from database
            open_positions = await position_repo.find_open_positions()
            
            if not open_positions:
                return
            
            # Get actual exchange balances
            try:
                exchange_balances = await self._exchange_service.get_balance()
            except Exception as e:
                self._logger.warning(f"Failed to get exchange balances for cleanup: {e}")
                return
            
            # Get configured trading pairs (Donchian candidates)
            configured_pairs = set(self._settings.trading.pairs)
            
            # Track cleaned positions
            cleaned_count = 0
            
            for position in open_positions:
                asset = position.asset
                base_asset = get_base_asset(asset)
                
                # Check if position has actual balance on exchange
                # Check both base asset and any staked variants
                has_balance = False
                balance_amount = 0.0
                
                # Check base asset balance
                if base_asset in exchange_balances:
                    balance_amount = exchange_balances[base_asset]
                    if balance_amount > 0.001:  # Small tolerance for rounding
                        has_balance = True
                
                # Check staked variants
                if not has_balance:
                    for exchange_asset, balance in exchange_balances.items():
                        if get_base_asset(exchange_asset) == base_asset and balance > 0.001:
                            balance_amount = balance
                            has_balance = True
                            break
                
                # Check if asset is in configured trading pairs (Donchian candidate)
                pair_symbol = f"{base_asset}/USD"
                is_trading_candidate = pair_symbol in configured_pairs
                
                # Close position if: no balance AND not a trading candidate
                if not has_balance and not is_trading_candidate:
                    # Mark position as closed
                    position.is_closed = True
                    position.exit_price = position.entry_price  # Use entry price as exit (no actual trade)
                    position.closed_at = datetime.now()
                    
                    # Save closed position
                    await position_repo.update(position)
                    
                    cleaned_count += 1
                    # Log individual cleanup at debug level to avoid cluttering console
                    self._logger.debug(
                        f"Closed stale position: {asset} "
                        f"(No balance: {balance_amount:.6f}, Not in trading pairs)"
                    )
                elif not has_balance and is_trading_candidate:
                    # Position has no balance but is a trading candidate - might be a future position
                    # Log but don't close (could be a position we're about to open)
                    self._logger.debug(
                        f"Position {asset} has no balance but is a trading candidate - keeping"
                    )
            
            # Only log summary if positions were cleaned (keep console clean)
            if cleaned_count > 0:
                self._logger.debug(
                    f"{Colors.CLEANUP}[Cleanup]{Colors.RESET} "
                    f"Cleaned up {cleaned_count} stale position(s)"
                )
                
        except Exception as e:
            # Don't fail position monitoring if cleanup fails
            self._logger.warning(f"Failed to cleanup stale positions: {e}")
    
    async def _monitor_positions(self) -> None:
        """Position monitoring with visual display."""
        try:
            # Clean up stale positions before monitoring
            await self._cleanup_stale_positions()
            
            # Get portfolio status with timeout
            # Use portfolio_timeout since portfolio status involves multiple Kraken API calls for cost basis
            portfolio_status = await asyncio.wait_for(
                self._get_portfolio_status(),
                timeout=self._config.portfolio_timeout
            )
            
            if portfolio_status:
                # Portfolio logging
                self._output.portfolio(
                    total_value=float(portfolio_status.total_value.amount),
                    pnl=float(portfolio_status.total_unrealized_pnl.amount),
                    positions=len(portfolio_status.positions)
                )
                
                # Display detailed portfolio if there are positions
                if portfolio_status.positions:
                    self._display_portfolio(portfolio_status)
                    
                    # Call the position monitoring use case for alerts with timeout
                    from godzillabot.application.use_cases.monitor_positions import PositionMonitoringRequest
                    request = PositionMonitoringRequest()
                    alerts = await asyncio.wait_for(
                        self._monitor_positions_use_case.execute(request),
                        timeout=self._config.analysis_timeout
                    )
                    
                    # Handle any alerts - close positions if needed
                    for alert in alerts:
                        if alert.recommended_action == "CLOSE":
                            self._output.warning(
                                f"{Colors.WARNING}[Position Alert]{Colors.RESET} {alert.message}"
                            )
                            # Close the position with timeout
                            try:
                                await asyncio.wait_for(
                                    self._close_position_for_alert(alert),
                                    timeout=self._config.trade_execution_timeout
                                )
                            except asyncio.TimeoutError:
                                self._logger.error(f"Timeout closing position for alert: {alert.asset}")
                            except Exception as close_error:
                                self._logger.error(f"Failed to close position for alert: {close_error}")
                        else:
                            self._output.info(f"{Colors.INFO}[Position Alert]{Colors.RESET} {alert.message}")
            
            self._state_machine.transition_to(TradingState.IDLE, "Monitoring complete")
            
        except asyncio.TimeoutError:
            self._output.error(f"Position monitoring timeout (>{self._config.portfolio_timeout}s)")
            self._state_machine.transition_to(TradingState.IDLE, "Monitoring timeout")
        except Exception as e:
            self._output.error(f"Position monitoring error: {str(e)}")
            self._state_machine.transition_to(TradingState.IDLE, f"Monitoring error: {str(e)}")
    
    def _display_portfolio(self, portfolio_status) -> None:
        """Display portfolio."""
        # Use the portfolio display formatting
        formatted_display = portfolio_status.format_for_display()
        
        # Display with visual partitioning
        self._output.info("")
        self._output.info("[CURRENT PORTFOLIO]")
        self._output.info("=" * 60)
        self._output.info(formatted_display)
        self._output.info("=" * 60)
        self._output.info("")
    
    async def _get_portfolio_status(self):
        """Get portfolio status with accurate cost basis.
        
        Note: Timeout is handled at the call site to avoid nested timeout conflicts.
        """
        if self._portfolio_handler:
            from godzillabot.application.queries.portfolio_status import PortfolioQuery
            query = PortfolioQuery(
                include_closed_positions=False,
                base_currency="USD"
            )
            # No timeout wrapper here - handled at call site to avoid nested timeout conflicts
            return await self._portfolio_handler.handle(query)
        else:
            # Fallback to regular portfolio status
            from godzillabot.application.queries.portfolio_status import PortfolioQuery
            query = PortfolioQuery(
                include_closed_positions=False,
                base_currency="USD"
            )
            # No timeout wrapper here - handled at call site to avoid nested timeout conflicts
            return await self._query_bus.execute(query)
    
    async def _handle_cycle_error(self, error: Exception) -> None:
        """Error handling with visual feedback."""
        self._context.consecutive_errors += 1
        
        # Error logging
        self._output.error(f"Cycle error ({type(error).__name__}): {str(error)}")
        
        if self._context.consecutive_errors >= self._config.max_consecutive_errors:
            self._output.system(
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
                asset=asset,
                reason=alert.alert_type
            )
            
            result = await self._command_bus.execute(command)
            
            if result and hasattr(result, 'success') and result.success:
                self._output.info(
                    f"{Colors.SUCCESS}[Position Closed]{Colors.RESET} "
                    f"{asset} closed due to {alert.alert_type}"
                )
            else:
                self._logger.warning(f"Failed to close position for {asset}")
                
        except Exception as e:
            self._logger.error(f"Error closing position for alert: {e}")
    
    async def _wait_for_next_cycle(self) -> None:
        """Wait before next cycle with asset discovery during wait period."""
        # Use market_data_interval (hourly) as the main cycle interval
        # Each cycle includes: market data → market analysis → Turtle Trading signals → execution → position monitoring
        # Position monitoring happens every cycle, but market analysis only happens hourly
        cycle_interval = self._config.market_data_interval  # 3600 seconds (1 hour)
        
        # Use proper cycle logging with consistent formatting
        self._output.cycle_wait(self._context.cycle_number, cycle_interval)
        
        # Run Turtle Trading asset discovery during wait period
        # This discovers superior entry candidates without blocking the trading cycle
        discovery_task = None
        try:
            if hasattr(self, '_turtle_discovery_service') and self._turtle_discovery_service:
                # Get current trading pairs to exclude from discovery
                # Also exclude accumulation-only pairs (e.g., BTC/USD)
                current_pairs = set(self._settings.trading.pairs) | self.EXCLUDED_TRADING_PAIRS
                
                # Run discovery in background (non-blocking) with timeout
                discovery_task = asyncio.create_task(
                    asyncio.wait_for(
                        self._turtle_discovery_service.discover_candidates_during_wait(
                            wait_duration_seconds=cycle_interval,
                            exclude_pairs=current_pairs,
                            current_trading_pairs=self._settings.trading.pairs
                        ),
                        timeout=cycle_interval - 60  # Timeout 1 minute before cycle ends
                    )
                )
        except Exception as e:
            self._logger.warning(f"Failed to start discovery task: {e}")
            discovery_task = None
        
        # Wait for cycle interval (discovery runs concurrently)
        try:
            await asyncio.sleep(cycle_interval)
        except asyncio.CancelledError:
            # Cancel discovery task if cycle is cancelled
            if discovery_task and not discovery_task.done():
                discovery_task.cancel()
            raise
        
        # Wait for discovery to complete (should be done by now)
        if discovery_task:
            try:
                suitable_candidates = await asyncio.wait_for(discovery_task, timeout=10.0)
                
                # CRITICAL: Reload settings if new pairs were added
                # Discovery service automatically adds suitable candidates to config.json
                # Reload settings to make them immediately available for purchase decisions
                if suitable_candidates:
                    # Get config file path from discovery service if available
                    config_file = getattr(self._turtle_discovery_service, '_config_file', 'config.json')
                    
                    from godzillabot.shared.config import ConfigLoader
                    config_loader = ConfigLoader()
                    
                    # Small delay to ensure file write is complete
                    await asyncio.sleep(0.1)
                    
                    try:
                        updated_settings = config_loader.load_from_file(config_file)
                        
                        # Update settings in orchestrator
                        self._settings = updated_settings
                        
                        newly_added_count = len(updated_settings.trading.pairs) - len(current_pairs)
                        if newly_added_count > 0:
                            self._logger.info(
                                f"{Colors.SUCCESS}[Discovery]{Colors.RESET} "
                                f"Reloaded settings - {len(updated_settings.trading.pairs)} trading pairs now available "
                                f"({newly_added_count} newly added)"
                            )
                    except Exception as e:
                        self._logger.warning(f"Failed to reload settings after discovery: {e}")
                        # Continue with existing settings - pairs will be available next cycle
                        
            except asyncio.TimeoutError:
                self._logger.warning("Asset discovery still running after cycle wait, cancelling...")
                if discovery_task and not discovery_task.done():
                    discovery_task.cancel()
            except asyncio.CancelledError:
                # Discovery was cancelled - this is fine
                pass
            except Exception as e:
                # Don't let discovery errors block trading cycle
                self._logger.warning(f"Asset discovery error during wait: {e}")
                if discovery_task and not discovery_task.done():
                    discovery_task.cancel()
    
    async def _run_price_polling(self) -> None:
        """High-frequency price polling for immediate profit-taking on price spikes.
        
        Runs continuously in the background, checking prices every few seconds.
        If price spikes into profit range unexpectedly, immediately closes position.
        This allows capturing profits from sudden price movements that occur
        between regular trading cycle intervals.
        
        Automatically restarts on errors to ensure continuous operation.
        """
        from godzillabot.core.utils.asset_utils import get_base_asset
        
        consecutive_errors = 0
        max_consecutive_errors = 10
        
        while self._running:
            try:
                # Check prices immediately, then sleep before next check
                # This ensures we catch price spikes right away, not after waiting
                
                # Skip if we don't have required services
                if not self._portfolio_handler or not hasattr(self._portfolio_handler, '_position_repo'):
                    # Wait before retrying if services not available
                    await asyncio.sleep(self._config.price_polling_interval)
                    continue
                
                position_repo = self._portfolio_handler._position_repo
                
                # Get all open positions
                try:
                    open_positions = await asyncio.wait_for(
                        position_repo.find_open_positions(),
                        timeout=self._config.database_timeout
                    )
                except Exception as e:
                    consecutive_errors += 1
                    self._logger.debug(f"Price polling: Failed to get positions: {e} (error {consecutive_errors}/{max_consecutive_errors})")
                    if consecutive_errors >= max_consecutive_errors:
                        self._logger.error(f"Price polling: Too many consecutive errors, waiting longer before retry")
                        await asyncio.sleep(self._config.price_polling_interval * 5)
                        consecutive_errors = 0
                    else:
                        await asyncio.sleep(self._config.price_polling_interval)
                    continue
                
                # Reset error count on success
                consecutive_errors = 0
                
                if not open_positions:
                    # No positions to monitor - wait before next check
                    await asyncio.sleep(self._config.price_polling_interval)
                    continue
                
                # Check each position for profit spikes
                for position in open_positions:
                    try:
                        # Skip excluded pairs (e.g., BTC/USD accumulation-only)
                        base_asset = get_base_asset(position.asset)
                        pair_symbol = f"{base_asset}/USD"
                        if pair_symbol in self.EXCLUDED_TRADING_PAIRS:
                            continue
                        
                        # Get current market price directly from exchange (fresh data)
                        quote_currency = 'USD'
                        pair = TradingPair(base_asset, quote_currency)
                        
                        try:
                            # Fetch fresh market data from exchange
                            market_data = await asyncio.wait_for(
                                self._exchange_service.get_market_data(pair),
                                timeout=self._config.exchange_timeout
                            )
                            
                            if not market_data or not market_data.last:
                                continue
                            
                            current_price = float(market_data.last.value)
                            
                            # Check if price has spiked into profit range
                            # Priority 1: Take profit target reached
                            if position.take_profit and current_price >= position.take_profit.value:
                                # Immediate profit-taking - price spiked to or above target
                                profit_pct = ((current_price - position.entry_price.value) / position.entry_price.value) * 100
                                
                                self._logger.info(
                                    f"{Colors.SUCCESS}[Price Spike]{Colors.RESET} "
                                    f"{position.asset}: ${current_price:.4f} >= Take Profit ${position.take_profit.value:.4f} "
                                    f"(+{profit_pct:.1f}%) - Closing immediately"
                                )
                                
                                # Close position immediately
                                await self._close_position_for_profit_spike(position, current_price, "TAKE_PROFIT_REACHED")
                                continue
                            
                            # Priority 2: Unexpected profit spike (price significantly above entry but below take_profit)
                            # This catches unexpected spikes that might reverse quickly
                            entry_price = float(position.entry_price.value)
                            profit_pct = ((current_price - entry_price) / entry_price) * 100
                            
                            # If price is 10%+ above entry and we don't have a take_profit set, consider closing
                            # Or if price is 5%+ above take_profit threshold (unexpected spike)
                            if profit_pct >= 10.0:
                                if not position.take_profit:
                                    # No take_profit set but we're up 10%+ - take profits
                                    self._logger.info(
                                        f"{Colors.SUCCESS}[Profit Spike]{Colors.RESET} "
                                        f"{position.asset}: ${current_price:.4f} (+{profit_pct:.1f}%) "
                                        f"- No take_profit set, closing to lock profits"
                                    )
                                    await self._close_position_for_profit_spike(position, current_price, "PROFIT_SPIKE_NO_TARGET")
                                elif current_price >= position.take_profit.value * 1.05:
                                    # Price is 5%+ above take_profit - unexpected spike, take profits
                                    self._logger.info(
                                        f"{Colors.SUCCESS}[Unexpected Spike]{Colors.RESET} "
                                        f"{position.asset}: ${current_price:.4f} (+{profit_pct:.1f}%) "
                                        f"- 5%+ above take_profit, closing to lock profits"
                                    )
                                    await self._close_position_for_profit_spike(position, current_price, "UNEXPECTED_PROFIT_SPIKE")
                            
                        except asyncio.TimeoutError:
                            self._logger.debug(f"Price polling: Timeout fetching price for {position.asset}")
                            continue
                        except Exception as e:
                            self._logger.debug(f"Price polling: Error checking {position.asset}: {e}")
                            continue
                            
                    except Exception as e:
                        self._logger.debug(f"Price polling: Error processing position {position.asset}: {e}")
                        continue
                
                # Sleep AFTER checking all positions (not before)
                # This ensures immediate checks on startup and after each cycle
                await asyncio.sleep(self._config.price_polling_interval)
                        
            except asyncio.CancelledError:
                # Task was cancelled - exit gracefully
                self._logger.info("Price polling task cancelled")
                break
            except Exception as e:
                # Don't let errors stop price polling - log and continue
                consecutive_errors += 1
                self._logger.warning(f"Price polling error ({consecutive_errors}/{max_consecutive_errors}): {e}")
                if consecutive_errors >= max_consecutive_errors:
                    self._logger.error(f"Price polling: Too many consecutive errors, waiting longer before retry")
                    await asyncio.sleep(self._config.price_polling_interval * 5)
                    consecutive_errors = 0
                else:
                    await asyncio.sleep(self._config.price_polling_interval)  # Wait before retrying
    
    async def _run_price_monitoring(self) -> None:
        """Periodic price monitoring with clean display every 15 minutes.
        
        Displays current prices for all configured trading pairs in a clean format.
        This provides visibility into market movements between trading cycles.
        
        Automatically restarts on errors to ensure continuous operation.
        """
        consecutive_errors = 0
        max_consecutive_errors = 5
        
        while self._running:
            try:
                # Wait for the monitoring interval before first check
                await asyncio.sleep(self._config.price_monitoring_interval)
                
                if not self._running:
                    break
                
                # Get all configured trading pairs
                if not self._settings.trading.pairs:
                    continue
                
                all_pairs = [TradingPair.from_symbol(pair) for pair in self._settings.trading.pairs]
                
                # Fetch current market data for all pairs
                market_data_dict = {}
                for pair in all_pairs:
                    try:
                        # Fetch with timeout
                        data = await asyncio.wait_for(
                            self._exchange_service.get_market_data(pair),
                            timeout=self._config.exchange_timeout
                        )
                        if data:
                            # Save to repository
                            await asyncio.wait_for(
                                self._market_data_repo.save(data),
                                timeout=self._config.database_timeout
                            )
                            market_data_dict[str(pair)] = data
                    except asyncio.TimeoutError:
                        self._logger.debug(f"Timeout fetching price for {pair} during monitoring")
                        continue
                    except Exception as e:
                        self._logger.debug(f"Failed to fetch price for {pair} during monitoring: {e}")
                        continue
                
                # Reset error count on success
                consecutive_errors = 0
                
                # Display prices in clean format
                if market_data_dict:
                    self._output.info("")
                    self._output.info(f"{Colors.INFO}[Price Monitoring]{Colors.RESET} Updated {len(market_data_dict)} pairs")
                    for pair_str, data in sorted(market_data_dict.items()):
                        self._output.market_price(
                            pair_str,
                            float(data.last.value),
                            float(data.calculate_spread_percentage().value)
                        )
                    self._output.info("")
                
            except asyncio.CancelledError:
                # Task was cancelled - exit gracefully
                self._logger.info("Price monitoring task cancelled")
                break
            except Exception as e:
                # Don't let errors stop price monitoring - log and continue
                consecutive_errors += 1
                self._logger.warning(f"Price monitoring error ({consecutive_errors}/{max_consecutive_errors}): {e}")
                if consecutive_errors >= max_consecutive_errors:
                    self._logger.error(f"Price monitoring: Too many consecutive errors, waiting longer before retry")
                    await asyncio.sleep(self._config.price_monitoring_interval * 2)
                    consecutive_errors = 0
                else:
                    # Wait before retrying
                    await asyncio.sleep(self._config.price_monitoring_interval)
    
    async def _close_position_for_profit_spike(
        self,
        position,
        current_price: float,
        reason: str
    ) -> None:
        """Close position immediately due to profit spike.
        
        Args:
            position: Position to close
            current_price: Current market price
            reason: Reason for closing (TAKE_PROFIT_REACHED, PROFIT_SPIKE_NO_TARGET, etc.)
        """
        try:
            from godzillabot.core.utils.asset_utils import get_base_asset
            
            asset = position.asset
            base_asset = get_base_asset(asset)
            
            command = ClosePositionCommand(
                asset=asset,
                reason=reason
            )
            
            result = await asyncio.wait_for(
                self._command_bus.execute(command),
                timeout=self._config.trade_execution_timeout
            )
            
            if result and hasattr(result, 'success') and result.success:
                profit_pct = ((current_price - position.entry_price.value) / position.entry_price.value) * 100
                self._output.info(
                    f"{Colors.SUCCESS}[Profit Locked]{Colors.RESET} "
                    f"{asset} closed at ${current_price:.4f} (+{profit_pct:.1f}%) - {reason}"
                )
            else:
                self._logger.warning(f"Failed to close position {asset} for profit spike")
                
        except asyncio.TimeoutError:
            self._logger.error(f"Timeout closing position {position.asset} for profit spike")
        except Exception as e:
            self._logger.error(f"Error closing position {position.asset} for profit spike: {e}")