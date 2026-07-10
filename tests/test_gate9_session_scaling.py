"""Tests for Gate 9: session-based position size scaling."""

from datetime import datetime, timezone

from config import RiskConfig, TradingConfig
from services.risk_manager import RiskManager
from services.ai_decision_engine import AIDecision
from services.technical_analysis import SessionContext


def _make_rm():
    return RiskManager(RiskConfig(), TradingConfig(confidence_threshold=0.5))


def _buy_decision(pair="BTC/USD"):
    return AIDecision(
        action="BUY", confidence=0.85, reasoning="test",
        pair=pair, suggested_size_pct=0.10,
        stop_loss_pct=0.04, take_profit_pct=0.12,
    )


def _session(primary, phase="mid", weekend=False):
    return SessionContext(
        timestamp_utc=datetime(2026, 4, 7, 14, 0, 0, tzinfo=timezone.utc),
        primary_session=primary,
        active_sessions=[primary],
        session_phase=phase,
        volatility_bias="normal",
        is_weekend=weekend,
    )


def _assess(rm, session):
    return rm.assess_trade(
        _buy_decision(), current_price=50_000.0, atr=800.0,
        portfolio_value_usd=100_000.0, cash_available=50_000.0,
        current_positions={}, session=session,
    )


def test_full_size_during_london_ny_overlap():
    rm = _make_rm()
    res_none = _assess(rm, session=None)
    rm2 = _make_rm()
    res_peak = _assess(rm2, _session("london_new_york_overlap"))
    assert res_peak.approved
    assert abs(res_peak.position_size_usd - res_none.position_size_usd) < 1.0


def test_reduced_size_off_hours():
    rm = _make_rm()
    res = _assess(rm, _session("off_hours"))
    rm2 = _make_rm()
    res_full = _assess(rm2, session=None)
    assert res.approved
    # Off-hours = 60% of full size
    assert float(res.position_size_usd) < float(res_full.position_size_usd)
    ratio = float(res.position_size_usd) / float(res_full.position_size_usd)
    assert abs(ratio - 0.60) < 0.05


def test_reduced_size_weekend():
    rm = _make_rm()
    res = _assess(rm, _session("off_hours", weekend=True))
    rm2 = _make_rm()
    res_full = _assess(rm2, session=None)
    assert res.approved
    # Weekend = 50% of full size
    ratio = float(res.position_size_usd) / float(res_full.position_size_usd)
    assert abs(ratio - 0.50) < 0.05


def test_reduced_size_asian():
    rm = _make_rm()
    res = _assess(rm, _session("asian"))
    rm2 = _make_rm()
    res_full = _assess(rm2, session=None)
    assert res.approved
    ratio = float(res.position_size_usd) / float(res_full.position_size_usd)
    assert abs(ratio - 0.80) < 0.05


def test_london_full_size_mid():
    rm = _make_rm()
    res = _assess(rm, _session("london", phase="mid"))
    rm2 = _make_rm()
    res_full = _assess(rm2, session=None)
    assert res.approved
    ratio = float(res.position_size_usd) / float(res_full.position_size_usd)
    assert abs(ratio - 1.0) < 0.05


def test_ny_close_reduced():
    rm = _make_rm()
    res = _assess(rm, _session("new_york", phase="close"))
    rm2 = _make_rm()
    res_full = _assess(rm2, session=None)
    assert res.approved
    ratio = float(res.position_size_usd) / float(res_full.position_size_usd)
    assert abs(ratio - 0.75) < 0.05
