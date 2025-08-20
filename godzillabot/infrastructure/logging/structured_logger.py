"""Structured logging with context support."""

import logging
import contextvars
from typing import Dict, Any, Optional
from contextlib import contextmanager

from godzillabot.shared.constants import LogLevels


# Context variable for storing log context
_log_context: contextvars.ContextVar[Dict[str, Any]] = contextvars.ContextVar(
    'log_context',
    default={}
)


@contextmanager
def LogContext(**kwargs):
    """Context manager for adding structured logging context.
    
    Usage:
        with LogContext(trade_id="12345", pair="BTC/USD"):
            logger.info("Processing trade")
    """
    # Get current context
    current_context = _log_context.get().copy()
    
    # Update with new context
    current_context.update(kwargs)
    
    # Set new context
    token = _log_context.set(current_context)
    
    try:
        yield
    finally:
        # Restore previous context
        _log_context.reset(token)


class StructuredLogger:
    """Logger that adds structured context to all log messages."""
    
    def __init__(self, name: str):
        """Initialize structured logger.
        
        Args:
            name: Logger name
        """
        self._logger = logging.getLogger(name)
        
        # Add custom log levels
        if not hasattr(self._logger, 'success'):
            # Add success method
            def success(self, message, *args, **kwargs):
                if self.isEnabledFor(LogLevels.SUCCESS):
                    self._log(LogLevels.SUCCESS, message, args, **kwargs)
            
            def system(self, message, *args, **kwargs):
                if self.isEnabledFor(LogLevels.SYSTEM):
                    self._log(LogLevels.SYSTEM, message, args, **kwargs)
            
            # Bind methods
            import types
            self._logger.success = types.MethodType(success, self._logger)
            self._logger.system = types.MethodType(system, self._logger)
    
    def _add_context(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        """Add current context to kwargs.
        
        Args:
            kwargs: Existing kwargs
            
        Returns:
            Updated kwargs with context
        """
        # Get current context
        context = _log_context.get()
        
        # Create extra dict if not present
        if 'extra' not in kwargs:
            kwargs['extra'] = {}
        
        # Add context to extra
        kwargs['extra'].update(context)
        
        # Add any kwargs that aren't standard logging kwargs to extra
        standard_kwargs = {
            'exc_info', 'stack_info', 'stacklevel', 'extra'
        }
        
        for key, value in list(kwargs.items()):
            if key not in standard_kwargs:
                kwargs['extra'][key] = value
                del kwargs[key]
        
        return kwargs
    
    def debug(self, message: str, **kwargs):
        """Log debug message with context."""
        kwargs = self._add_context(kwargs)
        self._logger.debug(message, **kwargs)
    
    def info(self, message: str, **kwargs):
        """Log info message with context."""
        kwargs = self._add_context(kwargs)
        self._logger.info(message, **kwargs)
    
    def warning(self, message: str, **kwargs):
        """Log warning message with context."""
        kwargs = self._add_context(kwargs)
        self._logger.warning(message, **kwargs)
    
    def error(self, message: str, **kwargs):
        """Log error message with context."""
        kwargs = self._add_context(kwargs)
        self._logger.error(message, **kwargs)
    
    def critical(self, message: str, **kwargs):
        """Log critical message with context."""
        kwargs = self._add_context(kwargs)
        self._logger.critical(message, **kwargs)
    
    def success(self, message: str, **kwargs):
        """Log success message with context."""
        kwargs = self._add_context(kwargs)
        if hasattr(self._logger, 'success'):
            self._logger.success(message, **kwargs)
        else:
            # Fallback to info
            self._logger.info(f"[SUCCESS] {message}", **kwargs)
    
    def system(self, message: str, **kwargs):
        """Log system message with context."""
        kwargs = self._add_context(kwargs)
        if hasattr(self._logger, 'system'):
            self._logger.system(message, **kwargs)
        else:
            # Fallback to info
            self._logger.info(f"[SYSTEM] {message}", **kwargs)
    
    def exception(self, message: str, **kwargs):
        """Log exception with context."""
        kwargs['exc_info'] = True
        kwargs = self._add_context(kwargs)
        self._logger.exception(message, **kwargs)
    
    @property
    def name(self) -> str:
        """Get logger name."""
        return self._logger.name
    
    def setLevel(self, level):
        """Set logger level."""
        self._logger.setLevel(level)
    
    def addHandler(self, handler):
        """Add handler to logger."""
        self._logger.addHandler(handler)
    
    def removeHandler(self, handler):
        """Remove handler from logger."""
        self._logger.removeHandler(handler)
    
    def isEnabledFor(self, level):
        """Check if logger is enabled for level."""
        return self._logger.isEnabledFor(level)