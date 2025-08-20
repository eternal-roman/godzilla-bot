"""Unit tests for event bus implementation."""

import pytest
import asyncio
from typing import List, Any
from godzillabot.infrastructure.messaging.event_bus import (
    AsyncEventBus,
    EventHandler,
    EventSubscription,
    EventBusError,
)
from godzillabot.core.events import (
    DomainEvent,
    TradeExecutedEvent,
    PositionOpenedEvent,
)
from godzillabot.core.value_objects import Price, Quantity, TradeId


class MockEventHandler(EventHandler):
    """Mock event handler that records received events."""
    
    def __init__(self):
        self.received_events: List[DomainEvent] = []
        self.handle_count = 0
    
    async def handle(self, event: DomainEvent) -> None:
        """Handle an event."""
        self.received_events.append(event)
        self.handle_count += 1


class ErrorEventHandler(EventHandler):
    """Test event handler that raises errors."""
    
    async def handle(self, event: DomainEvent) -> None:
        """Handle an event by raising an error."""
        raise RuntimeError("Test error")


class SlowEventHandler(EventHandler):
    """Test event handler that simulates slow processing."""
    
    def __init__(self, delay: float = 0.1):
        self.delay = delay
        self.completed = False
    
    async def handle(self, event: DomainEvent) -> None:
        """Handle an event slowly."""
        await asyncio.sleep(self.delay)
        self.completed = True


