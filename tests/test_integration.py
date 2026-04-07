"""Integration tests: database operations, portfolio tracking, end-to-end flows."""

import pytest
import asyncio
import os
import tempfile
from decimal import Decimal
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from persistence.database import Database
from persistence.repositories import (
    TradeRepository, PositionRepository, MarketDataRepository,
)
from core.value_objects import Price, Quantity, TradingPair, TradeId
from core.entities import Trade, Position, MarketData
from core.enums import TradeSide, TradeStatus, OrderType
from services.portfolio_tracker import PortfolioTracker
from services.ai_decision_engine import AIDecision, MarketContext, AIDecisionEngine
from config import AIConfig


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


# ── FIFO Cost Basis Edge Cases ────────────────────────────────────────

@pytest.mark.asyncio
async def test_fifo_full_sell(trade_repo, position_repo):
    """Full sell of all holdings: remaining cost basis should be zero."""
    # Buy 1000 @ $1.00
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('SOL', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(1000), price=Price(1.00),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(1.00),
    )
    # Sell all 1000
    t2 = Trade(
        id=TradeId.generate(), pair=TradingPair('SOL', 'USD'),
        side=TradeSide.SELL, quantity=Quantity(1000), price=Price(1.50),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(1.50),
    )
    await trade_repo.save(t1)
    await trade_repo.save(t2)

    tracker = PortfolioTracker(trade_repo, position_repo)
    result = await tracker._calculate_fifo_cost_basis('SOL', 0)
    assert result['total_cost'] == pytest.approx(0.0, abs=0.01)
    assert result['avg_price'] == pytest.approx(0.0, abs=0.01)


@pytest.mark.asyncio
async def test_fifo_no_trade_history(trade_repo, position_repo):
    """No trade history for asset: returns zero cost basis."""
    tracker = PortfolioTracker(trade_repo, position_repo)
    result = await tracker._calculate_fifo_cost_basis('UNKNOWN', 100)
    assert result['total_cost'] == 0.0
    assert result['avg_price'] == 0.0


@pytest.mark.asyncio
async def test_fifo_multiple_partial_sells(trade_repo, position_repo):
    """Multiple partial sells consume buys in FIFO order."""
    # Buy 500 @ $2.00, Buy 500 @ $3.00, Buy 500 @ $4.00
    for i, price in enumerate([2.00, 3.00, 4.00]):
        t = Trade(
            id=TradeId.generate(), pair=TradingPair('DOT', 'USD'),
            side=TradeSide.BUY, quantity=Quantity(500), price=Price(price),
            order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
            created_at=datetime(2025, 1, 1 + i),
            executed_at=datetime(2025, 1, 1 + i), executed_price=Price(price),
        )
        await trade_repo.save(t)

    # Sell 700 (consumes all of lot 1 @ $2.00 and 200 of lot 2 @ $3.00)
    s1 = Trade(
        id=TradeId.generate(), pair=TradingPair('DOT', 'USD'),
        side=TradeSide.SELL, quantity=Quantity(700), price=Price(5.00),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(5.00),
    )
    await trade_repo.save(s1)

    tracker = PortfolioTracker(trade_repo, position_repo)
    result = await tracker._calculate_fifo_cost_basis('DOT', 800)
    # Remaining: 300 @ $3.00 + 500 @ $4.00 = $900 + $2000 = $2900
    assert result['total_cost'] == pytest.approx(2900.0, rel=0.02)
    assert result['avg_price'] == pytest.approx(2900.0 / 800, rel=0.02)


@pytest.mark.asyncio
async def test_fifo_sells_exceed_buys(trade_repo, position_repo):
    """If sells exceed buys (data gap), should handle gracefully with zero cost."""
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('AVAX', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(100), price=Price(10.00),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(10.00),
    )
    t2 = Trade(
        id=TradeId.generate(), pair=TradingPair('AVAX', 'USD'),
        side=TradeSide.SELL, quantity=Quantity(200), price=Price(15.00),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(15.00),
    )
    await trade_repo.save(t1)
    await trade_repo.save(t2)

    tracker = PortfolioTracker(trade_repo, position_repo)
    # All buys consumed by sells, should return 0 cost
    result = await tracker._calculate_fifo_cost_basis('AVAX', 50)
    assert result['total_cost'] == pytest.approx(0.0, abs=0.01)


