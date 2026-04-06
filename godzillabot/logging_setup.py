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


def setup_logging(level: str = "INFO", log_file: Optional[str] = None) -> None:
    """Configure application logging.

    Args:
        level: Log level string (DEBUG, INFO, WARNING, ERROR).
        log_file: Optional path to log file.
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Remove existing handlers
    root_logger.handlers.clear()

    # Console handler with clean formatting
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


# FUTURE_RESEARCH [MEDIUM — GATE]:
# Dedicated rotating analysis log for every multi-agent debate cycle.
# Writes structured plain-text records (pair, price, bull/bear reasoning, decision)
# to data/analysis.log for offline strategy review.
# Concrete implementation sketch: setup_analysis_logging() function already exists
#   in research/research_archive.py; add two fields to LoggingConfig in config.py
#   (analysis_log_enabled, analysis_log_file) and wire into TradingOrchestrator.
#   ~30 lines total (config fields + orchestrator calls).
# Gate: after 100 live or dry_run cycles so there is sufficient decision history
#   to make the log worth reading.
# Do NOT implement until the gate condition is met.


def get_logger(name: str) -> logging.Logger:
    """Get a named logger.

    Args:
        name: Logger name (usually __name__).

    Returns:
        Logger instance.
    """
    return logging.getLogger(name)
