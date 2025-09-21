"""Logging setup utilities."""

import logging
import sys
from pathlib import Path
from typing import Optional, Union, TextIO
from logging.handlers import RotatingFileHandler

from .console_formatter import ConsoleFormatter
from .structured_logger import StructuredLogger
from .dual_logging_adapter import DualLoggingAdapter
from godzillabot.shared.constants import LogLevels


def setup_logging(
    name: str = "godzillabot",
    level: Union[str, int] = "INFO",
    console_enabled: bool = True,
    file_enabled: bool = False,
    log_file: Optional[str] = None,
    log_dir: Optional[str] = None,
    max_file_size: int = 10_485_760,  # 10MB
    backup_count: int = 5,
    show_time: bool = False,
    show_name: bool = False,
    console_stream: Optional[TextIO] = None
) -> StructuredLogger:
    """Set up logging with console and optional file output.
    
    Args:
        name: Logger name
        level: Log level (string or int)
        console_enabled: Enable console output
        file_enabled: Enable file output
        log_file: Specific log file path
        log_dir: Directory for log files (used if log_file not specified)
        max_file_size: Maximum size of log file before rotation
        backup_count: Number of backup files to keep
        show_time: Show timestamps in console output
        show_name: Show logger names in console output
        console_stream: Stream for console output (default: sys.stdout)
        
    Returns:
        Configured StructuredLogger instance
    """
    # Create logger
    logger = StructuredLogger(name)
    
    # Set level
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(level)
    
    # Remove existing handlers
    for handler in logger._logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Console handler
    if console_enabled:
        console_handler = logging.StreamHandler(console_stream or sys.stdout)
        console_handler.setLevel(level)
        
        # Use our console formatter with professional interface
        console_formatter = ConsoleFormatter(
            show_time=show_time,
            show_name=show_name
        )
        console_handler.setFormatter(console_formatter)
        
        logger.addHandler(console_handler)
    
    # File handler
    if file_enabled:
        # Determine log file path
        if log_file:
            file_path = Path(log_file)
        else:
            # Use log_dir or default
            if log_dir:
                log_dir_path = Path(log_dir)
            else:
                log_dir_path = Path("logs")
            
            # Create directory if needed
            log_dir_path.mkdir(parents=True, exist_ok=True)
            
            # Create log file path
            file_path = log_dir_path / f"{name}.log"
        
        # Create rotating file handler
        file_handler = RotatingFileHandler(
            str(file_path),
            maxBytes=max_file_size,
            backupCount=backup_count
        )
        file_handler.setLevel(level)
        
        # Use standard formatter for file output (includes all details)
        file_formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        file_handler.setFormatter(file_formatter)
        
        logger.addHandler(file_handler)
    
    # Register custom log levels globally
    logging.addLevelName(LogLevels.SUCCESS, "SUCCESS")
    logging.addLevelName(LogLevels.SYSTEM, "SYSTEM")
    
    return logger


def get_logger(name: str) -> StructuredLogger:
    """Get a logger instance.
    
    Args:
        name: Logger name
        
    Returns:
        StructuredLogger instance
    """
    return StructuredLogger(name)


def configure_root_logger(
    level: Union[str, int] = "INFO",
    console_enabled: bool = True,
    file_enabled: bool = False,
    log_file: Optional[str] = None
):
    """Configure the root logger.
    
    Args:
        level: Log level
        console_enabled: Enable console output
        file_enabled: Enable file output
        log_file: Log file path
    """
    setup_logging(
        name="",  # Root logger
        level=level,
        console_enabled=console_enabled,
        file_enabled=file_enabled,
        log_file=log_file
    )