# ── USDC Pair Cost Basis Tests ────────────────────────────────────────

@pytest.mark.asyncio
async def test_fifo_usdc_pair_trades(trade_repo, position_repo):
    """BTC bought via BTC/USDC should have correct cost basis."""
    # Buy 0.01 BTC @ 69000 USDC (USDC pair)
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('BTC', 'USDC'),
        side=TradeSide.BUY, quantity=Quantity(0.01), price=Price(69000),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(69000),
    )
    await trade_repo.save(t1)

    tracker = PortfolioTracker(trade_repo, position_repo)
    result = await tracker._calculate_fifo_cost_basis('BTC', 0.01)
    # 0.01 * 69000 = $690
    assert result['total_cost'] == pytest.approx(690.0, rel=0.02)
    assert result['avg_price'] == pytest.approx(69000.0, rel=0.02)


@pytest.mark.asyncio
async def test_fifo_mixed_usd_usdc_pairs(trade_repo, position_repo):
    """Trades across both USD and USDC pairs merge correctly in FIFO."""
    # Buy 0.005 BTC @ 65000 USD
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('BTC', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(0.005), price=Price(65000),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(65000),
    )
    # Buy 0.005 BTC @ 70000 USDC
    t2 = Trade(
        id=TradeId.generate(), pair=TradingPair('BTC', 'USDC'),
        side=TradeSide.BUY, quantity=Quantity(0.005), price=Price(70000),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(70000),
    )
    await trade_repo.save(t1)
    await trade_repo.save(t2)

    tracker = PortfolioTracker(trade_repo, position_repo)
    result = await tracker._calculate_fifo_cost_basis('BTC', 0.01)
    # 0.005*65000 + 0.005*70000 = 325 + 350 = $675
    assert result['total_cost'] == pytest.approx(675.0, rel=0.02)
    assert result['avg_price'] == pytest.approx(67500.0, rel=0.02)


@pytest.mark.asyncio
async def test_fifo_usdc_implicit_sells(trade_repo, position_repo):
    """USDC cost basis accounts for USDC spent buying other crypto."""
    # Buy 500 USDC @ $1.00 (USDC/USD trade)
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('USDC', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(500), price=Price(1.00),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(1.00),
    )
    # Buy 0.005 BTC/USDC @ 69000 = spend 345 USDC (implicit USDC sell)
    t2 = Trade(
        id=TradeId.generate(), pair=TradingPair('BTC', 'USDC'),
        side=TradeSide.BUY, quantity=Quantity(0.005), price=Price(69000),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 2, 1),
        executed_at=datetime(2025, 2, 1), executed_price=Price(69000),
    )
    # Buy 1.0 SOL/USDC @ 80 = spend 80 USDC (implicit USDC sell)
    t3 = Trade(
        id=TradeId.generate(), pair=TradingPair('SOL', 'USDC'),
        side=TradeSide.BUY, quantity=Quantity(1.0), price=Price(80),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 3, 1),
        executed_at=datetime(2025, 3, 1), executed_price=Price(80),
    )
    await trade_repo.save(t1)
    await trade_repo.save(t2)
    await trade_repo.save(t3)

    tracker = PortfolioTracker(trade_repo, position_repo)
    # USDC: bought 500, sold 345 + 80 = 425 implicitly. Remaining: 75 USDC
    # FIFO: all from the $1.00 lot, so cost = 75 * $1.00 = $75
    result = await tracker._calculate_fifo_cost_basis('USDC', 75)
    assert result['total_cost'] == pytest.approx(75.0, rel=0.02)
    assert result['avg_price'] == pytest.approx(1.0, rel=0.02)


