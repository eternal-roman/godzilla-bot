"""Phase 2: shadow ledger posts fills with kernel invariants."""

from datetime import datetime, timezone

import pytest

from services.accounting.events import FillEvent
from services.accounting.ledger_bridge import ShadowLedger


def _buy(tid="t1", qty="1", price="100", fee="1"):
    return FillEvent(
        venue="KRAKEN",
        venue_trade_id=tid,
        base="BTC",
        quote="USD",
        side="buy",
        quantity=qty,
        price=price,
        fee=fee,
        fee_currency="USD",
        effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat(),
    )


def _sell(tid="t2", qty="0.4", price="150", fee="0.5"):
    return FillEvent(
        venue="KRAKEN",
        venue_trade_id=tid,
        base="BTC",
        quote="USD",
        side="sell",
        quantity=qty,
        price=price,
        fee=fee,
        fee_currency="USD",
        effective_at=datetime(2026, 1, 2, tzinfo=timezone.utc).isoformat(),
    )


class TestShadowLedger:
    def test_buy_sell_posts_and_hash_stable(self):
        s = ShadowLedger()
        r1 = s.post_fill(_buy())
        assert r1.ok, r1.error
        h1 = r1.audit_hash
        r2 = s.post_fill(_sell())
        assert r2.ok, r2.error
        assert r2.audit_hash != h1
        # idempotent re-post
        r3 = s.post_fill(_buy())
        assert r3.ok and r3.skipped

    def test_open_qty_after_partial_sell(self):
        s = ShadowLedger()
        assert s.post_fill(_buy(qty="1", price="100", fee="0")).ok
        assert s.post_fill(_sell(qty="0.4", price="150", fee="0")).ok
        q = s.open_qty("BTC")
        assert q is not None
        assert float(q) == pytest.approx(0.6)

    def test_fundamental_equation_holds(self):
        s = ShadowLedger()
        s.post_fill(_buy())
        s.post_fill(_sell())
        assert s.ledger.verify_fundamental_equation()

    def test_multi_asset(self):
        s = ShadowLedger()
        eth_buy = FillEvent(
            venue="KRAKEN",
            venue_trade_id="e1",
            base="ETH",
            quote="USD",
            side="buy",
            quantity="2",
            price="2000",
            fee="5",
            fee_currency="USD",
            effective_at="2026-03-01T00:00:00+00:00",
        )
        assert s.post_fill(eth_buy).ok
        assert float(s.open_qty("ETH")) == pytest.approx(2.0)

    def test_compare_open_qty_drift(self):
        s = ShadowLedger()
        s.post_fill(_buy(qty="1", price="100", fee="0"))
        c = s.compare_open_qty("BTC", 1.0)
        assert c["ok"] is True
        c2 = s.compare_open_qty("BTC", 0.5)
        assert c2["ok"] is False

    def test_open_basis_sot(self):
        s = ShadowLedger()
        s.post_fill(_buy(qty="2", price="50", fee="0"))
        b = s.open_basis("BTC")
        assert b is not None
        assert b["qty"] == pytest.approx(2.0)
        assert b["total_cost"] == pytest.approx(100.0)

    def test_funding_deposit(self):
        s = ShadowLedger()
        r = s.post_funding("dep1", "2026-01-01", "1000", "USD", kind="deposit")
        assert r.ok, r.error
        assert s.ledger.verify_fundamental_equation()
        snap = s.snapshot()
        assert snap["equation_ok"]
        assert snap["audit_hash"]
