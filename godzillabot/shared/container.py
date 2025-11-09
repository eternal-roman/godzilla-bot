"""Dependency injection container with all GodzillaBot features integrated."""

import asyncio
from typing import Dict, Any, Type, TypeVar, Optional, Callable, List
from decimal import Decimal
from enum import Enum
from dataclasses import dataclass

# Core services
from godzillabot.core.services.cost_basis_calculator import CostBasisCalculator
from godzillabot.core.services.portfolio_calculator import PortfolioValueCalculator
from godzillabot.core.services.fee_calculator import KrakenFeeService
from godzillabot.core.balance import TradingLedger

# Application services (removed unused services - ExecuteTradeUseCase handles order execution directly)

# Infrastructure
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.infrastructure.persistence.sqlite.database import Database
from godzillabot.infrastructure.logging import (
    setup_logging, 
    StructuredLogger, 
    TradingOutput
)
from godzillabot.infrastructure.validation.calculation_validator import CalculationValidator
from godzillabot.infrastructure.services.asset_discovery_service import AssetDiscoveryService

# AI services removed - using Turtle Trading Strategy

# Repositories
from godzillabot.infrastructure.persistence.sqlite import (
    SQLiteTradeRepository,
    SQLitePositionRepository, 
    SQLiteMarketDataRepository,
    SQLiteBalanceRepository,
    SQLiteTransactionRepository
)
from godzillabot.core.repositories import (
    TradeRepository,
    PositionRepository,
    MarketDataRepository,
    BalanceRepository,
    TransactionRepository
)

# Exchange adapters
from godzillabot.infrastructure.exchanges.kraken_adapter import KrakenExchangeAdapter
from godzillabot.infrastructure.exchanges.paper_trading_adapter import PaperTradingAdapter

# Use cases and queries
from godzillabot.application.use_cases.analyze_market import AnalyzeMarketUseCase
from godzillabot.application.use_cases.execute_trade import ExecuteTradeUseCase
from godzillabot.application.use_cases.monitor_positions import MonitorPositionsUseCase
# Use the unified PortfolioHandler (cost basis functionality is built-in)
from godzillabot.application.queries.portfolio_status import PortfolioHandler

# Configuration
from godzillabot.shared.config import Settings, ConfigLoader
from godzillabot.shared.trading_constants import TradingConstants

# Orchestration
from godzillabot.application.orchestration.trading_cycle import TradingCycleOrchestrator
# MarketDataService removed - not used (DonchianChannelsService handles OHLCV data directly)
# Turtle Trading Strategy
from godzillabot.infrastructure.analysis.donchian_service import DonchianChannelsService
from godzillabot.infrastructure.analysis.rsi_service import RSIService
from godzillabot.infrastructure.analysis.macd_service import MACDService
from godzillabot.application.services.turtle_trading_strategy import TurtleTradingStrategy
from godzillabot.application.services.candidate_discovery_service import CandidateDiscoveryService
from godzillabot.application.use_cases.evaluate_candidates import EvaluateCandidatesUseCase


T = TypeVar('T')


class ServiceLifetime(Enum):
    """Service lifetime management."""
    SINGLETON = "singleton"
    TRANSIENT = "transient"
    SCOPED = "scoped"


@dataclass
class ServiceDescriptor:
    """Describes a service registration."""
    interface: Type
    implementation: Optional[Type] = None
    factory: Optional[Callable] = None
    lifetime: ServiceLifetime = ServiceLifetime.TRANSIENT
    instance: Optional[Any] = None


