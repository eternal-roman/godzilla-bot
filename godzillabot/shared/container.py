"""Dependency injection container for GodzillaBot."""

from typing import Type, TypeVar, Dict, Any, Callable, Optional, Union
from enum import Enum
import inspect
from abc import ABC

from godzillabot.infrastructure.logging import StructuredLogger


T = TypeVar('T')


class ServiceLifetime(Enum):
    """Service lifetime options."""
    SINGLETON = "singleton"
    TRANSIENT = "transient"
    SCOPED = "scoped"


class ServiceDescriptor:
    """Describes a registered service."""
    
    def __init__(
        self,
        service_type: Type,
        implementation: Union[Type, Callable, object],
        lifetime: ServiceLifetime,
        factory: Optional[Callable] = None
    ):
        """Initialize service descriptor.
        
        Args:
            service_type: The service interface type
            implementation: The implementation class, instance, or factory
            lifetime: Service lifetime
            factory: Optional factory function
        """
        self.service_type = service_type
        self.implementation = implementation
        self.lifetime = lifetime
        self.factory = factory
        self.instance = None  # For singletons


class DIContainer:
    """Dependency injection container."""
    
    def __init__(self):
        """Initialize DI container."""
        self._services: Dict[Type, ServiceDescriptor] = {}
        self._scoped_instances: Dict[Type, Any] = {}
        self._logger = StructuredLogger(__name__)
    
    def register_singleton(
        self,
        service_type: Type[T],
        implementation: Optional[Union[Type[T], T]] = None,
        factory: Optional[Callable[[], T]] = None
    ) -> None:
        """Register a singleton service.
        
        Args:
            service_type: The service interface type
            implementation: The implementation class or instance
            factory: Optional factory function
        """
        if implementation is None and factory is None:
            implementation = service_type
        
        descriptor = ServiceDescriptor(
            service_type=service_type,
            implementation=implementation,
            lifetime=ServiceLifetime.SINGLETON,
            factory=factory
        )
        
        self._services[service_type] = descriptor
        self._logger.debug(f"Registered singleton: {service_type.__name__}")
    
    def register_transient(
        self,
        service_type: Type[T],
        implementation: Optional[Type[T]] = None,
        factory: Optional[Callable[[], T]] = None
    ) -> None:
        """Register a transient service.
        
        Args:
            service_type: The service interface type
            implementation: The implementation class
            factory: Optional factory function
        """
        if implementation is None and factory is None:
            implementation = service_type
        
        descriptor = ServiceDescriptor(
            service_type=service_type,
            implementation=implementation,
            lifetime=ServiceLifetime.TRANSIENT,
            factory=factory
        )
        
        self._services[service_type] = descriptor
        self._logger.debug(f"Registered transient: {service_type.__name__}")
    
    def register_scoped(
        self,
        service_type: Type[T],
        implementation: Optional[Type[T]] = None,
        factory: Optional[Callable[[], T]] = None
    ) -> None:
        """Register a scoped service.
        
        Args:
            service_type: The service interface type
            implementation: The implementation class
            factory: Optional factory function
        """
        if implementation is None and factory is None:
            implementation = service_type
        
        descriptor = ServiceDescriptor(
            service_type=service_type,
            implementation=implementation,
            lifetime=ServiceLifetime.SCOPED,
            factory=factory
        )
        
        self._services[service_type] = descriptor
        self._logger.debug(f"Registered scoped: {service_type.__name__}")
    
    def register_instance(self, service_type: Type[T], instance: T) -> None:
        """Register a specific instance as a singleton.
        
        Args:
            service_type: The service interface type
            instance: The instance to register
        """
        descriptor = ServiceDescriptor(
            service_type=service_type,
            implementation=instance,
            lifetime=ServiceLifetime.SINGLETON
        )
        descriptor.instance = instance
        
        self._services[service_type] = descriptor
        self._logger.debug(f"Registered instance: {service_type.__name__}")
    
    def resolve(self, service_type: Type[T]) -> T:
        """Resolve a service.
        
        Args:
            service_type: The service type to resolve
            
        Returns:
            The resolved service instance
            
        Raises:
            ValueError: If service is not registered
        """
        if service_type not in self._services:
            raise ValueError(f"Service not registered: {service_type.__name__}")
        
        descriptor = self._services[service_type]
        
        # Handle singleton
        if descriptor.lifetime == ServiceLifetime.SINGLETON:
            if descriptor.instance is not None:
                return descriptor.instance
            
            instance = self._create_instance(descriptor)
            descriptor.instance = instance
            return instance
        
        # Handle scoped
        elif descriptor.lifetime == ServiceLifetime.SCOPED:
            if service_type in self._scoped_instances:
                return self._scoped_instances[service_type]
            
            instance = self._create_instance(descriptor)
            self._scoped_instances[service_type] = instance
            return instance
        
        # Handle transient
        else:
            return self._create_instance(descriptor)
    
    def _create_instance(self, descriptor: ServiceDescriptor) -> Any:
        """Create an instance of a service.
        
        Args:
            descriptor: Service descriptor
            
        Returns:
            Service instance
        """
        # Use factory if provided
        if descriptor.factory:
            return descriptor.factory()
        
        # If implementation is already an instance, return it
        if not inspect.isclass(descriptor.implementation):
            return descriptor.implementation
        
        # Auto-wire constructor dependencies
        impl_class = descriptor.implementation
        constructor = impl_class.__init__
        
        # Get constructor parameters
        sig = inspect.signature(constructor)
        kwargs = {}
        
        for param_name, param in sig.parameters.items():
            if param_name == 'self':
                continue
            
            # Skip optional parameters without type hints
            if param.annotation == inspect.Parameter.empty:
                if param.default != inspect.Parameter.empty:
                    continue
                else:
                    raise ValueError(
                        f"Cannot auto-wire parameter '{param_name}' "
                        f"in {impl_class.__name__}: no type hint"
                    )
            
            # Try to resolve the parameter type
            param_type = param.annotation
            
            # Handle Optional types
            if hasattr(param_type, '__origin__') and param_type.__origin__ is Union:
                # Get the non-None type from Optional
                args = param_type.__args__
                param_type = next((arg for arg in args if arg is not type(None)), None)
                
                if param_type is None:
                    continue
            
            # Try to resolve the dependency
            try:
                kwargs[param_name] = self.resolve(param_type)
            except ValueError:
                # If can't resolve and has default, skip
                if param.default != inspect.Parameter.empty:
                    continue
                else:
                    raise
        
        # Create instance with resolved dependencies
        return impl_class(**kwargs)
    
    def create_scope(self) -> 'DIContainer':
        """Create a scoped container.
        
        Returns:
            A new scoped container
        """
        scoped = DIContainer()
        scoped._services = self._services.copy()
        return scoped
    
    def clear_scoped(self) -> None:
        """Clear scoped instances."""
        self._scoped_instances.clear()
    
    def is_registered(self, service_type: Type) -> bool:
        """Check if a service is registered.
        
        Args:
            service_type: The service type to check
            
        Returns:
            True if registered
        """
        return service_type in self._services


