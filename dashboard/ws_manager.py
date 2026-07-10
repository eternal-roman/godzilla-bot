"""WebSocket connection manager for broadcasting events to all connected clients."""

import logging
from typing import List

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketManager:
    """Manages active WebSocket connections and broadcasts messages."""

    def __init__(self) -> None:
        self._connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.append(ws)
        logger.info(f"[Dashboard] WebSocket client connected ({len(self._connections)} total)")

    async def disconnect(self, ws: WebSocket) -> None:
        if ws in self._connections:
            self._connections.remove(ws)
        try:
            await ws.close()
        except Exception:
            # Already closed or in a bad state — safe to ignore
            pass
        logger.info(f"[Dashboard] WebSocket client disconnected ({len(self._connections)} total)")

    async def broadcast(self, message: str) -> None:
        """Send a message to all connected clients, removing dead connections."""
        dead: List[WebSocket] = []
        # Snapshot the connection list so a concurrent connect/disconnect
        # cannot mutate the list while we iterate (would raise
        # ``list changed size during iteration``).
        for ws in list(self._connections):
            try:
                await ws.send_text(message)
            except Exception as exc:
                logger.warning(
                    f"[Dashboard] WebSocket broadcast failed ({type(exc).__name__}); "
                    f"dropping client"
                )
                dead.append(ws)
        for ws in dead:
            await self.disconnect(ws)

    @property
    def client_count(self) -> int:
        return len(self._connections)