class DIContainer:
    """Dependency injection container for service management."""
    
    def __init__(self):
        """Initialize empty container."""
        self._instances: Dict[Type, Any] = {}
        self._singletons: Dict[Type, Any] = {}
        self._factories: Dict[Type, Callable[[], Any]] = {}
        self._transients: Dict[Type, Type] = {}
        self._cleanup_hooks: List[Callable[[], Any]] = []
    
    def register_instance(self, interface: Type[T], instance: T) -> None:
        """Register a specific instance."""
        self._instances[interface] = instance
    
    def register_singleton(
        self, 
        interface: Type[T], 
        implementation: Optional[Type[T]] = None,
        factory: Optional[Callable[[], T]] = None
    ) -> None:
        """Register a singleton service."""
        if factory:
            self._factories[interface] = factory
        else:
            impl = implementation or interface
            self._singletons[interface] = impl
    
    def register_transient(
        self, 
        interface: Type[T], 
        implementation: Optional[Type[T]] = None
    ) -> None:
        """Register a transient service."""
        impl = implementation or interface
        self._transients[interface] = impl
    
    def get(self, interface: Type[T]) -> T:
        """Get service instance."""
        # Check instances first
        if interface in self._instances:
            return self._instances[interface]
        
        # Check factories
        if interface in self._factories:
            if interface not in self._instances:
                self._instances[interface] = self._factories[interface]()
            return self._instances[interface]
        
        # Check singletons
        if interface in self._singletons:
            if interface not in self._instances:
                impl_class = self._singletons[interface]
                self._instances[interface] = self._create_instance(impl_class)
            return self._instances[interface]
        
        # Check transients
        if interface in self._transients:
            impl_class = self._transients[interface]
            return self._create_instance(impl_class)
        
        # Try to create directly
        try:
            return self._create_instance(interface)
        except Exception as e:
            interface_name = getattr(interface, '__name__', str(interface))
            raise ValueError(f"Service not registered: {interface_name}: {e}")
    
    def _create_instance(self, cls: Type[T]) -> T:
        """Create instance with dependency injection."""
        import inspect
        
        try:
            # Get constructor signature
            sig = inspect.signature(cls.__init__)
            params = list(sig.parameters.values())[1:]  # Skip 'self'
            
            # Resolve dependencies
            kwargs = {}
            for param in params:
                if param.annotation != inspect.Parameter.empty:
                    try:
                        kwargs[param.name] = self.get(param.annotation)
                    except:
                        if param.default != inspect.Parameter.empty:
                            kwargs[param.name] = param.default
                        else:
                            # Skip parameter if we can't resolve it
                            pass
            
            return cls(**kwargs)
        except Exception as e:
            # Fallback to no-args constructor
            return cls()
    
    def resolve(self, interface: Type[T]) -> T:
        """Alias for get method for backward compatibility."""
        return self.get(interface)
    
    def is_registered(self, interface: Type[T]) -> bool:
        """Check if service is registered."""
        return (interface in self._instances or 
                interface in self._factories or 
                interface in self._singletons or 
                interface in self._transients)
    
    def register_scoped(self, interface: Type[T], implementation: Optional[Type[T]] = None) -> None:
        """Register a scoped service (treated as singleton for now)."""
        self.register_singleton(interface, implementation)
    
    def create_scope(self) -> 'DIContainer':
        """Create a new scoped container."""
        # For simplicity, return a new container with same registrations
        new_container = DIContainer()
        new_container._singletons = self._singletons.copy()
        new_container._factories = self._factories.copy()
        new_container._transients = self._transients.copy()
        return new_container
    
    def clear_scoped(self) -> None:
        """Clear scoped instances (no-op for this simple implementation)."""
        # In a full implementation, this would clear scoped instances
        pass
    
    def add_cleanup_hook(self, cleanup_func: Callable[[], Any]) -> None:
        """Add a cleanup function to be called during container disposal."""
        self._cleanup_hooks.append(cleanup_func)
    
    async def dispose(self) -> None:
        """Dispose of all managed resources and cleanup singletons."""
        # Run cleanup hooks first
        for cleanup_hook in self._cleanup_hooks:
            try:
                if asyncio.iscoroutinefunction(cleanup_hook):
                    await cleanup_hook()
                else:
                    cleanup_hook()
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Cleanup hook failed: {e}")
        
        # Close exchange services
        for interface, instance in self._instances.items():
            if hasattr(instance, 'close') and callable(getattr(instance, 'close')):
                try:
                    close_method = getattr(instance, 'close')
                    if asyncio.iscoroutinefunction(close_method):
                        await close_method()
                    else:
                        close_method()
                except Exception as e:
                    import logging
                    logging.getLogger(__name__).warning(f"Failed to close {interface.__name__}: {e}")
        
        # Clear all instances
        self._instances.clear()


