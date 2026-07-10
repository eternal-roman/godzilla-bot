"""Event bus and in-memory state store for the dashboard.

The orchestrator publishes structured events via an async callback.
The EventBus updates the StateStore and broadcasts to all WebSocket
clients through the WebSocketManager.
"""

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class BotState:
    """In-memory snapshot of the bot's current state.

    Updated by EventBus.publish(); read by REST endpoints and the
    WebSocket broadcast loop.  Single-writer (orchestrator), so no
    locking is needed under asyncio's cooperative concurrency.
    """

    # Portfolio
    portfolio: Optional[dict] = None
    positions: list[dict] = field(default_factory=list)

    # Market prices: pair -> {bid, ask, last, spread_pct}
    prices: dict[str, dict] = field(default_factory=dict)

    # Session context
    session: Optional[dict] = None

    # Sentiment
    sentiment: Optional[dict] = None

    # Risk / decisions
    risk_gates: list[dict] = field(default_factory=list)
    last_decision: Optional[dict] = None
    last_risk_assessment: Optional[dict] = None

    # Bot metadata
    bot_status: str = "starting"  # starting | running | paused | halted
    cycle_count: int = 0
    mode: str = "dry_run"
    ws_connected: bool = False
    started_at: Optional[str] = None

    # Recent log entries (ring buffer, last 500)
    logs: list[dict] = field(default_factory=list)

    # Performance snapshot
    performance: Optional[dict] = None


# Maximum log entries kept in memory
_MAX_LOG_ENTRIES = 500


class EventBus:
    """Receives events from the orchestrator, updates state, and broadcasts
    to connected WebSocket clients.

    Usage::

        bus = EventBus()
        # Inject the WS manager after creation so both can reference each other
        bus.set_ws_manager(ws_manager)

        # Pass bus.publish as the orchestrator's event_callback
        orchestrator = TradingOrchestrator(..., event_callback=bus.publish)
    """

    def __init__(self) -> None:
        self.state = BotState()
        self._ws_manager: Any = None  # set via set_ws_manager()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = asyncio.Lock()

    def set_ws_manager(self, ws_manager: Any) -> None:
        self._ws_manager = ws_manager
        # Capture the running event loop (if any) so sync callers like
        # logging handlers can dispatch broadcasts thread-safely. Use
        # ``get_running_loop`` (Python 3.10+ deprecates ``get_event_loop``
        # outside of a running loop) and accept None if called from a
        # non-async context -- publish() will capture it on first await.
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    async def publish(self, event_type: str, data: dict) -> None:
        """Handle an event from the orchestrator.

        Async-safe (uses an asyncio.Lock around state mutation) but NOT
        thread-safe — call from the main event loop only.
        """
        now = datetime.now(timezone.utc).isoformat()

        # Ensure the loop reference is captured the first time we run
        if self._loop is None:
            with contextlib.suppress(RuntimeError):
                self._loop = asyncio.get_running_loop()

        # Update local state based on event type (guarded by lock)
        async with self._lock:
            self._update_state(event_type, data)

        # Broadcast to WebSocket clients
        if self._ws_manager:
            message = json.dumps({
                "type": event_type,
                "ts": now,
                "data": data,
            }, default=str)
            await self._ws_manager.broadcast(message)

    def add_log(self, level: str, message: str, module: str, timestamp: float) -> None:
        """Add a log entry to the in-memory ring buffer (called from DashboardLogHandler)."""
        entry = {
            "level": level,
            "message": message,
            "module": module,
            "ts": datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
        }
        self.state.logs.append(entry)
        if len(self.state.logs) > _MAX_LOG_ENTRIES:
            self.state.logs = self.state.logs[-_MAX_LOG_ENTRIES:]

        # Also broadcast log entry via WS (fire-and-forget). This may be
        # called from non-asyncio threads (logging handlers), so we must
        # dispatch through the captured main event loop instead of using
        # asyncio.ensure_future (which requires a running loop in the
        # current thread).
        if self._ws_manager and self._loop is not None:
            msg = json.dumps(
                {"type": "log_entry", "ts": entry["ts"], "data": entry},
                default=str,
            )
            with contextlib.suppress(Exception):
                asyncio.run_coroutine_threadsafe(
                    self._ws_manager.broadcast(msg), self._loop,
                )

    # ---- internal state update dispatch ----

    def _update_state(self, event_type: str, data: dict) -> None:
        if event_type == "portfolio_updated":
            self.state.portfolio = data.get("summary")
            self.state.positions = data.get("positions", [])
        elif event_type == "prices_updated":
            self.state.prices = data
        elif event_type == "cycle_start":
            self.state.cycle_count = data.get("cycle", self.state.cycle_count)
            self.state.bot_status = "running"
        elif event_type == "cycle_end":
            pass  # cycle_count already set on start
        elif event_type == "decision_made":
            self.state.last_decision = data
        elif event_type == "risk_assessment":
            self.state.last_risk_assessment = data
        elif event_type == "session_updated":
            self.state.session = data
        elif event_type == "sentiment_updated":
            self.state.sentiment = data
        elif event_type == "trade_executed":
            pass  # trades are in DB; decision_made already captures intent
        elif event_type == "circuit_breaker":
            self.state.bot_status = "halted"
        elif event_type == "performance_updated":
            self.state.performance = data
        elif event_type == "ws_status":
            self.state.ws_connected = data.get("connected", False)
        elif event_type == "bot_started":
            self.state.started_at = data.get("started_at")
            self.state.mode = data.get("mode", "dry_run")
            self.state.bot_status = "running"
