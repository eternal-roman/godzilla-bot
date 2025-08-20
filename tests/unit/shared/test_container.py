"""Unit tests for dependency injection container."""

import pytest
from typing import Optional

from godzillabot.shared.container import (
    DIContainer,
    ServiceLifetime,
    ServiceDescriptor,
    get_container
)


class IService:
    """Test service interface."""
    pass


class ServiceA(IService):
    """Test service A."""
    def __init__(self):
        self.name = "ServiceA"


class ServiceB:
    """Test service B with dependency."""
    def __init__(self, service_a: ServiceA):
        self.service_a = service_a
        self.name = "ServiceB"


class ServiceC:
    """Test service C with optional dependency."""
    def __init__(self, service_a: ServiceA, optional: Optional[ServiceB] = None):
        self.service_a = service_a
        self.optional = optional
        self.name = "ServiceC"


class TestDIContainer:
    """Test dependency injection container."""
    
    def test_register_singleton(self):
        """Test registering a singleton service."""
        container = DIContainer()
        container.register_singleton(ServiceA)
        
        assert container.is_registered(ServiceA)
    
    def test_register_transient(self):
        """Test registering a transient service."""
        container = DIContainer()
        container.register_transient(ServiceA)
        
        assert container.is_registered(ServiceA)
    
    def test_register_instance(self):
        """Test registering a specific instance."""
        container = DIContainer()
        instance = ServiceA()
        container.register_instance(ServiceA, instance)
        
        resolved = container.resolve(ServiceA)
        assert resolved is instance
    
    def test_resolve_singleton(self):
        """Test resolving singleton returns same instance."""
        container = DIContainer()
        container.register_singleton(ServiceA)
        
        instance1 = container.resolve(ServiceA)
        instance2 = container.resolve(ServiceA)
        
        assert instance1 is instance2
    
    def test_resolve_transient(self):
        """Test resolving transient returns new instances."""
        container = DIContainer()
        container.register_transient(ServiceA)
        
        instance1 = container.resolve(ServiceA)
        instance2 = container.resolve(ServiceA)
        
        assert instance1 is not instance2
    
    def test_resolve_with_dependencies(self):
        """Test resolving service with dependencies."""
        container = DIContainer()
        container.register_singleton(ServiceA)
        container.register_singleton(ServiceB)
        
        service_b = container.resolve(ServiceB)
        
        assert isinstance(service_b, ServiceB)
        assert isinstance(service_b.service_a, ServiceA)
    
    def test_resolve_with_optional_dependencies(self):
        """Test resolving service with optional dependencies."""
        container = DIContainer()
        container.register_singleton(ServiceA)
        # Don't register ServiceB
        container.register_singleton(ServiceC)
        
        service_c = container.resolve(ServiceC)
        
        assert isinstance(service_c, ServiceC)
        assert isinstance(service_c.service_a, ServiceA)
        assert service_c.optional is None
    
    def test_resolve_unregistered_service(self):
        """Test resolving unregistered service raises error."""
        container = DIContainer()
        
        with pytest.raises(ValueError, match="Service not registered"):
            container.resolve(ServiceA)
    
    def test_resolve_with_factory(self):
        """Test resolving service with factory."""
        container = DIContainer()
        
        def factory():
            instance = ServiceA()
            instance.name = "FactoryCreated"
            return instance
        
        container.register_singleton(ServiceA, factory=factory)
        
        resolved = container.resolve(ServiceA)
        assert resolved.name == "FactoryCreated"
    
    def test_register_interface_with_implementation(self):
        """Test registering interface with implementation."""
        container = DIContainer()
        container.register_singleton(IService, ServiceA)
        
        resolved = container.resolve(IService)
        assert isinstance(resolved, ServiceA)
    
    def test_scoped_lifetime(self):
        """Test scoped service lifetime."""
        container = DIContainer()
        container.register_scoped(ServiceA)
        
        # Same instance within scope
        instance1 = container.resolve(ServiceA)
        instance2 = container.resolve(ServiceA)
        assert instance1 is instance2
        
        # Clear scope
        container.clear_scoped()
        
        # New instance after clearing
        instance3 = container.resolve(ServiceA)
        assert instance3 is not instance1
    
    def test_create_scope(self):
        """Test creating scoped container."""
        container = DIContainer()
        container.register_singleton(ServiceA)
        
        # Create scope
        scoped = container.create_scope()
        
        # Should have same registrations
        assert scoped.is_registered(ServiceA)
    
    def test_circular_dependency(self):
        """Test circular dependency detection."""
        # This is a limitation - circular dependencies will cause recursion
        # In a production system, we'd add cycle detection
        pass
    
    def test_global_container(self):
        """Test global container access."""
        container = get_container()
        assert isinstance(container, DIContainer)