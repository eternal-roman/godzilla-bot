"""Material trading/accounting integrity: shadow lots, FIFO parity, halt.

These guard money paths that must not silently drift under refactors.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from config import RiskConfig, TradingConfig
from services.accounting.events import FillEvent
from services.accounting.kernel_import import realized_pnl, relief_for
from services.accounting.ledger_bridge import ShadowLedger
from services.portfolio_tracker import PortfolioTracker
from services.position_monitor import PositionMonitor


def _ts(day: str = "2026-01-01") -> str:
    return datetime.fromisoformat(f"{day}T00:00:00+00:00").isoformat()


def _fill(
    tid: str,
    side: str,
    qty: str,
    price: str,
    fee: str = "0",
    fee_currency: str = "USD",
    base: str = "BTC",
    quote: str = "USD",
    day: str = "2026-01-01",
) -> FillEvent:
    return FillEvent(
        venue="KRAKEN",
        venue_trade_id=tid,
        base=base,
        quote=quote,
        side=side,
        quantity=qty,
        price=price,
        fee=fee,
        fee_currency=fee_currency,
        effective_at=_ts(day),
    )


class TestShadowLotEconomics:
    def test_entry_fee_in_open_basis(self):
        """Acquisition cost = notional + quote fee (matches FIFO tracker)."""
        s = ShadowLedger()
        assert s.post_fill(_fill("b1", "buy", "1", "100", fee="4")).ok
        b = s.open_basis("BTC")
        assert b is not None
        assert b["total_cost"] == pytest.approx(104.0)
        assert b["avg_price"] == pytest.approx(104.0)
        assert s.ledger.verify_fundamental_equation()

    def test_partial_sell_remaining_basis_fifo(self):
        """Sell oldest lot first; open basis is residual of fee-inclusive lots."""
        s = ShadowLedger()
        assert s.post_fill(_fill("b1", "buy", "1", "100", fee="0", day="2026-01-01")).ok
        assert s.post_fill(_fill("b2", "buy", "1", "200", fee="0", day="2026-01-02")).ok
        assert s.post_fill(_fill("s1", "sell", "0.5", "150", fee="0", day="2026-01-03")).ok
        # FIFO: half of first lot (cost 50) sold; remain 0.5@100 + 1@200 = 250
        b = s.open_basis("BTC")
        assert b is not None
        assert b["qty"] == pytest.approx(1.5)
        assert b["total_cost"] == pytest.approx(250.0)

    def test_realized_pnl_nets_exit_fee(self):
        """Kernel realized = net proceeds - fee-inclusive basis."""
        s = ShadowLedger()
        assert s.post_fill(_fill("b1", "buy", "1", "100", fee="1")).ok  # basis 101
        assert s.post_fill(_fill("s1", "sell", "1", "150", fee="2")).ok  # net 148
        r = realized_pnl(s.ledger, "BTC", "FIFO")
        assert float(r.total_realized.to_decimal()) == pytest.approx(47.0)  # 148 - 101
        assert float(s.open_qty("BTC") or 0) == pytest.approx(0.0)

    def test_fee_in_base_converted_to_quote_for_basis(self):
        """Kraken fee in received base: convert via fill price into lot cost."""
        s = ShadowLedger()
        # Buy 1 BTC @ 100 USD, fee 0.01 BTC (= 1 USD at fill price)
        r = s.post_fill(
            _fill("b1", "buy", "1", "100", fee="0.01", fee_currency="BTC"),
        )
        assert r.ok, r.error
        b = s.open_basis("BTC")
        assert b is not None
        assert b["total_cost"] == pytest.approx(101.0)

    def test_missing_venue_id_rejected(self):
        s = ShadowLedger()
        ev = FillEvent(
            venue="KRAKEN",
            venue_trade_id="",
            base="BTC",
            quote="USD",
            side="buy",
            quantity="1",
            price="100",
            fee="0",
            fee_currency="USD",
            effective_at=_ts(),
            local_trade_id=None,
        )
        r = s.post_fill(ev)
        assert r.ok is False
        assert "missing" in (r.error or "").lower()

    def test_oversell_fails_closed_on_relief(self):
        """Double-entry may post, but lot relief must fail closed (no phantom P&L)."""
        s = ShadowLedger()
        assert s.post_fill(_fill("b1", "buy", "1", "100")).ok
        assert s.post_fill(_fill("s1", "sell", "2", "100")).ok  # books only
        with pytest.raises(ValueError, match="Oversell"):
            relief_for(s.ledger, "BTC", "FIFO")


class TestShadowFifoParity:
    """Shadow open_basis must match PortfolioTracker float FIFO on same fills."""

    @pytest.fixture
    def tracker(self):
        trade_repo = MagicMock()
        trade_repo.get_trade_history_for_asset = AsyncMock(return_value=[])
        trade_repo.get_implicit_quote_trades = AsyncMock(return_value=[])
        position_repo = MagicMock()
        position_repo.find_open_positions = AsyncMock(return_value=[])
        return PortfolioTracker(trade_repo, position_repo)

    async def test_open_basis_matches_fifo_with_fees(self, tracker):
        trades = [
            {
                "id": "b1",
                "side": "buy",
                "amount": 2.0,
                "price": 50.0,
                "cost": 100.0,
                "fee": {"cost": 1.0},
                "timestamp": "2026-01-01T00:00:00",
                "pair": "BTC/USD",
            },
            {
                "id": "s1",
                "side": "sell",
                "amount": 0.5,
                "price": 60.0,
                "cost": 30.0,
                "fee": {"cost": 0.5},
                "timestamp": "2026-01-02T00:00:00",
                "pair": "BTC/USD",
            },
        ]
        tracker._trade_repo.get_trade_history_for_asset.return_value = trades

        shadow = ShadowLedger()
        assert shadow.post_fill(
            _fill("b1", "buy", "2", "50", fee="1", day="2026-01-01"),
        ).ok
        assert shadow.post_fill(
            _fill("s1", "sell", "0.5", "60", fee="0.5", day="2026-01-02"),
        ).ok
        tracker.set_shadow_ledger(shadow)

        holding = 1.5
        fifo = await tracker._calculate_fifo_cost_basis("BTC", holding)
        via_sot = await tracker._cost_basis_for("BTC", holding)
        shadow_raw = shadow.open_basis("BTC")

        assert shadow_raw is not None
        assert fifo["total_cost"] == pytest.approx(shadow_raw["total_cost"], abs=0.02)
        assert via_sot["total_cost"] == pytest.approx(shadow_raw["total_cost"], abs=0.02)
        assert via_sot["total_cost"] == pytest.approx(fifo["total_cost"], abs=0.02)

    async def test_realized_matches_fifo_tracker(self, tracker):
        tracker._trade_repo.get_trade_history_for_asset.return_value = [
            {
                "id": "b1",
                "side": "buy",
                "amount": 1.0,
                "price": 100.0,
                "cost": 100.0,
                "fee": {"cost": 1.0},
                "timestamp": "2026-01-01T00:00:00",
                "pair": "BTC/USD",
            },
        ]
        shadow = ShadowLedger()
        assert shadow.post_fill(_fill("b1", "buy", "1", "100", fee="1")).ok
        assert shadow.post_fill(_fill("s1", "sell", "1", "150", fee="2")).ok

        fifo_pnl = await tracker.calculate_fifo_realized_pnl(
            "BTC", sell_qty=1.0, exit_price=150.0, exit_fee=2.0,
        )
        kernel = realized_pnl(shadow.ledger, "BTC", "FIFO")
        assert fifo_pnl["pnl_usd"] == pytest.approx(
            float(kernel.total_realized.to_decimal()), abs=0.02,
        )


class TestCircuitBreakerHalt:
    async def test_live_drawdown_halts_permanently(self):
        exchange = AsyncMock()
        position_repo = MagicMock()
        trade_repo = MagicMock()
        db = MagicMock()
        mon = PositionMonitor(
            exchange=exchange,
            position_repo=position_repo,
            trade_repo=trade_repo,
            db=db,
            risk_config=RiskConfig(emergency_drawdown_pct=0.10),
            trading_config=TradingConfig(),
        )
        mon.set_portfolio_peak(100_000.0)
        assert mon.is_halted is False

        await mon._check_circuit_breaker(
            portfolio_value=89_000.0,  # 11% drawdown
            positions=[],
            dry_run=False,
        )
        assert mon.is_halted is True

        # Permanent: further checks no-op via check_positions early return
        position_repo.find_open_positions = AsyncMock(return_value=[MagicMock()])
        actions = await mon.check_positions(dry_run=False)
        assert actions == []
        position_repo.find_open_positions.assert_not_called()

    async def test_dry_run_drawdown_does_not_halt(self):
        mon = PositionMonitor(
            exchange=AsyncMock(),
            position_repo=MagicMock(),
            trade_repo=MagicMock(),
            db=MagicMock(),
            risk_config=RiskConfig(emergency_drawdown_pct=0.10),
            trading_config=TradingConfig(),
        )
        mon.set_portfolio_peak(100_000.0)
        await mon._check_circuit_breaker(89_000.0, [], dry_run=True)
        assert mon.is_halted is False


class TestAdminHaltAuth:
    async def test_halt_requires_token_and_stops_monitor(self):
        """Auth gate + halt side-effects (same contract as bot.admin_server.halt)."""
        from security import tokens_equal

        monitor = MagicMock()
        orch = MagicMock()
        orch._monitor = monitor
        orch._last_portfolio_value = 12_345.0
        orch._running = True
        token = "secret-token"

        async def halt(request: web.Request) -> web.Response:
            provided = request.headers.get("X-Admin-Token", "")
            if not tokens_equal(provided, token):
                return web.Response(status=403, text="Forbidden")
            # Halt trading only; leave loops running for price UI
            orch._monitor.halt(orch._last_portfolio_value)
            return web.json_response({"status": "halted"})

        app = web.Application()
        app.router.add_post("/halt", halt)
        async with TestClient(TestServer(app)) as client:
            bad = await client.post("/halt", headers={"X-Admin-Token": "wrong"})
            assert bad.status == 403
            assert orch._running is True
            monitor.halt.assert_not_called()

            ok = await client.post("/halt", headers={"X-Admin-Token": "secret-token"})
            assert ok.status == 200
            body = await ok.json()
            assert body["status"] == "halted"
            assert orch._running is True  # loops stay up; monitor is_halted gates trades
            monitor.halt.assert_called_once_with(12_345.0)

    async def test_start_admin_server_requires_env_token(self, monkeypatch):
        from bot.admin_server import start_admin_server

        monkeypatch.delenv("GODZILLABOT_ADMIN_TOKEN", raising=False)
        runner = await start_admin_server("127.0.0.1:0", MagicMock())
        assert runner is None