@pytest.mark.asyncio
async def test_portfolio_summary_usdc_pairs(trade_repo, position_repo):
    """Full portfolio summary with USDC pair trades shows correct P&L."""
    # Buy 1 SOL via SOL/USDC @ $80
    t1 = Trade(
        id=TradeId.generate(), pair=TradingPair('SOL', 'USDC'),
        side=TradeSide.BUY, quantity=Quantity(1.0), price=Price(80),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(80),
    )
    await trade_repo.save(t1)

    pos = Position(
        asset='SOL', quantity=Quantity(1.0), entry_price=Price(80),
        created_at=datetime.now(),
    )
    await position_repo.save(pos)

    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'SOL/USD': 100.0},
        balances={'SOL': 1.0},
    )

    assert len(summary.positions) == 1
    assert summary.positions[0].total_invested_usd == pytest.approx(80.0, rel=0.02)
    assert summary.positions[0].pnl_usd == pytest.approx(20.0, rel=0.02)
    assert summary.positions[0].is_profitable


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

        from services.technical_analysis import compute_rsi
        rsi = compute_rsi([100 + i * 0.3 for i in range(30)])

        context = MarketContext(
            pair='ADA/USD', current_price=0.65,
            indicators={'rsi': rsi} if rsi else {},
            portfolio_value_usd=60000, cash_available_usd=10000,
            current_position_size=5000, current_position_entry=0.55,
            current_unrealized_pnl_pct=18.18, fee_break_even_pct=0.52,
        )
        prompt = engine._build_prompt(context)
        assert 'ADA/USD' in prompt
        assert '$60,000' in prompt or '60000' in prompt
        assert 'RSI' in prompt


# ── End-to-End Dry Run Test ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_dry_run_cycle(db, trade_repo, position_repo, market_repo):
    """Simulate a complete dry-run trading cycle."""
    from config import Settings
    from bot.orchestrator import TradingOrchestrator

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
    # OHLCV: clear uptrend with enough variance to avoid Bollinger squeeze
    # (step 0.003/candle -> bandwidth ~10%, well above 4% squeeze threshold)
    mock_exchange.fetch_ohlcv = AsyncMock(return_value=[
        [1000000 + i * 14400000, 0.46 + i * 0.003, 0.48 + i * 0.003,
         0.45 + i * 0.003, 0.47 + i * 0.003, 100000]
        for i in range(60)
    ])

    # Mock AI engine
    mock_ai = AsyncMock()
    mock_ai.analyze = AsyncMock(return_value=AIDecision(
        action='HOLD', confidence=0.5, reasoning='test hold',
        pair='ADA/USD', suggested_size_pct=0,
    ))

    from services.risk_manager import RiskManager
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


# ── Trade Journal Formula Tests ──────────────────────────────────────

