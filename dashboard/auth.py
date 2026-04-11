"""Optional bearer-token authentication for dashboard endpoints.

Set ``GODZILLABOT_DASHBOARD_TOKEN`` in ``.env`` to enable.  When the env
var is empty or unset, all requests are allowed (open access).
"""

import hmac
import logging

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

# Paths that require auth when a token is configured.
_PROTECTED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_PROTECTED_GET_PATHS = {
    "/api/config",
    "/api/parameters",
    "/api/parameters/history",
    "/api/learning/proposals",
}


class DashboardAuthMiddleware(BaseHTTPMiddleware):
    """Reject mutating API requests and WebSocket connections that lack a valid bearer token."""

    def __init__(self, app, token: str = ""):
        super().__init__(app)
        self._token = (token or "").strip()

    async def dispatch(self, request: Request, call_next):
        # No token configured → open access (backwards compatible)
        if not self._token:
            return await call_next(request)

        # Protect mutating requests to /api paths
        if (request.method in _PROTECTED_METHODS
                and request.url.path.startswith("/api")):
            if not self._check_token(request):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — set Authorization: Bearer <token>"},
                )

        # Protect specific GET endpoints that expose sensitive config/state
        if (request.method == "GET"
                and request.url.path in _PROTECTED_GET_PATHS):
            if not self._check_token(request):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — set Authorization: Bearer <token>"},
                )

        # Protect WebSocket endpoint
        if request.url.path == "/ws":
            token_param = request.query_params.get("token", "")
            if not hmac.compare_digest(token_param, self._token):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — pass ?token=<token> for WebSocket"},
                )

        return await call_next(request)

    def _check_token(self, request: Request) -> bool:
        auth = request.headers.get("Authorization", "")
        expected = f"Bearer {self._token}"
        return hmac.compare_digest(auth, expected)
