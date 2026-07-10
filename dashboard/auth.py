"""Optional bearer-token authentication for dashboard endpoints.

Set ``GODZILLABOT_DASHBOARD_TOKEN`` in ``.env`` to enable. When unset, access
is open on the bind host (default loopback only — see main.py LAN guard).
"""

from __future__ import annotations

import logging

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from security import tokens_equal

logger = logging.getLogger(__name__)

_PROTECTED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_PROTECTED_GET_PATHS = {
    "/api/config",
    "/api/parameters",
    "/api/parameters/history",
    "/api/learning/proposals",
}


class DashboardAuthMiddleware(BaseHTTPMiddleware):
    """Require Bearer token for mutating /api and selected GET endpoints when configured."""

    def __init__(self, app, token: str = ""):
        super().__init__(app)
        self._token = (token or "").strip()

    async def dispatch(self, request: Request, call_next):
        if not self._token:
            return await call_next(request)

        if request.method in _PROTECTED_METHODS and request.url.path.startswith("/api"):
            if not self._authorized(request):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — set Authorization: Bearer <token>"},
                )

        normalized = request.url.path.rstrip("/")
        if request.method == "GET" and normalized in _PROTECTED_GET_PATHS:
            if not self._authorized(request):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — set Authorization: Bearer <token>"},
                )

        # WebSocket auth is in dashboard/app.py (middleware does not see WS scopes).
        return await call_next(request)

    def _authorized(self, request: Request) -> bool:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        provided = auth[7:]
        return tokens_equal(provided, self._token)