class TestAsyncEventBus:
    """Test AsyncEventBus implementation."""
    
    @pytest.fixture
    def event_bus(self):
        """Create an event bus instance."""
        return AsyncEventBus()
    
    @pytest.fixture
    def handler(self):
        """Create a test event handler."""
        return MockEventHandler()
    
    async def test_subscribe_and_publish(self, event_bus, handler):
        """Test subscribing to events and publishing them."""
        # Subscribe to TradeExecutedEvent
        event_bus.subscribe(TradeExecutedEvent, handler)
        
        # Create and publish event
        event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        await event_bus.publish(event)
        await event_bus.wait_for_handlers()
        
        # Verify handler received event
        assert len(handler.received_events) == 1
        assert handler.received_events[0] == event
    
    async def test_multiple_handlers_same_event(self, event_bus):
        """Test multiple handlers for the same event type."""
        handler1 = MockEventHandler()
        handler2 = MockEventHandler()
        
        # Subscribe both handlers
        event_bus.subscribe(TradeExecutedEvent, handler1)
        event_bus.subscribe(TradeExecutedEvent, handler2)
        
        # Publish event
        event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        await event_bus.publish(event)
        await event_bus.wait_for_handlers()
        
        # Both handlers should receive the event
        assert len(handler1.received_events) == 1
        assert len(handler2.received_events) == 1
    
    async def test_handler_for_different_events(self, event_bus, handler):
        """Test handler receiving different event types."""
        # Subscribe to multiple event types
        event_bus.subscribe(TradeExecutedEvent, handler)
        event_bus.subscribe(PositionOpenedEvent, handler)
        
        # Publish different events
        trade_event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        position_event = PositionOpenedEvent(
            asset="BTC",
            quantity=Quantity(0.5),
            entry_price=Price(50000)
        )
        
        await event_bus.publish(trade_event)
        await event_bus.publish(position_event)
        await event_bus.wait_for_handlers()
        
        # Handler should receive both events
        assert len(handler.received_events) == 2
        assert isinstance(handler.received_events[0], TradeExecutedEvent)
        assert isinstance(handler.received_events[1], PositionOpenedEvent)
    
    async def test_unsubscribe(self, event_bus, handler):
        """Test unsubscribing from events."""
        # Subscribe and get subscription
        subscription = event_bus.subscribe(TradeExecutedEvent, handler)
        
        # Publish event - should be received
        event1 = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        await event_bus.publish(event1)
        await event_bus.wait_for_handlers()
        
        assert len(handler.received_events) == 1
        
        # Unsubscribe
        event_bus.unsubscribe(subscription)
        
        # Publish another event - should not be received
        event2 = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(51000),
            executed_at=None
        )
        await event_bus.publish(event2)
        await event_bus.wait_for_handlers()
        
        # Still only one event received
        assert len(handler.received_events) == 1
    
    async def test_error_handling(self, event_bus):
        """Test error handling in event handlers."""
        good_handler = MockEventHandler()
        error_handler = ErrorEventHandler()
        
        # Subscribe both handlers
        event_bus.subscribe(TradeExecutedEvent, good_handler)
        event_bus.subscribe(TradeExecutedEvent, error_handler)
        
        # Publish event
        event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        await event_bus.publish(event)
        await event_bus.wait_for_handlers()
        
        # Good handler should still receive event despite error in other handler
        assert len(good_handler.received_events) == 1
    
    async def test_concurrent_event_handling(self, event_bus):
        """Test handling multiple events concurrently."""
        # Create multiple slow handlers
        handlers = [SlowEventHandler(0.05) for _ in range(5)]
        
        for handler in handlers:
            event_bus.subscribe(TradeExecutedEvent, handler)
        
        # Publish event
        event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        # Time the execution
        import time
        start = time.time()
        
        await event_bus.publish(event)
        await event_bus.wait_for_handlers()
        
        elapsed = time.time() - start
        
        # All handlers should complete
        assert all(h.completed for h in handlers)
        
        # Should run concurrently (faster than sequential)
        # 5 handlers * 0.05s = 0.25s if sequential
        # Should be closer to 0.05s if concurrent
        assert elapsed < 0.15  # Allow some overhead
    
    async def test_event_priority(self, event_bus):
        """Test event priority handling."""
        handler = MockEventHandler()
        event_bus.subscribe(TradeExecutedEvent, handler)
        
        # Publish events with different priorities
        high_priority_event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        low_priority_event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(51000),
            executed_at=None
        )
        
        # Publish low priority first, then high priority
        await event_bus.publish(low_priority_event, priority=10)
        await event_bus.publish(high_priority_event, priority=1)
        
        await event_bus.wait_for_handlers()
        
        # Handler should receive both events
        assert len(handler.received_events) == 2
    
    async def test_subscribe_all_events(self, event_bus, handler):
        """Test subscribing to all event types."""
        # Subscribe to all events
        event_bus.subscribe_all(handler)
        
        # Publish different event types
        trade_event = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(50000),
            executed_at=None
        )
        
        position_event = PositionOpenedEvent(
            asset="BTC",
            quantity=Quantity(0.5),
            entry_price=Price(50000)
        )
        
        await event_bus.publish(trade_event)
        await event_bus.publish(position_event)
        await event_bus.wait_for_handlers()
        
        # Should receive all events
        assert len(handler.received_events) == 2
    
    async def test_event_filtering(self, event_bus):
        """Test event filtering with predicates."""
        handler = MockEventHandler()
        
        # Subscribe with filter - only trades above 50k
        def high_value_filter(event: TradeExecutedEvent) -> bool:
            return event.executed_price.value > 50000
        
        event_bus.subscribe(
            TradeExecutedEvent,
            handler,
            predicate=high_value_filter
        )
        
        # Publish events
        low_value = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(40000),
            executed_at=None
        )
        
        high_value = TradeExecutedEvent(
            trade_id=TradeId.generate(),
            executed_price=Price(60000),
            executed_at=None
        )
        
        await event_bus.publish(low_value)
        await event_bus.publish(high_value)
        await event_bus.wait_for_handlers()
        
        # Should only receive high value event
        assert len(handler.received_events) == 1
        assert handler.received_events[0].executed_price.value == 60000
    
    async def test_shutdown(self, event_bus, handler):
        """Test graceful shutdown of event bus."""
        event_bus.subscribe(TradeExecutedEvent, handler)
        
        # Start the event bus
        process_task = asyncio.create_task(event_bus.process_events())
        
        # Publish some events
        for i in range(5):
            event = TradeExecutedEvent(
                trade_id=TradeId.generate(),
                executed_price=Price(50000 + i * 1000),
                executed_at=None
            )
            await event_bus.publish(event)
        
        # Shutdown
        await event_bus.shutdown()
        
        # Process task should complete
        try:
            await asyncio.wait_for(process_task, timeout=1.0)
        except asyncio.TimeoutError:
            pytest.fail("Event bus did not shut down gracefully")