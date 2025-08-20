"""Base classes for CQRS queries."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TypeVar, Generic, Any
from datetime import datetime
import uuid


@dataclass
class Query(ABC):
    """Base class for all queries."""
    
    query_id: str = field(default=None)
    timestamp: datetime = field(default=None)
    
    def __post_init__(self):
        """Initialize query metadata."""
        if self.query_id is None:
            self.query_id = str(uuid.uuid4())
        if self.timestamp is None:
            self.timestamp = datetime.now()


TQuery = TypeVar('TQuery', bound=Query)
TResult = TypeVar('TResult')


class QueryHandler(ABC, Generic[TQuery, TResult]):
    """Base class for query handlers."""
    
    @abstractmethod
    async def handle(self, query: TQuery) -> TResult:
        """Handle the query and return result.
        
        Args:
            query: The query to handle
            
        Returns:
            The result of the query
        """
        pass


class QueryError(Exception):
    """Base exception for query errors."""
    pass


class QueryBus:
    """Query bus for routing queries to handlers."""
    
    def __init__(self):
        """Initialize query bus."""
        self._handlers = {}
    
    def register(self, query_type: type, handler: QueryHandler) -> None:
        """Register a handler for a query type.
        
        Args:
            query_type: The query class
            handler: The handler instance
        """
        self._handlers[query_type] = handler
    
    async def execute(self, query: Query) -> Any:
        """Execute a query.
        
        Args:
            query: The query to execute
            
        Returns:
            The result from the handler
            
        Raises:
            QueryError: If no handler is registered
        """
        query_type = type(query)
        handler = self._handlers.get(query_type)
        
        if not handler:
            raise QueryError(f"No handler registered for {query_type.__name__}")
        
        return await handler.handle(query)