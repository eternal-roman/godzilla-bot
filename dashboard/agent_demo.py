"""Agent-only demo seed (NOT for end users).

Activated only when env ``GODZILLABOT_AGENT_DEMO=1`` (or true/yes).
Seeds the dashboard event bus and optional DB rows so agents can fully
exercise the UI without API keys or waiting for live cycles.

Never documented in user-facing README as a product mode.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


def agent_demo_enabled() -> bool:
    return os.getenv("GODZILLABOT_AGENT_DEMO", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def demo_prices() -> dict[str, dict[str, Any]]:
    return {
        "BTC/USD": {
            "bid": 64000.0,
            "ask": 64010.0,
            "last": 64005.0,
            "spread_pct": 0.0156,
            "volume": 1200.0,
            "high_24h": 65000.0,
            "low_24h": 63000.0,
        },
        "ETH/USD": {
            "bid": 3200.0,
            "ask": 3201.5,
            "last": 3200.8,
            "spread_pct": 0.0469,
            "volume": 8000.0,
            "high_24h": 3300.0,
            "low_24h": 3100.0,
        },
        "ADA/USD": {
            "bid": 0.45,
            "ask": 0.4505,
            "last": 0.4502,
            "spread_pct": 0.111,
            "volume": 1_500_000.0,
            "high_24h": 0.47,
            "low_24h": 0.43,
        },
        "SOL/USD": {
            "bid": 145.0,
            "ask": 145.2,
            "last": 145.1,
            "spread_pct": 0.137,
            "volume": 50_000.0,
            "high_24h": 150.0,
            "low_24h": 140.0,
        },
    }


def demo_portfolio() -> dict[str, Any]:
    positions = [
        {
            "asset": "BTC",
            "quantity": 0.01,
            "current_price": 64005.0,
            "current_value_usd": 640.05,
            "cost_basis_per_unit": 60000.0,
            "total_invested_usd": 600.0,
            "pnl_usd": 40.05,
            "pnl_pct": 6.675,
            "is_profitable": True,
        },
        {
            "asset": "ETH",
            "quantity": 0.1,
            "current_price": 3200.8,
            "current_value_usd": 320.08,
            "cost_basis_per_unit": 3000.0,
            "total_invested_usd": 300.0,
            "pnl_usd": 20.08,
            "pnl_pct": 6.693,
            "is_profitable": True,
        },
    ]
    return {
        "summary": {
            "total_value_usd": 1960.13,
            "cash_usd": 1000.0,
            "invested_usd": 900.0,
            "unrealized_pnl_usd": 60.13,
            "unrealized_pnl_pct": 6.681,
            "is_profitable": True,
        },
        "positions": positions,
    }


def demo_performance() -> dict[str, Any]:
    return {
        "total_trades": 12,
        "win_count": 7,
        "loss_count": 5,
        "win_rate": 0.583,
        "avg_win_pct": 2.1,
        "avg_loss_pct": -1.4,
        "expectancy": 0.55,
        "profit_factor": 1.8,
        "max_drawdown_pct": 0.042,
        "sharpe_estimate": 1.1,
        "best_pair": "BTC/USD",
        "worst_pair": "ADA/USD",
    }


async def seed_agent_demo(app) -> None:
    """Publish demo state to the event bus (and log once)."""
    if not agent_demo_enabled():
        return

    bus = getattr(app.state, "event_bus", None)
    if bus is None:
        logger.warning("[AgentDemo] no event_bus on app.state")
        return

    now = datetime.now(timezone.utc).isoformat()
    await bus.publish("prices_updated", demo_prices())
    port = demo_portfolio()
    await bus.publish("portfolio_updated", port)
    await bus.publish("performance_updated", demo_performance())
    await bus.publish(
        "session_updated",
        {
            "session": "New York",
            "session_quality": "high",
            "utc_hour": datetime.now(timezone.utc).hour,
        },
    )
    await bus.publish(
        "decision_made",
        {
            "id": 1,
            "timestamp": now,
            "pair": "BTC/USD",
            "action": "HOLD",
            "confidence": 0.72,
            "reasoning": "Agent demo seed decision (not live AI)",
            "price": 64005.0,
            "portfolio_value": 1960.13,
            "outcome": "OPEN",
        },
    )
    logger.warning(
        "[AgentDemo] Seeded dashboard state (GODZILLABOT_AGENT_DEMO=1). "
        "Not for end-user production."
    )
