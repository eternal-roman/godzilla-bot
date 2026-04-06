"""Logging handler that bridges Python's logging system into the dashboard event bus.

Attach this handler to the root logger so that every logger.info/warning/error
call across all modules is captured and forwarded to connected WebSocket clients.
"""

import logging
import re

# Pattern to strip ANSI escape codes from log messages
_ANSI_RE = re.compile(r'\033\[[0-9;]*m')


class DashboardLogHandler(logging.Handler):
    """Forwards log records to the EventBus for live streaming to the dashboard."""

    def __init__(self, event_bus) -> None:
        super().__init__()
        self._event_bus = event_bus

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            # Strip ANSI color codes -- the browser renders its own colors
            clean_msg = _ANSI_RE.sub('', msg)
            self._event_bus.add_log(
                level=record.levelname,
                message=clean_msg,
                module=record.module,
                timestamp=record.created,
            )
        except Exception:
            self.handleError(record)
