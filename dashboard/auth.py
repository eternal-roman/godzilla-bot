"""Optional bearer-token authentication for dashboard write endpoints.

Set ``GODZILLABOT_DASHBOARD_TOKEN`` in ``.env`` to enable.  When the env
var is empty or unset, all requests are allowed (open access).
"""

import os
import logging

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

# Paths that require auth when a token is configured.
_PROTECTED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class DashboardAuthMiddleware(BaseHTTPMiddleware):
    """Reject mutating API requests that lack a valid bearer token."""

    def __init__(self, app, token: str = ""):
        super().__init__(app)
        self._token = (token or "").strip()

    async def dispatch(self, request: Request, call_next):
        # No token configured → open access (backwards compatible)
        if not self._token:
            return await call_next(request)

        # Only protect mutating requests to /api paths
        if (request.method in _PROTECTED_METHODS
                and request.url.path.startswith("/api")):
            auth = request.headers.get("Authorization", "")
            if auth != f"Bearer {self._token}":
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized — set Authorization: Bearer <token>"},
                )

        return await call_next(request)
