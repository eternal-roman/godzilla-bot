"""Agent-only demo seed helpers."""

import os

import pytest

from dashboard.agent_demo import (
    agent_demo_enabled,
    demo_performance,
    demo_portfolio,
    demo_prices,
    seed_agent_demo,
)


def test_agent_demo_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GODZILLABOT_AGENT_DEMO", raising=False)
    assert agent_demo_enabled() is False


def test_agent_demo_enabled_flag(monkeypatch):
    monkeypatch.setenv("GODZILLABOT_AGENT_DEMO", "1")
    assert agent_demo_enabled() is True


def test_demo_payload_shapes():
    prices = demo_prices()
    assert "BTC/USD" in prices
    assert prices["BTC/USD"]["last"] > 0
    port = demo_portfolio()
    assert port["summary"]["total_value_usd"] > 0
    assert len(port["positions"]) >= 1
    perf = demo_performance()
    assert perf["total_trades"] > 0


@pytest.mark.asyncio
async def test_seed_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("GODZILLABOT_AGENT_DEMO", raising=False)

    class App:
        class state:
            event_bus = None

    await seed_agent_demo(App())  # must not raise


@pytest.mark.asyncio
async def test_seed_publishes(monkeypatch):
    monkeypatch.setenv("GODZILLABOT_AGENT_DEMO", "1")
    events = []

    class Bus:
        async def publish(self, etype, data):
            events.append((etype, data))

    class App:
        class state:
            event_bus = Bus()

    await seed_agent_demo(App())
    types = [e[0] for e in events]
    assert "prices_updated" in types
    assert "portfolio_updated" in types
    assert "performance_updated" in types
