"""Integration tests: database operations, portfolio tracking, end-to-end flows."""

import pytest
import asyncio
import os
import tempfile
from decimal import Decimal
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from godzillabot.persistence.database import Database
from godzillabot.persistence.repositories import (
    TradeRepository, PositionRepository, MarketDataRepository,
)
from godzillabot.core.value_objects import Price, Quantity, TradingPair, TradeId, Volume
from godzillabot.core.entities import Trade, Position, MarketData
from godzillabot.core.enums import TradeSide, TradeStatus, OrderType
from godzillabot.services.portfolio_tracker import PortfolioTracker
from godzillabot.services.ai_decision_engine import AIDecision, MarketContext, AIDecisionEngine
from godzillabot.config import AIConfig


# ── Database Fixtures ─────────────────────────────────────────────────

@pytest.fixture
async def db():
    """Create a temporary database for testing."""
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
        db_path = f.name
    database = Database(db_path)
    await database.initialize()
    yield database
    await database.close()
    try:
        os.unlink(db_path)
    except Exception:
        pass


@pytest.fixture
async def trade_repo(db):
    return TradeRepository(db)


@pytest.fixture
async def position_repo(db):
    return PositionRepository(db)


@pytest.fixture
async def market_repo(db):
    return MarketDataRepository(db)


# ── Database / Repository Tests ───────────────────────────────────────

@pytest.mark.asyncio
async def test_trade_save_and_retrieve(trade_repo):
    """Save a trade and retrieve it."""
    trade = Trade.create_market_buy(
        TradingPair('ADA', 'USD'), Quantity(1000), Price(0.65))
    await trade_repo.save(trade)

    retrieved = await trade_repo.get(str(trade.id))
    assert retrieved is not None
    assert retrieved.pair.base == 'ADA'
    assert float(retrieved.quantity.value) == 1000
    assert float(retrieved.price.value) == 0.65


@pytest.mark.asyncio
async def test_position_save_and_find(position_repo):
    """Save a position and find it by asset."""
    pos = Position(
        asset='ADA', quantity=Quantity(5000), entry_price=Price(0.50),
        created_at=datetime.now(),
    )
    await position_repo.save(pos)

    found = await position_repo.find_by_asset('ADA')
    assert found is not None
    assert found.asset == 'ADA'
    assert float(found.quantity.value) == 5000
    assert float(found.entry_price.value) == 0.50


@pytest.mark.asyncio
async def test_open_positions(position_repo):
    """Track open vs closed positions."""
    open_pos = Position(
        asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50),
        created_at=datetime.now(),
    )
    await position_repo.save(open_pos)

    positions = await position_repo.find_open_positions()
    assert len(positions) == 1
    assert positions[0].asset == 'ADA'


@pytest.mark.asyncio
async def test_market_data_save(market_repo):
    """Save and retrieve market data."""
    md = MarketData(
        pair=TradingPair('ADA', 'USD'),
        bid=Price(0.649), ask=Price(0.651), last=Price(0.650),
        volume=Quantity(1000000), timestamp=datetime.now(),
    )
    await market_repo.save(md)

    latest = await market_repo.get_latest('ADA', 'USD')
    assert latest is not None
    assert float(latest.last.value) == 0.650


# ── Portfolio Tracker Tests ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_portfolio_summary_basic(trade_repo, position_repo):
    """Portfolio summary with a single position."""
    # Create a position
    pos = Position(
        asset='ADA', quantity=Quantity(10000), entry_price=Price(0.50),
        created_at=datetime.now(),
    )
    await position_repo.save(pos)

    # Add corresponding buy trade for FIFO
    trade = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(10000), price=Price(0.50),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        executed_at=datetime.now(), executed_price=Price(0.50),
    )
    await trade_repo.save(trade)

    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'ADA/USD': 0.65},
        balances={'USD': 5000, 'ADA': 10000},
    )

    assert summary.cash_usd == 5000
    assert len(summary.positions) == 1
    assert summary.positions[0].asset == 'ADA'
    # 10000 * 0.65 = 6500 current, 10000 * 0.50 = 5000 cost
    assert summary.positions[0].current_value_usd == pytest.approx(6500, rel=0.01)
    assert summary.positions[0].pnl_usd == pytest.approx(1500, rel=0.01)
    assert summary.is_profitable


@pytest.mark.asyncio
async def test_portfolio_pnl_at_loss(trade_repo, position_repo):
    """Portfolio P&L correctly shows loss."""
    pos = Position(
        asset='ADA', quantity=Quantity(10000), entry_price=Price(0.80),
        created_at=datetime.now(),
    )
    await position_repo.save(pos)

    trade = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(10000), price=Price(0.80),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        executed_at=datetime.now(), executed_price=Price(0.80),
    )
    await trade_repo.save(trade)

    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'ADA/USD': 0.65},
        balances={'USD': 2000, 'ADA': 10000},
    )

    assert summary.positions[0].pnl_usd < 0
    assert not summary.positions[0].is_profitable
    assert not summary.is_profitable


