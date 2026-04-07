"""Golden checks: trade_risk_pipeline matches RiskManager.assess_trade for BUY."""

from config import RiskConfig, TradingConfig
from services.ai_decision_engine import AIDecision
from services.risk_manager import RiskManager
from services.trade_risk_pipeline import assess_buy_like_trade


def test_assess_buy_like_trade_matches_assess_trade_fresh_managers():
    rc = RiskConfig()
    tc = TradingConfig(confidence_threshold=0.5)
    rm_direct = RiskManager(rc, tc)
    rm_pipe = RiskManager(rc, tc)

    decision = AIDecision(
        action='BUY',
        confidence=0.82,
        reasoning='test',
        pair='BTC/USD',
        suggested_size_pct=rc.max_position_pct,
        stop_loss_pct=0.04,
        take_profit_pct=0.10,
    )
    direct = rm_direct.assess_trade(
        decision,
        current_price=50_000.0,
        atr=800.0,
        portfolio_value_usd=100_000.0,
        cash_available=50_000.0,
        current_positions={},
        session=None,
    )
    piped = assess_buy_like_trade(
        rm_pipe,
        pair='BTC/USD',
        confidence=0.82,
        stop_loss_pct=0.04,
        take_profit_pct=0.10,
        suggested_size_pct=rc.max_position_pct,
        current_price=50_000.0,
        atr=800.0,
        portfolio_value_usd=100_000.0,
        cash_available=50_000.0,
        current_positions={},
        session=None,
    )
    assert direct.approved == piped.approved
    assert abs(direct.position_size_usd - piped.position_size_usd) < 0.02
    assert abs(direct.position_size_qty - piped.position_size_qty) < 1e-6
