"""FastAPI application factory for the GodzillaBot dashboard.

Creates the app, wires up the trading engine as a background task,
mounts REST routers and the WebSocket endpoint, and serves the
React build as static files.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from dashboard.event_bus import EventBus
from dashboard.ws_manager import WebSocketManager
from dashboard.log_handler import DashboardLogHandler

logger = logging.getLogger(__name__)

# Module-level singletons (set during create_app)
_event_bus: Optional[EventBus] = None
_ws_manager: Optional[WebSocketManager] = None


def get_event_bus() -> EventBus:
    if _event_bus is None:
        raise RuntimeError("EventBus not initialized — call create_app() first")
    return _event_bus


def get_ws_manager() -> WebSocketManager:
    if _ws_manager is None:
        raise RuntimeError("WebSocketManager not initialized — call create_app() first")
    return _ws_manager


def create_app(
    mode: str = "dry_run",
    config_path: str = "config.json",
) -> FastAPI:
    """Build and return the FastAPI application.

    The orchestrator is started as a background task inside the lifespan
    handler, so the entire bot runs within the same process and event loop.
    """
    global _event_bus, _ws_manager

    _event_bus = EventBus()
    _ws_manager = WebSocketManager()
    _event_bus.set_ws_manager(_ws_manager)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Start the trading engine on startup; stop it on shutdown."""
        load_dotenv()

        from config import load_settings
        from logging_setup import setup_logging
        from exchange.kraken_adapter import KrakenExchangeAdapter
        from persistence.database import Database
        from services.ai_decision_engine import AIDecisionEngine
        from services.risk_manager import RiskManager
        from bot.orchestrator import TradingOrchestrator

        settings = load_settings(config_path)
        settings.trading.mode = mode

        setup_logging(
            level=settings.logging.level,
            log_file=settings.logging.log_file if settings.logging.file_enabled else None,
        )

        # Attach dashboard log handler to capture all logging output
        root_logger = logging.getLogger()
        dashboard_handler = DashboardLogHandler(_event_bus)
        dashboard_handler.setLevel(logging.DEBUG)
        root_logger.addHandler(dashboard_handler)

        # Initialize components (mirrors ui/console_app.py)
        api_key = os.getenv('KRAKEN_API_KEY', '')
        api_secret = os.getenv('KRAKEN_SECRET_KEY', '')

        database = Database(settings.trading.db_path)
        await database.initialize()
        await database.validate_on_startup()

        exchange = KrakenExchangeAdapter(
            api_key=api_key,
            api_secret=api_secret,
            timeout=settings.exchange.timeout,
        )
        require_auth = mode != 'dry_run'
        try:
            await exchange.initialize(require_auth=require_auth)
        except Exception as e:
            logger.warning(f"Exchange init warning: {e}")

        ai_engine = AIDecisionEngine(settings.ai)
        risk_manager = RiskManager(settings.risk, trading_config=settings.trading)

        orchestrator = TradingOrchestrator(
            settings=settings,
            exchange=exchange,
            db=database,
            ai_engine=ai_engine,
            risk_manager=risk_manager,
            event_callback=_event_bus.publish,
        )

        # Store references on app.state for routers to access
        app.state.event_bus = _event_bus
        app.state.ws_manager = _ws_manager
        app.state.settings = settings
        app.state.database = database
        app.state.exchange = exchange
        app.state.orchestrator = orchestrator
        app.state.config_path = config_path
        app.state.param_store = orchestrator._param_store
        app.state.learning = orchestrator._learning

        # Publish bot_started event
        await _event_bus.publish("bot_started", {
            "started_at": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
        })

        # Start orchestrator as background task. Attach a done callback so
        # a startup failure (auth error, Kraken outage, etc.) is logged
        # loudly instead of silently leaving the dashboard running against
        # a dead engine.
        engine_task = asyncio.create_task(orchestrator.start())

        def _engine_done(task: asyncio.Task) -> None:
            if task.cancelled():
                return
            exc = task.exception()
            if exc is not None:
                logger.error(
                    f"[Dashboard] Trading engine task crashed: "
                    f"{type(exc).__name__}: {exc}",
                    exc_info=exc,
                )
        engine_task.add_done_callback(_engine_done)
        logger.info(f"[Dashboard] Trading engine started in {mode} mode")

        # Agent-only demo seed (env GODZILLABOT_AGENT_DEMO=1). Not a user feature.
        try:
            from dashboard.agent_demo import agent_demo_enabled, seed_agent_demo
            if agent_demo_enabled():
                await seed_agent_demo(app)
                # Re-seed shortly after so early empty portfolio events don't wipe demo
                async def _reseed() -> None:
                    await asyncio.sleep(3)
                    await seed_agent_demo(app)
                asyncio.create_task(_reseed())
        except Exception as e:
            logger.warning(f"[AgentDemo] seed failed: {e}")

        yield

        # Shutdown
        logger.info("[Dashboard] Shutting down trading engine...")
        try:
            await orchestrator.stop()
        except Exception as e:
            logger.warning(f"[Dashboard] orchestrator.stop() error: {e}")
        engine_task.cancel()
        try:
            await engine_task
        except asyncio.CancelledError:
            pass
        except Exception as e:
            # Engine crashed during shutdown -- log and continue so
            # downstream resources (exchange, database) still close.
            logger.warning(
                f"[Dashboard] Engine task raised during shutdown: {e}"
            )

        try:
            await exchange.close()
        except Exception:
            pass
        try:
            await database.close()
        except Exception:
            pass

        try:
            root_logger.removeHandler(dashboard_handler)
        except Exception:
            pass

    app = FastAPI(
        title="GodzillaBot Dashboard",
        version="0.5.5",
        lifespan=lifespan,
    )

    # CORS for Vite/dev only. Production serves SPA same-origin (no CORS needed).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Optional bearer-token auth on write endpoints
    from dashboard.auth import DashboardAuthMiddleware
    dashboard_token = os.getenv("GODZILLABOT_DASHBOARD_TOKEN", "").strip()
    if dashboard_token:
        app.add_middleware(DashboardAuthMiddleware, token=dashboard_token)
        logger.info("[Dashboard] Auth enabled — write endpoints require Bearer token")

    # Register REST routers
    from dashboard.routers import (
        portfolio, trades, decisions, config,
        backtest, performance, market, status, logs, emergency,
        learning, parameters, strategy_perf,
    )
    app.include_router(status.router, prefix="/api", tags=["status"])
    app.include_router(portfolio.router, prefix="/api", tags=["portfolio"])
    app.include_router(trades.router, prefix="/api", tags=["trades"])
    app.include_router(decisions.router, prefix="/api", tags=["decisions"])
    app.include_router(config.router, prefix="/api", tags=["config"])
    app.include_router(backtest.router, prefix="/api", tags=["backtest"])
    app.include_router(performance.router, prefix="/api", tags=["performance"])
    app.include_router(market.router, prefix="/api", tags=["market"])
    app.include_router(logs.router, prefix="/api", tags=["logs"])
    app.include_router(emergency.router, prefix="/api", tags=["emergency"])
    app.include_router(learning.router, prefix="/api", tags=["learning"])
    app.include_router(parameters.router, prefix="/api", tags=["parameters"])
    app.include_router(strategy_perf.router, prefix="/api", tags=["strategy"])
    from dashboard.routers import accounting as accounting_router
    app.include_router(accounting_router.router, prefix="/api", tags=["accounting"])

    # WebSocket endpoint
    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        # Enforce token auth directly here — BaseHTTPMiddleware does not
        # reliably intercept WebSocket scopes in Starlette.
        token = os.getenv("GODZILLABOT_DASHBOARD_TOKEN", "").strip()
        if token:
            from security import tokens_equal
            supplied = ws.query_params.get("token", "")
            if not tokens_equal(supplied, token):
                await ws.close(code=1008)
                return

        await _ws_manager.connect(ws)
        try:
            while True:
                data = await ws.receive_text()
                # Future: handle client commands (pause/resume)
        except WebSocketDisconnect:
            await _ws_manager.disconnect(ws)
        except Exception:
            await _ws_manager.disconnect(ws)
            try:
                await ws.close()
            except Exception:
                pass

    # Serve React build if it exists (must be last — catch-all)
    frontend_dist = Path(__file__).parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="spa")

    return app