def create_integrated_container(config_file: str = "config.json", mode: str = "dry_run") -> DIContainer:
    """Create fully integrated container with all GodzillaBot features.
    
    Args:
        config_file: Configuration file path
        
    Returns:
        Configured DI container with all services
    """
    container = DIContainer()
    
    # Load configuration
    config_loader = ConfigLoader()
    try:
        # Load from file first, then merge with environment variables
        file_settings = config_loader.load_from_file(config_file)
        settings = config_loader.load()  # This merges file + env overrides
    except FileNotFoundError:
        settings = config_loader.load()  # Use defaults with env overrides
    
    # Register core configuration
    container.register_instance(Settings, settings)
    container.register_instance(ConfigLoader, config_loader)
    
    # Register trading constants (centralized configuration)
    trading_constants = TradingConstants(settings)
    container.register_instance(TradingConstants, trading_constants)
    
    # Register infrastructure
    container.register_singleton(AsyncEventBus)
    
    # Create and initialize database
    def create_database():
        db = Database("data/godzillabot.db")
        # Note: Database will be initialized when first used
        return db
    
    container.register_singleton(Database, factory=create_database)
    
    # Register logging infrastructure
    def create_trading_output():
        console_logger = StructuredLogger("godzillabot.console")
        return TradingOutput(console_logger)
    
    container.register_singleton(TradingOutput, factory=create_trading_output)
    
    # Register repositories
    container.register_singleton(TradeRepository, SQLiteTradeRepository)
    container.register_singleton(PositionRepository, SQLitePositionRepository)
    container.register_singleton(MarketDataRepository, SQLiteMarketDataRepository)
    container.register_singleton(BalanceRepository, SQLiteBalanceRepository)
    container.register_singleton(TransactionRepository, SQLiteTransactionRepository)
    
    # Register core domain services
    container.register_singleton(CostBasisCalculator)
    container.register_singleton(PortfolioValueCalculator)
    
    # Register fee service with appropriate volume tier
    def create_fee_service():
        # Default to Tier 0 (new account), could be loaded from config
        return KrakenFeeService(
            current_30_day_volume=Decimal('0'),  # Start at Tier 0
            default_order_type='taker',
            fee_weighting=Decimal('2.0')  # 2x weighting for conservative fee estimation
        )
    
    container.register_singleton(KrakenFeeService, factory=create_fee_service)
    
    # Register balance management
    container.register_singleton(TradingLedger)
    
    # BalanceSyncService and TransactionSyncService removed - not used in Turtle Trading flow
    # ExecuteTradeUseCase handles transactions directly through TradingLedger
    
    # Register validation framework
    container.register_singleton(CalculationValidator)
    
    # Register Turtle Trading Strategy
    def create_donchian_service():
        """Create Donchian Channels service."""
        market_data_repo = container.get(MarketDataRepository)
        exchange_service = container.get('ExchangeService')
        return DonchianChannelsService(
            market_data_repo=market_data_repo,
            exchange_service=exchange_service
        )
    
    def create_rsi_service():
        """Create RSI service."""
        market_data_repo = container.get(MarketDataRepository)
        exchange_service = container.get('ExchangeService')
        return RSIService(
            market_data_repo=market_data_repo,
            exchange_service=exchange_service
        )
    
    def create_macd_service():
        """Create MACD service."""
        market_data_repo = container.get(MarketDataRepository)
        exchange_service = container.get('ExchangeService')
        return MACDService(
            market_data_repo=market_data_repo,
            exchange_service=exchange_service
        )
    
    def create_turtle_strategy():
        """Create Turtle Trading Strategy with RSI and MACD."""
        donchian_service = container.get(DonchianChannelsService)
        rsi_service = container.get(RSIService)
        macd_service = container.get(MACDService)
        return TurtleTradingStrategy(
            donchian_service=donchian_service,
            rsi_service=rsi_service,
            macd_service=macd_service
        )
    
    container.register_singleton(DonchianChannelsService, factory=create_donchian_service)
    container.register_singleton(RSIService, factory=create_rsi_service)
    container.register_singleton(MACDService, factory=create_macd_service)
    container.register_singleton(TurtleTradingStrategy, factory=create_turtle_strategy)
    
    # Update AnalyzeMarketUseCase to use Turtle Trading Strategy
    def create_analyze_market_use_case():
        """Create market analysis use case with Turtle Trading Strategy."""
        market_data_repo = container.get(MarketDataRepository)
        turtle_strategy = container.get(TurtleTradingStrategy)
        return AnalyzeMarketUseCase(
            market_data_repo=market_data_repo,
            turtle_strategy=turtle_strategy
        )
    
    container.register_singleton(AnalyzeMarketUseCase, factory=create_analyze_market_use_case)
    
    # Register Candidate Discovery Service
    def create_candidate_discovery_service():
        return CandidateDiscoveryService(
            max_candidates_per_evaluation=10,
            evaluation_cache_minutes=60
        )
    
    container.register_singleton(CandidateDiscoveryService, factory=create_candidate_discovery_service)
    
    # Register Evaluate Candidates Use Case
    def create_evaluate_candidates_use_case():
        return EvaluateCandidatesUseCase(
            candidate_service=container.get(CandidateDiscoveryService),
            analyze_market=container.get(AnalyzeMarketUseCase)
        )
    
    container.register_singleton(EvaluateCandidatesUseCase, factory=create_evaluate_candidates_use_case)
    
    # Register exchange service - ALL modes use real Kraken with API keys
    def create_exchange_service():
        # Validate API keys are available for ALL modes
        api_key = settings.exchange.api_key
        api_secret = settings.exchange.api_secret
        
        if not api_key or not api_secret:
            raise ValueError(f"Kraken API credentials required for {mode} mode. All modes use real market data.")
        
        # Create real Kraken adapter
        real_exchange = KrakenExchangeAdapter(
            api_key, 
            api_secret,
            timeout=settings.exchange.timeout
        )
        
        if mode == "live":
            # Live trading with real money
            return real_exchange
        elif mode == "dry_run":
            # Paper trading with live data (simulated execution)
            return PaperTradingAdapter(real_exchange)
        elif mode == "backtest":
            # Backtesting with live data (simulated execution + historical context)
            return PaperTradingAdapter(real_exchange)
        else:
            raise ValueError(f"Invalid trading mode: {mode}")
    
    container.register_singleton('ExchangeService', factory=create_exchange_service)
    
    # OrderExecutionService removed - ExecuteTradeUseCase handles order execution directly
    
    # Register asset discovery service early to avoid circular dependencies
    def create_asset_discovery_service():
        try:
            market_data_repo = container.get(MarketDataRepository)
            exchange_service = container.get('ExchangeService')
            config_loader = container.get(ConfigLoader)
            logger = StructuredLogger("godzillabot.asset_discovery")
            
            logger.debug("Creating AssetDiscoveryService with all dependencies")
            service = AssetDiscoveryService(
                market_data_repo=market_data_repo,
                exchange_service=exchange_service,
                config_loader=config_loader,
                config_file=config_file,  # Use same config file as container
                logger=logger
            )
            logger.debug("AssetDiscoveryService created successfully")
            return service
        except Exception as e:
            logger.error(f"Failed to create AssetDiscoveryService: {e}")
            raise
    
    container.register_singleton(AssetDiscoveryService, factory=create_asset_discovery_service)
    
    # Register portfolio query handler with cost basis support
    def create_portfolio_handler():
        position_repo = container.get(PositionRepository)
        market_data_repo = container.get(MarketDataRepository)
        cost_basis_calculator = container.get(CostBasisCalculator)
        exchange_service = container.get('ExchangeService')
        
        # Real trade history function that reads from transactions and trades tables
        async def get_trade_history(asset: str):
            """Get trade history from database for cost basis calculation."""
            try:
                trade_repo = container.get(TradeRepository)
                
                # Get all trades to find ones involving this asset
                all_trades = await trade_repo.get_all()
                
                # Debug logging for trade retrieval
                logger.debug(f"Retrieved {len(all_trades)} total trades from database")
                
                # Filter trades where the base asset matches the requested asset
                relevant_trades = [
                    trade for trade in all_trades 
                    if trade.pair.base == asset and trade.status.value.lower() in ['executed', 'closed', 'filled']
                ]
                
                # Debug logging for trade filtering
                logger.debug(f"Found {len(relevant_trades)} relevant trades for {asset} after status filtering")
                
                # If no trades found with strict status filtering, try with more lenient filtering
                if not relevant_trades:
                    relevant_trades = [
                        trade for trade in all_trades 
                        if trade.pair.base == asset
                    ]
                    logger.warning(f"No trades found for {asset} with strict status filtering. Found {len(relevant_trades)} with lenient filtering.")
                
                # Convert trades to trade history format expected by cost basis calculator
                trade_history = []
                
                for trade in relevant_trades:
                    try:
                        # Keep as string to avoid float/Decimal mixing in cost basis calculator
                        price_usd = str(trade.executed_price.value) if trade.executed_price else str(trade.price.value)
                        amount = str(trade.quantity.value)
                        
                        # Skip trades with zero/invalid prices
                        if float(price_usd) <= 0:
                            continue
                        
                        # Calculate cost including fees if available (for display only)
                        cost_usd = float(amount) * float(price_usd)
                        
                        trade_data = {
                            'id': str(trade.id),
                            'timestamp': trade.executed_at.timestamp() if trade.executed_at else trade.created_at.timestamp(),
                            'amount': amount,
                            'side': trade.side.value.lower(),  # 'buy' or 'sell'
                            'price': price_usd,  # Use 'price' for cost basis calculator
                            'symbol': str(trade.pair),  # Add symbol/pair info
                            'fee': {'cost': 0, 'currency': 'USD'},  # Fee structure
                            'cost_usd': cost_usd,
                            'fee_cost_usd': 0
                        }
                        trade_history.append(trade_data)
                        
                    except Exception as e:
                        logger = StructuredLogger("get_trade_history")
                        logger.warning(f"Skipping invalid trade {trade.id} for {asset}: {e}")
                        continue
                
                # Sort by timestamp for FIFO calculations
                trade_history.sort(key=lambda x: x['timestamp'])
                return trade_history
                
            except Exception as e:
                logger = StructuredLogger("get_trade_history")
                logger.error(f"Failed to get trade history for {asset}: {e}")
                return []
        
        async def get_btc_usd_rate():
            # Get current BTC/USD rate
            from godzillabot.core.value_objects import TradingPair
            market_data = await exchange_service.get_market_data(TradingPair('BTC', 'USD'))
            return Decimal(str(market_data.last.value))
        
        # Debug logging for portfolio handler creation
        logger = StructuredLogger("portfolio_handler_creation")
        try:
            asset_discovery_service = container.get(AssetDiscoveryService)
            logger.debug(f"Retrieved AssetDiscoveryService: {asset_discovery_service is not None}")
        except Exception as e:
            logger.error(f"Failed to get AssetDiscoveryService: {e}")
            asset_discovery_service = None
        
        return PortfolioHandler(
            position_repo=position_repo,
            market_data_repo=market_data_repo,
            cost_basis_calculator=cost_basis_calculator,
            get_balance_fn=exchange_service.get_balance,
            get_trade_history_fn=get_trade_history,
            get_btc_usd_rate_fn=get_btc_usd_rate,
            asset_discovery_service=asset_discovery_service,
            exchange_service=exchange_service,
            settings=settings,  # Pass settings for trading pairs
            config_file=config_file  # Pass config_file as fallback
        )
    
    # Register unified portfolio handler
    container.register_singleton(PortfolioHandler, factory=create_portfolio_handler)
    
    # Register use cases (AnalyzeMarketUseCase registered above with Turtle Trading)
    # container.register_transient(AnalyzeMarketUseCase)  # Now registered as singleton above
    
    # Register ExecuteTradeUseCase with transaction support
    def create_execute_trade_use_case():
        return ExecuteTradeUseCase(
            trade_repo=container.get(TradeRepository),
            position_repo=container.get(PositionRepository),
            exchange_service=container.get('ExchangeService'),
            event_bus=container.get(AsyncEventBus),
            transaction_repo=container.get(TransactionRepository),
            balance_repo=container.get(BalanceRepository),
            trading_ledger=container.get(TradingLedger)
        )
    
    container.register_singleton(ExecuteTradeUseCase, factory=create_execute_trade_use_case)
    
    # Register MonitorPositionsUseCase with Turtle Trading Strategy
    def create_monitor_positions_use_case():
        return MonitorPositionsUseCase(
            position_repo=container.get(PositionRepository),
            market_data_repo=container.get(MarketDataRepository),
            event_bus=container.get(AsyncEventBus),
            turtle_strategy=container.get(TurtleTradingStrategy)
        )
    
    container.register_singleton(MonitorPositionsUseCase, factory=create_monitor_positions_use_case)
    
    # Register Turtle Trading Discovery Service
    def create_turtle_discovery_service():
        from godzillabot.infrastructure.services.turtle_trading_discovery import TurtleTradingDiscoveryService
        return TurtleTradingDiscoveryService(
            exchange_service=container.get('ExchangeService'),
            market_data_repo=container.get(MarketDataRepository),
            config_loader=container.get(ConfigLoader),
            config_file=config_file,  # Use same config file as container
            logger=StructuredLogger("godzillabot.turtle_discovery")
        )
    
    container.register_singleton('TurtleTradingDiscoveryService', factory=create_turtle_discovery_service)
    
    # Register trading cycle orchestrator with Turtle Trading Strategy
    def create_trading_orchestrator():
        from godzillabot.application.commands.base import CommandBus
        from godzillabot.application.queries.base import QueryBus
        from godzillabot.application.orchestration.trading_cycle import TradingCycleConfig
        
        # Create command and query buses
        command_bus = CommandBus()
        query_bus = QueryBus()
        
        return TradingCycleOrchestrator(
            settings=settings,
            analyze_market_use_case=container.get(AnalyzeMarketUseCase),
            monitor_positions_use_case=container.get(MonitorPositionsUseCase),
            command_bus=command_bus,
            query_bus=query_bus,
            event_bus=container.get(AsyncEventBus),
            exchange_service=container.get('ExchangeService'),
            market_data_repo=container.get(MarketDataRepository),
            portfolio_handler=container.get(PortfolioHandler),
            config=TradingCycleConfig(
                market_data_interval=trading_constants.market_data_interval_sec,
                signal_evaluation_interval=trading_constants.signal_evaluation_interval_sec,  # Used for signal evaluation
                position_monitoring_interval=trading_constants.position_monitoring_interval_sec
            ),
            evaluate_candidates_use_case=container.get(EvaluateCandidatesUseCase),
            turtle_discovery_service=container.get('TurtleTradingDiscoveryService', None)
        )
    
    container.register_singleton(TradingCycleOrchestrator, factory=create_trading_orchestrator)
    
    return container