@pytest.mark.asyncio
async def test_journal_formulas_with_known_data(db):
    """Verify expectancy, profit factor, Sharpe, and max drawdown formulas."""
    from services.trade_journal import TradeJournal
    import math

    journal = TradeJournal(db)

    # Insert known trade outcomes (BUY decisions with outcomes)
    trades = [
        # (pair, pnl_usd, pnl_pct, hold_hours)
        ('ADA/USD', 100.0, 5.0, 24.0),    # WIN: +$100, +5%
        ('ADA/USD', -60.0, -3.0, 12.0),   # LOSS: -$60, -3%
        ('BTC/USD', 200.0, 10.0, 48.0),   # WIN: +$200, +10%
        ('BTC/USD', -80.0, -4.0, 6.0),    # LOSS: -$80, -4%
        ('ADA/USD', 50.0, 2.5, 18.0),     # WIN: +$50, +2.5%
    ]

    for pair, pnl_usd, pnl_pct, hold_hrs in trades:
        jid = await journal.record_decision(
            pair=pair, action='BUY', confidence=0.8,
            reasoning='test trade', indicators={},
            price=1.00, portfolio_value_usd=10000.0,
        )
        await journal.record_outcome(
            journal_id=jid, pnl_usd=pnl_usd,
            pnl_pct=pnl_pct, hold_duration_hours=hold_hrs,
        )

    snap = await journal.compute_and_store_metrics()

    # Verify basic counts
    assert snap.total_trades == 5
    assert snap.win_count == 3
    assert snap.loss_count == 2

    # Win rate: 3/5 = 60%
    assert snap.win_rate == pytest.approx(0.60, abs=0.01)

    # Avg win %: (5 + 10 + 2.5) / 3 = 5.833%
    assert snap.avg_win_pct == pytest.approx(5.833, rel=0.01)

    # Avg loss %: (-3 + -4) / 2 = -3.5%
    assert snap.avg_loss_pct == pytest.approx(-3.5, abs=0.01)

    # Expectancy: (0.6 * avg_win_usd) + (0.4 * avg_loss_usd)
    # avg_win_usd = (100+200+50)/3 = 116.67
    # avg_loss_usd = (-60+-80)/2 = -70
    # E = 0.6*116.67 + 0.4*(-70) = 70 - 28 = 42
    assert snap.expectancy == pytest.approx(42.0, rel=0.02)

    # Profit factor: gross_profit / |gross_loss| = 350 / 140 = 2.5
    assert snap.profit_factor == pytest.approx(2.5, rel=0.02)

    # Sharpe estimate: annualized per-trade Sharpe.
    # Tests insert rows within the same second, so timestamp span ≈ 0
    # and the fallback trades_per_year = 365 is used.
    returns = [5.0, -3.0, 10.0, -4.0, 2.5]
    mean_r = sum(returns) / len(returns)  # 2.1
    var = sum((x - mean_r) ** 2 for x in returns) / (len(returns) - 1)
    std_r = math.sqrt(var)
    per_trade = mean_r / std_r
    expected_sharpe = per_trade * math.sqrt(365.0)
    assert snap.sharpe_estimate == pytest.approx(expected_sharpe, rel=0.05)

    # Max drawdown: peak-to-trough on compounding equity curve.
    # Sequence (chronological, reversed from DB DESC): +5%, -3%, +10%, -4%, +2.5%
    # equity: 100 -> 105 -> 101.85 -> 112.035 -> 107.554 -> 110.243
    # peak:   100    105    105       112.035   112.035    112.035
    # dd:     0      0      3.0%     0         4.0%       1.6%
    # Max drawdown ≈ 4.0%
    assert snap.max_drawdown_pct == pytest.approx(4.0, rel=0.10)

    # Verify stored metrics can be retrieved
    latest = await journal.get_latest_metrics()
    assert latest is not None
    assert latest.total_trades == 5
    assert latest.win_rate == pytest.approx(0.60, abs=0.01)


# ── P&L Consistency Tests ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_pnl_consistency_position_entity_vs_portfolio(trade_repo, position_repo):
    """Position entity P&L must match portfolio tracker P&L for same data."""
    # Setup: buy 1000 ADA @ $0.50, current price $0.65
    trade = Trade(
        id=TradeId.generate(), pair=TradingPair('ADA', 'USD'),
        side=TradeSide.BUY, quantity=Quantity(1000), price=Price(0.50),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 1, 1),
        executed_at=datetime(2025, 1, 1), executed_price=Price(0.50),
    )
    await trade_repo.save(trade)

    pos = Position(
        asset='ADA', quantity=Quantity(1000), entry_price=Price(0.50),
        created_at=datetime(2025, 1, 1),
    )
    await position_repo.save(pos)

    current_price = 0.65

    # Method 1: Position entity unrealized P&L
    entity_pnl = float(pos.calculate_unrealized_pnl(Price(current_price)).amount)

    # Method 2: Portfolio tracker P&L (uses FIFO cost basis)
    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'ADA/USD': current_price},
        balances={'USD': 5000, 'ADA': 1000},
    )

    portfolio_pnl = summary.positions[0].pnl_usd

    # Both methods must agree
    assert entity_pnl == pytest.approx(portfolio_pnl, rel=0.01)

    # Method 3: Manual calculation
    expected_pnl = 1000 * (0.65 - 0.50)  # $150
    assert entity_pnl == pytest.approx(expected_pnl, rel=0.01)
    assert portfolio_pnl == pytest.approx(expected_pnl, rel=0.01)


