"""Event bus implementation for domain events."""

import asyncio
import logging
import weakref
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Set, Type, Callable, Optional, Any
from collections import defaultdict
import uuid

from godzillabot.core.events import DomainEvent


logger = logging.getLogger(__name__)


class EventBusError(Exception):
    """Base exception for event bus errors."""
    pass


class EventHandler(ABC):
    """Abstract base class for event handlers."""
    
    @abstractmethod
    async def handle(self, event: DomainEvent) -> None:
        """Handle a domain event."""
        pass


@dataclass
class EventSubscription:
    """Represents a subscription to an event type."""
    
    id: str
    event_type: Type[DomainEvent]
    handler: EventHandler
    predicate: Optional[Callable[[DomainEvent], bool]] = None
    
    def __post_init__(self):
        """Generate ID if not provided."""
        if not self.id:
            self.id = str(uuid.uuid4())


class AsyncEventBus:
    """Asynchronous event bus for publishing and handling domain events."""
    
    def __init__(self, max_queue_size: int = 10000):
        """Initialize the event bus.
        
        Args:
            max_queue_size: Maximum number of events in the queue
        """
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=max_queue_size)
        self._handlers: Dict[Type[DomainEvent], List[EventSubscription]] = defaultdict(list)
        self._all_handlers: List[EventSubscription] = []
        self._running = False
        self._process_task: Optional[asyncio.Task] = None
        self._pending_tasks: Set[asyncio.Task] = set()
        self._shutdown_event = asyncio.Event()
    
    def subscribe(
        self,
        event_type: Type[DomainEvent],
        handler: EventHandler,
        predicate: Optional[Callable[[DomainEvent], bool]] = None
    ) -> EventSubscription:
        """Subscribe a handler to an event type.
        
        Args:
            event_type: The type of event to subscribe to
            handler: The handler to invoke
            predicate: Optional filter predicate
            
        Returns:
            EventSubscription that can be used to unsubscribe
        """
        subscription = EventSubscription(
            id=str(uuid.uuid4()),
            event_type=event_type,
            handler=handler,
            predicate=predicate
        )
        
        self._handlers[event_type].append(subscription)
        logger.debug(f"Subscribed handler {handler} to {event_type.__name__}")
        
        return subscription
    
    def subscribe_all(
        self,
        handler: EventHandler,
        predicate: Optional[Callable[[DomainEvent], bool]] = None
    ) -> EventSubscription:
        """Subscribe a handler to all event types.
        
        Args:
            handler: The handler to invoke
            predicate: Optional filter predicate
            
        Returns:
            EventSubscription that can be used to unsubscribe
        """
        subscription = EventSubscription(
            id=str(uuid.uuid4()),
            event_type=DomainEvent,  # Base type for all events
            handler=handler,
            predicate=predicate
        )
        
        self._all_handlers.append(subscription)
        logger.debug(f"Subscribed handler {handler} to all events")
        
        return subscription
    
    def unsubscribe(self, subscription: EventSubscription) -> None:
        """Unsubscribe a handler.
        
        Args:
            subscription: The subscription to remove
        """
        # Remove from specific handlers
        if subscription.event_type in self._handlers:
            self._handlers[subscription.event_type] = [
                sub for sub in self._handlers[subscription.event_type]
                if sub.id != subscription.id
            ]
        
        # Remove from all handlers
        self._all_handlers = [
            sub for sub in self._all_handlers
            if sub.id != subscription.id
        ]
        
        logger.debug(f"Unsubscribed handler {subscription.handler}")
    
    async def publish(
        self,
        event: DomainEvent,
        priority: int = 5
    ) -> None:
        """Publish an event to the bus.
        
        Args:
            event: The event to publish
            priority: Event priority (lower = higher priority)
        """
        await self._queue.put((priority, event))
        logger.debug(f"Published event {type(event).__name__} with priority {priority}")
    
    async def wait_for_handlers(self, timeout: Optional[float] = None) -> None:
        """Wait for all pending handlers to complete.
        
        Args:
            timeout: Maximum time to wait
        """
        # Process any pending events immediately if not running
        if not self._running:
            await self._process_pending_events()
        
        # Wait for any remaining tasks
        if self._pending_tasks:
            await asyncio.wait_for(
                asyncio.gather(*self._pending_tasks, return_exceptions=True),
                timeout=timeout
            )
    
    async def process_events(self) -> None:
        """Process events from the queue."""
        self._running = True
        logger.info("[System] Event bus started processing events")
        
        try:
            while self._running:
                try:
                    # Wait for event with timeout to allow checking shutdown
                    priority, event = await asyncio.wait_for(
                        self._queue.get(),
                        timeout=0.1
                    )
                    
                    # Create tasks for all handlers
                    tasks = []
                    
                    # Get specific handlers for this event type
                    event_type = type(event)
                    for subscription in self._handlers.get(event_type, []):
                        if subscription.predicate is None or subscription.predicate(event):
                            task = asyncio.create_task(
                                self._handle_event(subscription.handler, event)
                            )
                            tasks.append(task)
                            self._pending_tasks.add(task)
                    
                    # Get handlers subscribed to all events
                    for subscription in self._all_handlers:
                        if subscription.predicate is None or subscription.predicate(event):
                            task = asyncio.create_task(
                                self._handle_event(subscription.handler, event)
                            )
                            tasks.append(task)
                            self._pending_tasks.add(task)
                    
                    # Clean up completed tasks
                    self._pending_tasks = {
                        task for task in self._pending_tasks
                        if not task.done()
                    }
                    
                except asyncio.TimeoutError:
                    # Check if we should shutdown
                    if self._shutdown_event.is_set():
                        break
                    continue
                    
        except Exception as e:
            logger.error(f"Error in event processing loop: {e}")
            raise
        finally:
            self._running = False
            logger.info("Event bus stopped processing events")
    
    async def _handle_event(self, handler: EventHandler, event: DomainEvent) -> None:
        """Handle a single event with error handling.
        
        Args:
            handler: The handler to invoke
            event: The event to handle
        """
        try:
            await handler.handle(event)
            logger.debug(f"Handler {handler} processed {type(event).__name__}")
        except Exception as e:
            logger.error(
                f"Error in handler {handler} for event {type(event).__name__}: {e}",
                exc_info=True
            )
            # Don't propagate - other handlers should still run
    
    async def _process_pending_events(self) -> None:
        """Process all pending events in the queue."""
        while not self._queue.empty():
            try:
                priority, event = self._queue.get_nowait()
                
                # Create tasks for all handlers
                tasks = []
                
                # Get specific handlers for this event type
                event_type = type(event)
                for subscription in self._handlers.get(event_type, []):
                    if subscription.predicate is None or subscription.predicate(event):
                        task = asyncio.create_task(
                            self._handle_event(subscription.handler, event)
                        )
                        tasks.append(task)
                        self._pending_tasks.add(task)
                
                # Get handlers subscribed to all events
                for subscription in self._all_handlers:
                    if subscription.predicate is None or subscription.predicate(event):
                        task = asyncio.create_task(
                            self._handle_event(subscription.handler, event)
                        )
                        tasks.append(task)
                        self._pending_tasks.add(task)
                
            except asyncio.QueueEmpty:
                break
    
    async def start(self) -> None:
        """Start the event bus processing."""
        if self._process_task is None or self._process_task.done():
            self._shutdown_event.clear()
            self._running = True
            self._process_task = asyncio.create_task(self.process_events())
            logger.info("[System] Event bus started")
    
    async def shutdown(self, timeout: float = 1.0) -> None:
        """Aggressively shutdown the event bus to prevent hanging.
        
        Args:
            timeout: Maximum time to wait for shutdown (default: 1 second)
        """
        logger.info("Shutting down event bus")
        
        # Signal shutdown immediately
        self._running = False
        self._shutdown_event.set()
        
        # Cancel all pending tasks immediately
        if self._pending_tasks:
            for task in self._pending_tasks:
                task.cancel()
        
        # Cancel main processing task
        if self._process_task and not self._process_task.done():
            self._process_task.cancel()
            try:
                await asyncio.wait_for(self._process_task, timeout=0.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass  # Expected
        
        logger.info("Event bus shutdown complete")
    
    def get_handler_count(self, event_type: Optional[Type[DomainEvent]] = None) -> int:
        """Get the number of handlers for an event type.
        
        Args:
            event_type: The event type to check, or None for all handlers
            
        Returns:
            Number of handlers
        """
        if event_type is None:
            return sum(len(handlers) for handlers in self._handlers.values()) + len(self._all_handlers)
        else:
            return len(self._handlers.get(event_type, [])) + len(self._all_handlers)