def validate_container_integration(container: DIContainer) -> Dict[str, Any]:
    """Validate that all services are properly integrated.
    
    Args:
        container: DI container to validate
        
    Returns:
        Validation results
    """
    validation_results = {
        'all_services_registered': True,
        'missing_services': [],
        'integration_errors': [],
        'feature_completeness': {}
    }
    
    # Check critical services
    critical_services = [
        TradingConstants,
        CostBasisCalculator,
        KrakenFeeService,
        TradingLedger,
        CalculationValidator,
        TradingOutput,
        DonchianChannelsService,
        TurtleTradingStrategy
    ]
    
    for service_type in critical_services:
        try:
            instance = container.get(service_type)
            if instance is None:
                validation_results['missing_services'].append(service_type.__name__)
                validation_results['all_services_registered'] = False
        except Exception as e:
            validation_results['integration_errors'].append(f"{service_type.__name__}: {str(e)}")
            validation_results['all_services_registered'] = False
    
    # Feature completeness check
    validation_results['feature_completeness'] = {
        'cost_basis_system': 'CostBasisCalculator' not in [s.__name__ for s in validation_results['missing_services']],
        'turtle_trading': 'TurtleTradingStrategy' not in [s.__name__ for s in validation_results['missing_services']],
        'ai_learning': 'AIDecisionTracker' not in [s.__name__ for s in validation_results['missing_services']],
        'balance_management': 'TradingLedger' not in [s.__name__ for s in validation_results['missing_services']],
        'trading_output': 'TradingOutput' not in [s.__name__ for s in validation_results['missing_services']],
        'validation_framework': 'CalculationValidator' not in [s.__name__ for s in validation_results['missing_services']]
    }
    
    return validation_results