@pytest.mark.asyncio
async def test_pnl_consistency_after_partial_sell(trade_repo, position_repo):
    """P&L consistency after partial sell via FIFO."""
    # Buy 1000 @ $1.00, Buy 1000 @ $2.00, Sell 500 (FIFO: from $1.00 lot)
    for price, date in [(1.00, datetime(2025, 1, 1)), (2.00, datetime(2025, 2, 1))]:
        t = Trade(
            id=TradeId.generate(), pair=TradingPair('ETH', 'USD'),
            side=TradeSide.BUY, quantity=Quantity(1000), price=Price(price),
            order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
            created_at=date, executed_at=date, executed_price=Price(price),
        )
        await trade_repo.save(t)

    sell = Trade(
        id=TradeId.generate(), pair=TradingPair('ETH', 'USD'),
        side=TradeSide.SELL, quantity=Quantity(500), price=Price(1.50),
        order_type=OrderType.MARKET, status=TradeStatus.EXECUTED,
        created_at=datetime(2025, 3, 1), executed_at=datetime(2025, 3, 1),
        executed_price=Price(1.50),
    )
    await trade_repo.save(sell)

    pos = Position(
        asset='ETH', quantity=Quantity(1500), entry_price=Price(1.50),
        created_at=datetime(2025, 1, 1),
    )
    await position_repo.save(pos)

    current_price = 2.50

    tracker = PortfolioTracker(trade_repo, position_repo)
    summary = await tracker.get_portfolio_summary(
        market_prices={'ETH/USD': current_price},
        balances={'USD': 5000, 'ETH': 1500},
    )

    # FIFO: 500 @ $1.00 + 1000 @ $2.00 = $500 + $2000 = $2500 cost
    # Value: 1500 * $2.50 = $3750
    # P&L: $1250
    assert summary.positions[0].total_invested_usd == pytest.approx(2500.0, rel=0.02)
    assert summary.positions[0].pnl_usd == pytest.approx(1250.0, rel=0.02)
    assert summary.positions[0].is_profitable


# ── Trade Lifecycle Test (BUY -> Monitor -> Exit) ────────────────────

@pytest.mark.asyncio
async def test_position_monitor_stop_loss(db, trade_repo, position_repo):
    """Position monitor correctly triggers stop loss exit."""
    from services.position_monitor import PositionMonitor
    from config import RiskConfig, TradingConfig

    # Create position with stop loss at $0.55 (entry @ $0.65)
    pos = Position(
        asset='ADA', quantity=Quantity(1000), entry_price=Price(0.65),
        stop_loss=Price(0.55), take_profit=Price(0.85),
        created_at=datetime(2025, 1, 1),
    )
    await position_repo.save(pos)

    # Mock exchange returning price below stop loss
    mock_exchange = AsyncMock()
    mock_exchange.get_balance = AsyncMock(return_value={'USD': 5000, 'ADA': 1000})
    mock_exchange.get_market_data = AsyncMock(return_value=MarketData(
        pair=TradingPair('ADA', 'USD'),
        bid=Price(0.54), ask=Price(0.55), last=Price(0.54),
        volume=Quantity(500000), timestamp=datetime.now(),
    ))
    # Mock sell order (monitor uses slippage-capped path, not create_order)
    mock_exchange.execute_slippage_capped_remainder = AsyncMock(return_value={
        'id': 'test-order-1', 'filled': 1000, 'average': 0.54,
        'price': 0.54, 'status': 'closed',
    })

    risk_config = RiskConfig()
    trading_config = TradingConfig()
    monitor = PositionMonitor(
        exchange=mock_exchange, position_repo=position_repo,
        trade_repo=trade_repo, db=db,
        risk_config=risk_config, trading_config=trading_config,
    )

    # Run check in LIVE mode (not dry_run)
    actions = await monitor.check_positions(dry_run=False)

    # Should trigger stop loss
    assert len(actions) == 1
    assert actions[0]['reason'] == 'STOP_LOSS'
    assert actions[0]['asset'] == 'ADA'
    assert actions[0]['pnl_usd'] < 0  # loss

    # Verify position was closed in DB
    closed_pos = await position_repo.find_by_asset('ADA')
    assert closed_pos is None  # no open positions for ADA


