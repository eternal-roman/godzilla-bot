"""Logging setup and structured logger."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Optional


class ConsoleFormatter(logging.Formatter):
    """Clean console formatter matching GodzillaBot style."""

    def format(self, record: logging.LogRecord) -> str:
        # Skip the standard prefix for trading output (already formatted)
        msg = record.getMessage()
        if msg.startswith('\033') or msg.startswith('['):
            return msg
        # Standard log format
        level = record.levelname
        return f"[{level}] {msg}"


def setup_logging(
    level: str = "INFO",
    log_file: Optional[str] = None,
    console_enabled: bool = True,
) -> None:
    """Configure application logging.

    Args:
        level: Log level string (DEBUG, INFO, WARNING, ERROR).
        log_file: Optional path to log file.
        console_enabled: Whether to add console handler (default True).
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Remove existing handlers
    root_logger.handlers.clear()

    # Console handler with clean formatting
    if console_enabled:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(ConsoleFormatter())
        root_logger.addHandler(console_handler)

    # File handler if specified (rotates at 10 MB, keeps 5 backups)
    if log_file:
        from pathlib import Path
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding='utf-8',
        )
        file_handler.setFormatter(logging.Formatter(
            '%(asctime)s [%(levelname)s] %(name)s: %(message)s'
        ))
        root_logger.addHandler(file_handler)