# Global container instance for backward compatibility
_integrated_container: Optional[DIContainer] = None


def get_integrated_container() -> DIContainer:
    """Get the integrated container instance.
    
    Returns:
        Configured container with all GodzillaBot features
    """
    global _integrated_container
    if _integrated_container is None:
        _integrated_container = create_integrated_container()
    return _integrated_container


def get_container() -> DIContainer:
    """Get the main container instance.
    
    Returns:
        Main DI container
    """
    return get_integrated_container()


def register_integrated_services(container: DIContainer) -> None:
    """Register all integrated services in existing container.
    
    Args:
        container: Existing DI container to enhance
    """
    # This function can be used to add integrated services to existing container
    # without replacing the entire container setup
    
    settings = container.get(Settings)
    trading_constants = TradingConstants(settings)
    container.register_instance(TradingConstants, trading_constants)
    
    # Register new services
    container.register_singleton(CostBasisCalculator)
    container.register_singleton(PortfolioValueCalculator)
    container.register_singleton(KrakenFeeService)
    container.register_singleton(TradingLedger)
    container.register_singleton(CalculationValidator)
    container.register_singleton(AIDecisionTracker)
    
    # Asset discovery service already registered in main container setup
    
    # Register dual logging
    def create_trading_output():
        console_logger = StructuredLogger("godzillabot.console")
        return TradingOutput(console_logger)
    
    container.register_singleton(TradingOutput, factory=create_trading_output)