@pytest.mark.asyncio
async def test_position_monitor_take_profit(db, trade_repo, position_repo):
    """Position monitor correctly triggers take profit exit."""
    from services.position_monitor import PositionMonitor
    from config import RiskConfig, TradingConfig

    # Create position with take profit at $0.85 (entry @ $0.65)
    pos = Position(
        asset='BTC', quantity=Quantity(0.5), entry_price=Price(50000),
        stop_loss=Price(45000), take_profit=Price(60000),
        created_at=datetime(2025, 1, 1),
    )
    await position_repo.save(pos)

    # Mock exchange returning price above take profit
    mock_exchange = AsyncMock()
    mock_exchange.get_balance = AsyncMock(return_value={'USD': 5000, 'BTC': 0.5})
    mock_exchange.get_market_data = AsyncMock(return_value=MarketData(
        pair=TradingPair('BTC', 'USD'),
        bid=Price(61000), ask=Price(61100), last=Price(61000),
        volume=Quantity(500), timestamp=datetime.now(),
    ))
    mock_exchange.execute_slippage_capped_remainder = AsyncMock(return_value={
        'id': 'test-order-2', 'filled': 0.5, 'average': 61000,
        'price': 61000, 'status': 'closed',
    })

    risk_config = RiskConfig()
    trading_config = TradingConfig()
    monitor = PositionMonitor(
        exchange=mock_exchange, position_repo=position_repo,
        trade_repo=trade_repo, db=db,
        risk_config=risk_config, trading_config=trading_config,
    )

    actions = await monitor.check_positions(dry_run=False)

    assert len(actions) == 1
    assert actions[0]['reason'] == 'TAKE_PROFIT'
    assert actions[0]['pnl_usd'] > 0  # profit

    # Verify position was closed
    closed_pos = await position_repo.find_by_asset('BTC')
    assert closed_pos is None


@pytest.mark.asyncio
async def test_position_monitor_dry_run_no_execution(db, trade_repo, position_repo):
    """In dry-run mode, monitor detects triggers but does NOT execute."""
    from services.position_monitor import PositionMonitor
    from config import RiskConfig, TradingConfig

    pos = Position(
        asset='SOL', quantity=Quantity(100), entry_price=Price(20.0),
        stop_loss=Price(18.0), take_profit=Price(30.0),
        created_at=datetime(2025, 1, 1),
    )
    await position_repo.save(pos)

    # Price below stop loss
    mock_exchange = AsyncMock()
    mock_exchange.get_balance = AsyncMock(return_value={'USD': 5000, 'SOL': 100})
    mock_exchange.get_market_data = AsyncMock(return_value=MarketData(
        pair=TradingPair('SOL', 'USD'),
        bid=Price(17.5), ask=Price(17.6), last=Price(17.5),
        volume=Quantity(100000), timestamp=datetime.now(),
    ))

    monitor = PositionMonitor(
        exchange=mock_exchange, position_repo=position_repo,
        trade_repo=trade_repo, db=db,
        risk_config=RiskConfig(), trading_config=TradingConfig(),
    )

    # Dry run: should detect but not execute
    actions = await monitor.check_positions(dry_run=True)

    assert len(actions) == 1
    assert actions[0]['reason'] == 'STOP_LOSS'
    # Exchange create_order should NOT have been called
    mock_exchange.create_order.assert_not_called()
    # Position should still be open
    still_open = await position_repo.find_by_asset('SOL')
    assert still_open is not None
    assert not still_open.is_closed
