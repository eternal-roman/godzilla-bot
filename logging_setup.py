"""Logging setup and structured logger."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from typing import Optional


class ConsoleFormatter(logging.Formatter):
    """Clean console formatter matching GodzillaBot style."""

    def format(self, record: logging.LogRecord) -> str:
        # Skip the standard prefix only for ANSI-colored trading output.
        # Messages starting with '[' (e.g. "[DB] ...", "[Exchange] ...") are
        # tag prefixes, NOT pre-formatted log lines -- they still need the
        # [LEVEL] prefix so WARNING/ERROR severity is visible in console.
        msg = record.getMessage()
        if msg.startswith('\033'):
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
    if isinstance(level, int):
        level_num = level
    else:
        level_str = str(level).upper()
        level_num = getattr(logging, level_str, None)
        if not isinstance(level_num, int):
            # Unknown level string -- warn loudly so operator notices.
            sys.stderr.write(
                f"logging_setup: unknown log level '{level}', falling back to INFO\n"
            )
            level_num = logging.INFO
    root_logger.setLevel(level_num)

    # Remove existing handlers, closing each to release file descriptors
    for h in list(root_logger.handlers):
        try:
            h.close()
        except Exception:
            pass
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


