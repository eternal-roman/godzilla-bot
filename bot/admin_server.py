"""Optional loopback-only admin HTTP endpoint for headless halt (POST /halt)."""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Optional

from aiohttp import web

from security import is_loopback_host, tokens_equal

if TYPE_CHECKING:
    from bot.orchestrator import TradingOrchestrator

logger = logging.getLogger(__name__)


def _parse_bind(bind: str) -> tuple[str, int]:
    bind = (bind or "").strip()
    if not bind:
        return "127.0.0.1", 9099
    if ":" in bind:
        host, _, port_s = bind.rpartition(":")
        try:
            return host.strip() or "127.0.0.1", int(port_s)
        except ValueError:
            return host.strip() or "127.0.0.1", 9099
    return bind, 9099


async def start_admin_server(
    bind: str,
    orchestrator: "TradingOrchestrator",
) -> Optional[web.AppRunner]:
    """Listen on ``bind`` (``host:port``). Requires ``GODZILLABOT_ADMIN_TOKEN``.

    Non-loopback hosts are refused (public-safe default).
    """
    token = os.getenv("GODZILLABOT_ADMIN_TOKEN", "").strip()
    if not token:
        logger.warning(
            "[Admin] admin_bind is set but GODZILLABOT_ADMIN_TOKEN is empty — "
            "admin server not started"
        )
        return None

    host, port = _parse_bind(bind)
    if not is_loopback_host(host):
        logger.error(
            "[Admin] refusing non-loopback bind %s:%s — set admin_bind to "
            "127.0.0.1 or localhost only",
            host,
            port,
        )
        return None

    async def halt(request: web.Request) -> web.Response:
        provided = request.headers.get("X-Admin-Token", "")
        if not tokens_equal(provided, token):
            return web.Response(status=403, text="Forbidden")
        # Permanent halt until process restart; leave loops running for price UI
        orchestrator._monitor.halt(orchestrator._last_portfolio_value)
        logger.warning("[Admin] Halt requested via localhost admin API")
        return web.json_response({"status": "halted", "message": "Trading halted"})

    app = web.Application()
    app.router.add_post("/halt", halt)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    logger.info(f"[Admin] Listening on http://{host}:{port} POST /halt")
    return runner


async def stop_admin_server(runner: Optional[web.AppRunner]) -> None:
    if runner:
        await runner.cleanup()
