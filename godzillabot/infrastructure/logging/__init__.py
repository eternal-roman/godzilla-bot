"""Logging infrastructure with professional interface."""

from .console_formatter import ConsoleFormatter
from .structured_logger import StructuredLogger, LogContext
from .dual_logging_adapter import DualLoggingAdapter, ConsoleLogger
from .setup import setup_logging

__all__ = [
    'ConsoleFormatter',
    'StructuredLogger',
    'LogContext',
    'DualLoggingAdapter',
    'ConsoleLogger',
    'setup_logging',
]