@pytest.mark.asyncio
async def test_fifo_cost_basis(trade_repo, position_repo):
    """FIFO cost basis correctly excludes sold lots."""
    # Buy 1000 @ $0.50
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(1000), price=Price(0.50),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(0.50),
    )
    # Buy 1000 @ $0.70
    t2 = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(1000), price=Price(0.70),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(0.70),
    )
    # Sell 500 (FIFO: sells from first lot @ $0.50)
    t3 = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.SELL, quantity=Quantity(500), price=Price(0.60),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 3, 1),
        executed_at=datetime(2025, 3, 1), executed_price=Price(0.60),
    )

    await trade_repo.save(t1)
    await trade_repo.save(t2)
    await trade_repo.save(t3)

    pos = Position(
        asset='ADA', quantity=Quantity(1500), entry_price=Price(0.60),
        created_at=datetime.now(),
    )
    await position_repo.save(pos)

    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'ADA/USD': 0.80},
        balances={'USD': 1000, 'ADA': 1500},
    )

    # After FIFO: remaining = 500 @ $0.50 + 1000 @ $0.70
    # Cost = 500*0.50 + 1000*0.70 = 250 + 700 = $950
    # Value = 1500 * 0.80 = $1200
    # P&L = $250
    assert len(summary.positions) == 1
    assert summary.positions[0].total_invested_usd == pytest.approx(950, rel=0.02)
    assert summary.positions[0].pnl_usd == pytest.approx(250, rel=0.02)


# ── AI Decision Engine Tests ──────────────────────────────────────────

class TestAIDecisionEngine:
    def test_safe_hold_on_failure(self):
        """AI should return HOLD when it fails."""
        config = AIConfig()
        engine = AIDecisionEngine(config)
        decision = engine._safe_hold('ADA/USD', 'test error')
        assert decision.action == 'HOLD'
        assert decision.confidence == 0.0

    def test_prompt_building(self):
        """Prompt should include all context."""
        config = AIConfig()
        engine = AIDecisionEngine(config)

        from godzillabot.services.technical_analysis import compute_rsi
        rsi = compute_rsi([100 + i * 0.3 for i in range(30)])

        context = MarketContext(
            pair='ADA/USD', current_price=0.65,
            indicators={'rsi': rsi} if rsi else {},
            portfolio_value_usd=60000, cash_available_usd=10000,
            current_position_size=5000, current_position_entry=0.55,
            current_pnl_pct=18.18, fee_break_even_pct=0.52,
        )
        prompt = engine._build_prompt(context)
        assert 'ADA/USD' in prompt
        assert '$60,000' in prompt or '60000' in prompt
        assert 'RSI' in prompt


# ── End-to-End Dry Run Test ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_dry_run_cycle(db, trade_repo, position_repo, market_repo):
    """Simulate a complete dry-run trading cycle."""
    from godzillabot.config import Settings
    from godzillabot.bot.orchestrator import TradingOrchestrator

    settings = Settings()
    settings.trading.mode = 'dry_run'
    settings.trading.pairs = ['ADA/USD']
    settings.trading.excluded_pairs = []
    settings.trading.cycle_interval = 1
    settings.trading.scanner_enabled = False

    # Mock exchange
    mock_exchange = AsyncMock()
    mock_exchange.get_balance = AsyncMock(return_value={'USD': 10000, 'ADA': 0})
    mock_exchange.get_market_data = AsyncMock(return_value=MarketData(
        pair=TradingPair('ADA', 'USD'),
        bid=Price(0.649), ask=Price(0.651), last=Price(0.650),
        volume=Quantity(1000000), timestamp=datetime.now(),
    ))
    mock_exchange.fetch_ohlcv = AsyncMock(return_value=[
        [1000000 + i * 14400000, 0.64 + i * 0.001, 0.66 + i * 0.001,
         0.63 + i * 0.001, 0.65 + i * 0.001, 100000]
        for i in range(60)
    ])

    # Mock AI engine
    mock_ai = AsyncMock()
    mock_ai.analyze = AsyncMock(return_value=AIDecision(
        action='HOLD', confidence=0.5, reasoning='test hold',
        pair='ADA/USD', suggested_size_pct=0,
    ))

    from godzillabot.services.risk_manager import RiskManager
    risk_mgr = RiskManager(settings.risk)

    orchestrator = TradingOrchestrator(
        settings=settings, exchange=mock_exchange, db=db,
        ai_engine=mock_ai, risk_manager=risk_mgr,
    )

    # Run single cycle (don't start the loop)
    await orchestrator._run_cycle()

    # Verify market data was fetched
    mock_exchange.get_market_data.assert_called()
    mock_exchange.get_balance.assert_called()
    # Verify AI was consulted
    mock_ai.analyze.assert_called()
