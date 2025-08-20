"""Base classes for CQRS commands."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TypeVar, Generic, Any
from datetime import datetime
import uuid


@dataclass
class Command(ABC):
    """Base class for all commands."""
    
    command_id: str = field(default=None)
    timestamp: datetime = field(default=None)
    
    def __post_init__(self):
        """Initialize command metadata."""
        if self.command_id is None:
            self.command_id = str(uuid.uuid4())
        if self.timestamp is None:
            self.timestamp = datetime.now()


TCommand = TypeVar('TCommand', bound=Command)
TResult = TypeVar('TResult')


class CommandHandler(ABC, Generic[TCommand, TResult]):
    """Base class for command handlers."""
    
    @abstractmethod
    async def handle(self, command: TCommand) -> TResult:
        """Handle the command and return result.
        
        Args:
            command: The command to handle
            
        Returns:
            The result of handling the command
        """
        pass


class CommandError(Exception):
    """Base exception for command errors."""
    pass


class ValidationError(CommandError):
    """Command validation error."""
    pass


class CommandBus:
    """Command bus for routing commands to handlers."""
    
    def __init__(self):
        """Initialize command bus."""
        self._handlers = {}
    
    def register(self, command_type: type, handler: CommandHandler) -> None:
        """Register a handler for a command type.
        
        Args:
            command_type: The command class
            handler: The handler instance
        """
        self._handlers[command_type] = handler
    
    async def execute(self, command: Command) -> Any:
        """Execute a command.
        
        Args:
            command: The command to execute
            
        Returns:
            The result from the handler
            
        Raises:
            CommandError: If no handler is registered
        """
        command_type = type(command)
        handler = self._handlers.get(command_type)
        
        if not handler:
            raise CommandError(f"No handler registered for {command_type.__name__}")
        
        return await handler.handle(command)