# Global container instance
_container = DIContainer()


def get_container() -> DIContainer:
    """Get the global DI container.
    
    Returns:
        The global container instance
    """
    return _container


def register_services(container: DIContainer) -> None:
    """Register all application services.
    
    Args:
        container: The DI container
    """
    from godzillabot.shared.config import Settings, ConfigLoader
    from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
    from godzillabot.infrastructure.persistence.sqlite.database import SQLiteDatabase
    from godzillabot.infrastructure.logging import setup_logging
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load_from_file("config.json")
    
    # Register core services
    container.register_instance(Settings, settings)
    container.register_instance(ConfigLoader, config_loader)
    
    # Register infrastructure
    container.register_singleton(AsyncEventBus)
    container.register_singleton(
        SQLiteDatabase,
        factory=lambda: SQLiteDatabase("data/godzillabot.db")
    )
    
    # Register repositories
    from godzillabot.infrastructure.persistence.sqlite import (
        SQLiteTradeRepository,
        SQLitePositionRepository,
        SQLiteMarketDataRepository
    )
    from godzillabot.core.repositories import (
        TradeRepository,
        PositionRepository,
        MarketDataRepository
    )
    
    container.register_singleton(TradeRepository, SQLiteTradeRepository)
    container.register_singleton(PositionRepository, SQLitePositionRepository)
    container.register_singleton(MarketDataRepository, SQLiteMarketDataRepository)
    
    # Register use cases
    from godzillabot.application.use_cases.analyze_market import AnalyzeMarketUseCase
    from godzillabot.application.use_cases.execute_trade import ExecuteTradeUseCase
    from godzillabot.application.use_cases.monitor_positions import MonitorPositionsUseCase
    
    container.register_transient(AnalyzeMarketUseCase)
    container.register_transient(ExecuteTradeUseCase)
    container.register_transient(MonitorPositionsUseCase)
    
    # Register command/query buses
    from godzillabot.application.commands.base import CommandBus
    from godzillabot.application.queries.base import QueryBus
    
    container.register_singleton(CommandBus)
    container.register_singleton(QueryBus)
    
    # Register orchestrator
    from godzillabot.application.orchestration import TradingCycleOrchestrator
    container.register_singleton(TradingCycleOrchestrator)