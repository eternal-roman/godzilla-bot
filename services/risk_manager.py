"""Risk management: position sizing, risk gates, stop loss management.

All trading decisions pass through here before execution.
Uses ATR-based volatility-normalized position sizing with adaptive
risk based on win rate and portfolio drawdown tracking.
"""

import logging
from dataclasses import dataclass
from typing import Dict, Optional
from decimal import Decimal

from config import RiskConfig, TradingConfig
from services.ai_decision_engine import AIDecision
from services.fee_calculator import calculate_fees
from services.technical_analysis import SessionContext
from constants import Colors

logger = logging.getLogger(__name__)


@dataclass
class RiskAssessment:
    """Result of risk gate evaluation."""
    approved: bool
    position_size_usd: Decimal  # approved trade size in USD (Decimal per ledger-audit)
    position_size_qty: Decimal  # approved quantity of asset
    stop_loss_price: Decimal
    take_profit_price: Decimal
    risk_usd: Decimal  # max loss if stop hit
    reward_usd: Decimal  # potential gain at target
    reward_risk_ratio: Decimal
    rejection_reason: Optional[str] = None
    order_type: str = 'limit'  # 'limit' for entries, 'market' for emergency exits


@dataclass
class GridDeploymentAssessment:
    """Result of grid-specific risk checks (capital + shared preflight gates)."""
    approved: bool
    rejection_reason: Optional[str] = None


class RiskManager:
    """Validates and sizes trades based on risk parameters with learning.

    Includes compounding position sizer that scales risk based on:
      - Portfolio growth (geometric: risk % of CURRENT portfolio, not initial)
      - Win rate (boost when winning, reduce when losing)
      - Profit lock-in (raise floor after meaningful growth)
    """

    MIN_TRADE_SIZE_USD = 10.0  # Exchange minimum + fees viability floor
    # Session gates require higher confidence than the base threshold to
    # compensate for lower liquidity / wider spreads.
    OFF_HOURS_CONFIDENCE_FLOOR = 0.80

    def __init__(
        self,
        config: RiskConfig,
        trading_config: Optional[TradingConfig] = None,
    ):
        self._config = config
        # Pull the user-configurable confidence threshold from TradingConfig
        # so config.json changes actually take effect. Fall back to 0.65 when
        # the orchestrator does not inject a TradingConfig (unit tests).
        self._confidence_threshold: float = (
            trading_config.confidence_threshold if trading_config is not None else 0.65
        )
        self._daily_pnl: Decimal = Decimal('0')
        self._portfolio_peak: Decimal = Decimal('0')
        self._portfolio_floor: Decimal = Decimal('0')  # profit lock-in floor
        self._initial_capital: Decimal = Decimal('0')   # set on first trade

        # Win rate tracking for adaptive sizing
        self._recent_win_rate: Optional[float] = None
        self._total_trades_tracked: int = 0

        # Parameter store (injected after construction via set_param_store)
        self._param_store = None

    @property
    def _session_confidence_floor(self) -> float:
        """Session confidence floor from ParameterStore, with class constant fallback."""
        if self._param_store:
            return self._param_store.get_float('risk.session_floor')
        return self.OFF_HOURS_CONFIDENCE_FLOOR

    def set_param_store(self, store) -> None:
        """Inject ParameterStore after construction.

        The RiskManager is created externally (dashboard/console) before
        the ParameterStore is initialized, so we use late injection.
        """
        self._param_store = store

    def update_portfolio_peak(self, value: Decimal) -> None:
        """Synchronize the portfolio peak from external sources (e.g. orchestrator).

        This keeps the risk manager's peak in sync with the position monitor's
        peak so that drawdown calculations are consistent.

        Args:
            value: Current portfolio value in USD (Decimal).
        """
        if value > self._portfolio_peak:
            self._portfolio_peak = value

    def update_win_rate(self, win_rate: float, total_trades: int) -> None:
        """Update win rate from journal metrics for adaptive sizing.

        Args:
            win_rate: Recent win rate (0.0-1.0).
            total_trades: Total trades the win rate is based on.
        """
        self._recent_win_rate = win_rate
        self._total_trades_tracked = total_trades

    def _preflight_entry_gates(
        self,
        pair: str,
        action: str,
        confidence: float,
        portfolio_value_usd: float,
        cash_available: float,
        current_positions: Dict[str, float],
        session: Optional[SessionContext],
        *,
        grid_deploy: bool = False,
        grid_pair_base: Optional[str] = None,
        extra_investable_required_usd: float = 0.0,
    ) -> Optional[RiskAssessment]:
        """Shared gates 0-5 for new capital deployment (BUY or grid).

        Returns a rejection RiskAssessment, or None if passed.
        """
        entry_like = grid_deploy or (action == 'BUY')

        # -- Gate 0: Session-based entry restrictions --
        if session and entry_like:
            session_floor = self._session_confidence_floor
            if (session.primary_session == 'off_hours'
                    and confidence < session_floor):
                return self._reject(
                    f"Off-hours session (21:00-00:00 UTC): "
                    f"confidence {confidence:.0%} below "
                    f"{session_floor:.0%} threshold "
                    f"for low-liquidity periods",
                    pair=pair,
                )
            if session.is_weekend and confidence < session_floor:
                return self._reject(
                    f"Weekend trading: confidence {confidence:.0%} below "
                    f"{session_floor:.0%} threshold "
                    f"(reduced volume, wider spreads)",
                    pair=pair,
                )

        # -- Gate 1: Confidence threshold --
        if confidence < self._confidence_threshold:
            return self._reject(
                f"Confidence too low: {confidence:.0%} "
                f"< {self._confidence_threshold:.0%}",
                pair=pair,
            )

        # -- Gate 2: Daily loss limit --
        pv_for_gate = Decimal(str(portfolio_value_usd))
        if self._daily_pnl < -(pv_for_gate * Decimal(str(self._config.max_daily_loss_pct))):
            return self._reject(
                f"Daily loss limit reached: ${float(self._daily_pnl):,.2f} "
                f"(limit: ${float(pv_for_gate * Decimal(str(self._config.max_daily_loss_pct))):,.2f})",
                pair=pair,
            )

        # -- Gate 3: Max open positions --
        if grid_deploy and grid_pair_base:
            if (grid_pair_base not in current_positions
                    and len(current_positions) >= self._config.max_open_positions):
                return self._reject(
                    f"Max positions reached: {len(current_positions)}"
                    f"/{self._config.max_open_positions} "
                    f"(grid would open new {grid_pair_base} exposure)",
                    pair=pair,
                )
        elif action == 'BUY' and len(current_positions) >= self._config.max_open_positions:
            return self._reject(
                f"Max positions reached: {len(current_positions)}"
                f"/{self._config.max_open_positions}",
                pair=pair,
            )

        # -- Gate 4: Cash reserve + optional minimum deploy size --
        min_cash = portfolio_value_usd * self._config.min_cash_reserve_pct
        investable_cash = max(0, cash_available - min_cash)

        if entry_like and investable_cash <= 0:
            return self._reject(
                f"Insufficient cash after reserve: ${cash_available:,.2f} "
                f"(reserve: ${min_cash:,.2f})",
                pair=pair,
            )
        if extra_investable_required_usd > 0 and investable_cash < extra_investable_required_usd:
            return self._reject(
                f"Grid needs ${extra_investable_required_usd:,.2f} investable cash "
                f"after reserve, have ${investable_cash:,.2f}",
                pair=pair,
            )

        # -- Gate 5: Portfolio drawdown circuit breaker --
        effective_peak = self._portfolio_peak
        pv_gate = Decimal(str(portfolio_value_usd))
        if effective_peak > 0:
            drawdown = (effective_peak - pv_gate) / effective_peak
            emergency_pct = getattr(self._config, 'emergency_drawdown_pct', 0.10)
            # Pre-trigger at 80% of configured circuit-breaker (e.g., 8% if
            # emergency_drawdown_pct=10%) to block new entries before full halt.
            if entry_like and drawdown >= Decimal(str(emergency_pct * 0.8)):
                return self._reject(
                    f"Near drawdown limit: {float(drawdown):.1%} "
                    f"(threshold: {emergency_pct:.0%}). No new positions.",
                    pair=pair,
                )

        return None

    def assess_grid_deployment(
        self,
        pair_symbol: str,
        grid_allocation_usd: float,
        grid_spacing: float,
        current_price: float,
        portfolio_value_usd: float,
        cash_available: float,
        current_positions: Dict[str, float],
        total_grid_committed_usd: float,
        pair_grid_committed_usd: float,
        session: Optional[SessionContext],
        grid_min_confidence: float,
        fee_edge_multiplier: float = 1.5,
    ) -> GridDeploymentAssessment:
        """Apply the same portfolio/session gates as BUY trades plus grid caps.

        Args:
            pair_symbol: Full pair e.g. ADA/USD.
            grid_allocation_usd: Capital assigned to this grid deployment.
            grid_spacing: Price step between levels (quote currency).
            total_grid_committed_usd: Sum of capital_allocated across active grids.
            pair_grid_committed_usd: Existing grid capital on this pair (usually 0
                for new deploy after cancel).
        """
        pair = pair_symbol
        base = pair_symbol.split('/')[0] if '/' in pair_symbol else pair_symbol

        rej = self._preflight_entry_gates(
            pair, 'BUY', grid_min_confidence,
            portfolio_value_usd, cash_available, current_positions, session,
            grid_deploy=True,
            grid_pair_base=base,
            extra_investable_required_usd=grid_allocation_usd,
        )
        if rej:
            return GridDeploymentAssessment(
                approved=False, rejection_reason=rej.rejection_reason)

        # Session liquidity: grids need tighter books than a single limit entry
        if session:
            scale = self._session_size_multiplier(session)
            if scale < 0.75:
                return GridDeploymentAssessment(
                    approved=False,
                    rejection_reason=(
                        f"Session liquidity scale {scale:.0%} too low for grid trading"
                    ),
                )

        # Win-rate: same spirit as Gate 8 — block new grid when losing badly
        wr_halve = (
            self._param_store.get_float('risk.win_rate_halve_threshold')
            if self._param_store else 0.40
        )
        if (self._recent_win_rate is not None
                and self._total_trades_tracked >= 10
                and self._recent_win_rate < wr_halve):
            return GridDeploymentAssessment(
                approved=False,
                rejection_reason=(
                    f"Win rate {self._recent_win_rate:.0%} below "
                    f"{wr_halve:.0%} — no new grid deployment"
                ),
            )

        positions_exposure = sum(current_positions.values())
        total_at_risk = (
            positions_exposure + total_grid_committed_usd + grid_allocation_usd
        )
        max_invested = portfolio_value_usd * self._config.max_total_invested_pct
        if total_at_risk > max_invested:
            return GridDeploymentAssessment(
                approved=False,
                rejection_reason=(
                    f"Total at risk ${total_at_risk:,.2f} exceeds "
                    f"max invested {self._config.max_total_invested_pct:.0%} "
                    f"(${max_invested:,.2f})"
                ),
            )

        pos_usd = current_positions.get(base, 0.0)
        pair_cap = portfolio_value_usd * self._config.max_position_pct
        pair_total = pos_usd + pair_grid_committed_usd + grid_allocation_usd
        if pair_total > pair_cap:
            return GridDeploymentAssessment(
                approved=False,
                rejection_reason=(
                    f"Pair exposure ${pair_total:,.2f} for {base} exceeds "
                    f"max position {self._config.max_position_pct:.0%} "
                    f"(${pair_cap:,.2f})"
                ),
            )

        if current_price > 0 and grid_spacing > 0:
            spacing_pct = (grid_spacing / current_price) * 100.0
            fees = calculate_fees(
                Decimal(str(max(grid_allocation_usd, self.MIN_TRADE_SIZE_USD))),
                entry_type='maker', exit_type='taker',
            )
            be = float(fees.break_even_pct)
            if spacing_pct < be * fee_edge_multiplier:
                return GridDeploymentAssessment(
                    approved=False,
                    rejection_reason=(
                        f"Grid spacing {spacing_pct:.3f}% < "
                        f"{fee_edge_multiplier}x fee break-even ~{be * fee_edge_multiplier:.3f}%"
                    ),
                )

        logger.info(
            f"{Colors.SUCCESS}[Risk]{Colors.RESET} "
            f"GRID APPROVED: {pair_symbol} alloc ${grid_allocation_usd:,.2f}"
        )
        return GridDeploymentAssessment(approved=True)

    def assess_trade(
        self,
        decision: AIDecision,
        current_price: float,
        atr: Optional[float],
        portfolio_value_usd: float,
        cash_available: float,
        current_positions: Dict[str, float],  # asset -> value in USD
        session: Optional[SessionContext] = None,
    ) -> RiskAssessment:
        """Evaluate a trade decision against risk rules.

        Args:
            decision: AI decision to validate.
            current_price: Current market price.
            atr: Average True Range (for volatility-based sizing). Can be None.
            portfolio_value_usd: Total portfolio value in USD.
            cash_available: Available cash in USD.
            current_positions: Map of asset -> USD value of open positions.
            session: Current FOREX session context for time-aware adjustments.

        Returns:
            RiskAssessment with approved size and levels, or rejection.
        """
        pair = getattr(decision, 'pair', '?')

        # Normalize all monetary inputs to Decimal immediately (ledger-audit fix: no float money)
        pv = Decimal(str(portfolio_value_usd))
        cash = Decimal(str(cash_available))
        price = Decimal(str(current_price))
        pos_map: Dict[str, Decimal] = {k: Decimal(str(v)) for k, v in (current_positions or {}).items()}

        # Update portfolio peak on EVERY call (not just approved BUYs).
        # Save previous peak for _adaptive_risk_pct profit lock-in detection.
        previous_peak = self._portfolio_peak
        if pv > self._portfolio_peak:
            self._portfolio_peak = pv

        if decision.action == 'HOLD':
            z = Decimal('0')
            return RiskAssessment(
                approved=False, position_size_usd=z, position_size_qty=z,
                stop_loss_price=z, take_profit_price=z,
                risk_usd=z, reward_usd=z, reward_risk_ratio=z,
                rejection_reason="HOLD decision - no trade needed",
            )

        pre = self._preflight_entry_gates(
            pair, decision.action, decision.confidence,
            float(pv), float(cash), {k: float(v) for k, v in pos_map.items()}, session,
        )
        if pre:
            return pre

        min_cash = pv * Decimal(str(self._config.min_cash_reserve_pct))
        investable_cash = max(Decimal('0'), cash - min_cash)

        # -- Position sizing --
        if decision.action == 'BUY':
            position_size_usd = self._calculate_position_size(
                decision, float(price), atr, float(pv), float(investable_cash),
                previous_peak=previous_peak,
            )
        else:
            position_size_usd = Decimal('0')

        # -- Stop loss and take profit (keep pct as float for now, convert prices) --
        stop_loss_pct = decision.stop_loss_pct or self._default_stop_loss_pct(atr, float(price))
        take_profit_pct = decision.take_profit_pct or (stop_loss_pct * 2.5)

        if decision.action == 'BUY':
            stop_loss_price = price * (Decimal('1') - Decimal(str(stop_loss_pct)))
            take_profit_price = price * (Decimal('1') + Decimal(str(take_profit_pct)))
        else:
            stop_loss_price = price * (Decimal('1') + Decimal(str(stop_loss_pct)))
            take_profit_price = price * (Decimal('1') - Decimal(str(take_profit_pct)))

        # -- Gate 6: Reward/Risk ratio --
        risk_usd = position_size_usd * Decimal(str(stop_loss_pct))
        reward_usd = position_size_usd * Decimal(str(take_profit_pct))
        rr_ratio = (reward_usd / risk_usd) if risk_usd > 0 else Decimal('0')

        rr_min = (
            self._param_store.get_float('risk.rr_min')
            if self._param_store else 1.5
        )
        if decision.action == 'BUY' and rr_ratio < Decimal(str(rr_min)):
            return self._reject(
                f"R:R ratio too low: {float(rr_ratio):.1f} < {rr_min:.1f}", pair=pair
            )

        # -- Gate 7: Fee viability (maker entry, taker exit for SL/TP) --
        fees = calculate_fees(
            position_size_usd if isinstance(position_size_usd, Decimal) else Decimal(str(position_size_usd)),
            entry_type='maker', exit_type='taker',
        )
        fee_viability_pct = (
            self._param_store.get_float('risk.fee_viability_pct')
            if self._param_store else 0.30
        )
        if fees.break_even_pct > Decimal(str(take_profit_pct * 100 * fee_viability_pct)):
            return self._reject(
                f"Fees eat too much of profit: break-even {float(fees.break_even_pct):.2f}% "
                f"vs target {take_profit_pct * 100:.2f}%",
                pair=pair,
            )

        # -- Gate 8: Win-rate adjusted sizing (reduce if losing) --
        wr_halve = (
            self._param_store.get_float('risk.win_rate_halve_threshold')
            if self._param_store else 0.40
        )
        if (self._recent_win_rate is not None
                and self._total_trades_tracked >= 10
                and self._recent_win_rate < wr_halve
                and decision.action == 'BUY'):
            original_size = position_size_usd
            position_size_usd = position_size_usd * Decimal('0.5')
            logger.info(
                f"{Colors.WARNING}[Risk]{Colors.RESET} "
                f"Win rate low ({self._recent_win_rate:.0%}): "
                f"size reduced ${original_size:,.2f} -> ${position_size_usd:,.2f}"
            )
            # Recalculate risk/reward
            risk_usd = position_size_usd * Decimal(str(stop_loss_pct))
            reward_usd = position_size_usd * Decimal(str(take_profit_pct))

        # -- Gate 9: Session-based position size scaling --
        if session and decision.action == 'BUY':
            session_scale = self._session_size_multiplier(session)
            if session_scale < 1.0:
                original_size = position_size_usd
                position_size_usd = position_size_usd * Decimal(str(session_scale))
                logger.info(
                    f"{Colors.WARNING}[Risk]{Colors.RESET} "
                    f"Session adjustment ({session.primary_session}, "
                    f"vol_bias={session.volatility_bias}): "
                    f"size scaled {session_scale:.0%} "
                    f"${float(original_size):,.2f} -> ${float(position_size_usd):,.2f}"
                )
                # Recalculate risk/reward after session adjustment
                risk_usd = position_size_usd * Decimal(str(stop_loss_pct))
                reward_usd = position_size_usd * Decimal(str(take_profit_pct))

        # Post-gate floor: reject if final size is below minimum after scaling
        min_size = Decimal(str(self.MIN_TRADE_SIZE_USD))
        if decision.action == 'BUY' and position_size_usd < min_size:
            return self._reject(
                f"Position size below minimum after gates: "
                f"${float(position_size_usd):,.2f} < ${self.MIN_TRADE_SIZE_USD:,.2f}",
                pair=pair,
            )

        position_size_qty = (position_size_usd / price) if price > 0 else Decimal('0')

        logger.info(
            f"{Colors.SUCCESS}[Risk]{Colors.RESET} "
            f"APPROVED: ${float(position_size_usd):,.2f} ({float(position_size_qty):.6f} units) "
            f"| SL: {stop_loss_pct:.1%} | TP: {take_profit_pct:.1%} | R:R={float(rr_ratio):.1f}"
        )

        return RiskAssessment(
            approved=True,
            position_size_usd=position_size_usd if isinstance(position_size_usd, Decimal) else Decimal(str(position_size_usd)),
            position_size_qty=position_size_qty if isinstance(position_size_qty, Decimal) else Decimal(str(position_size_qty)),
            stop_loss_price=stop_loss_price if isinstance(stop_loss_price, Decimal) else Decimal(str(stop_loss_price)),
            take_profit_price=take_profit_price if isinstance(take_profit_price, Decimal) else Decimal(str(take_profit_price)),
            risk_usd=risk_usd if isinstance(risk_usd, Decimal) else Decimal(str(risk_usd)),
            reward_usd=reward_usd if isinstance(reward_usd, Decimal) else Decimal(str(reward_usd)),
            reward_risk_ratio=rr_ratio if isinstance(rr_ratio, Decimal) else Decimal(str(rr_ratio)),
        )

    def _calculate_position_size(
        self,
        decision: AIDecision,
        current_price: float,
        atr: Optional[float],
        portfolio_value_usd: float,
        investable_cash: float,
        previous_peak: float = 0.0,
    ) -> Decimal:
        """Calculate position size using ATR-based volatility normalization.

        Core formula: position_size = (risk_budget) / (atr * multiplier)
        Capped by max position size and available cash.
        Adaptive: risk per trade scales with win rate and portfolio growth
        (compounding position sizer).
        """
        # Normalize to Decimal for exact money math (ledger-audit)
        pv = Decimal(str(portfolio_value_usd))
        cash = Decimal(str(investable_cash))
        cp = Decimal(str(current_price))

        # Compounding-aware adaptive risk per trade
        risk_pct = Decimal(str(self._adaptive_risk_pct(float(pv), float(previous_peak))))

        risk_budget = pv * risk_pct

        # ATR-based sizing (if ATR available)
        if atr and atr > 0 and cp > 0:
            stop_distance = Decimal(str(atr)) * Decimal(str(self._config.stop_loss_atr_multiplier))
            qty = risk_budget / stop_distance
            size_usd = qty * cp
        else:
            # Fallback: use AI's suggested size scaled by confidence
            suggested = decision.suggested_size_pct if decision.suggested_size_pct is not None else 0.1
            size_usd = cash * Decimal(str(suggested)) * Decimal(str(decision.confidence))

        # Cap by max position size
        max_size = pv * Decimal(str(self._config.max_position_pct))
        size_usd = min(size_usd, max_size)

        # Cap by available cash
        size_usd = min(size_usd, cash)

        # Profit lock-in: reduce size if approaching the floor
        floor_low = (
            self._param_store.get_float('risk.profit_lock_floor_low')
            if self._param_store else 1.05
        )
        if self._portfolio_floor > 0 and pv < self._portfolio_floor * Decimal(str(floor_low)):
            original_size = size_usd
            size_usd = size_usd * Decimal('0.5')  # halve size near floor
            logger.info(
                f"{Colors.WARNING}[Risk]{Colors.RESET} "
                f"Near profit floor (${self._portfolio_floor:,.2f}): "
                f"size reduced ${original_size:,.2f} -> ${size_usd:,.2f}"
            )

        # Floor by minimum trade size
        if size_usd < Decimal(str(self.MIN_TRADE_SIZE_USD)):
            size_usd = Decimal('0')

        # Return with 2dp money precision
        return size_usd.quantize(Decimal('0.01')) if size_usd > 0 else Decimal('0')

    def _adaptive_risk_pct(self, portfolio_value_usd: float, previous_peak: float = 0.0) -> float:
        """Scale risk per trade based on portfolio growth and win rate.

        Implements geometric compounding: always risk a % of CURRENT
        portfolio value (not initial capital). Combined with win-rate
        scaling and profit lock-in for capital preservation.

        Args:
            portfolio_value_usd: Current total portfolio value.
            previous_peak: Portfolio peak BEFORE this cycle's update,
                used for profit lock-in detection.

        Returns:
            Risk percentage as a decimal (e.g., 0.02 = 2%).
        """
        pv = float(portfolio_value_usd)
        pp = float(previous_peak) if previous_peak else 0.0
        base_risk = self._config.risk_per_trade_pct  # 0.02 (2%)

        # Track initial capital for growth calculation
        if self._initial_capital <= 0:
            self._initial_capital = Decimal(str(pv))

        # Win-rate boost/reduction
        boost_thresholds = (
            self._param_store.get_list('risk.boost_thresholds')
            if self._param_store else [0.60, 0.55, 0.45]
        )
        strong_t, good_t, marginal_t = (
            float(boost_thresholds[0]),
            float(boost_thresholds[1]),
            float(boost_thresholds[2]),
        )
        if (self._recent_win_rate is not None
                and self._total_trades_tracked >= 10):
            if self._recent_win_rate >= strong_t:
                # Strong performance -- boost to 3% max
                base_risk = min(0.03, base_risk * 1.25)
            elif self._recent_win_rate >= good_t:
                pass  # Good performance -- use full risk budget (no adjustment)
            elif self._recent_win_rate >= marginal_t:
                # Marginal -- use 75% risk budget
                base_risk = base_risk * 0.75
            else:
                # Underperforming -- halve risk
                base_risk = base_risk * 0.50
        else:
            # Not enough history -- start conservative at 1%
            base_risk = min(base_risk, 0.01)

        # Profit lock-in: tighten drawdown limit after meaningful growth
        # Use previous_peak (before this cycle's update) so detection works correctly
        floor_high = (
            self._param_store.get_float('risk.profit_lock_floor_high')
            if self._param_store else 1.10
        )
        floor_low = (
            self._param_store.get_float('risk.profit_lock_floor_low')
            if self._param_store else 1.05
        )
        check_peak = pp if pp > 0 else float(self._portfolio_peak)
        if (check_peak > 0
                and pv > check_peak * floor_high):
            # Portfolio grew past floor_high from peak -- raise floor by floor_low
            new_floor = Decimal(str(check_peak * floor_low))
            if new_floor > self._portfolio_floor:
                self._portfolio_floor = new_floor
                logger.info(
                    f"{Colors.SUCCESS}[Risk]{Colors.RESET} "
                    f"Profit lock-in: floor raised to "
                    f"${float(self._portfolio_floor):,.2f} "
                    f"(peak: ${check_peak:,.2f})"
                )

        return base_risk

    def _session_size_multiplier(self, session: SessionContext) -> float:
        """Compute position size multiplier based on FOREX session.

        Scales position sizes down during low-liquidity periods to account
        for wider spreads, thinner order books, and higher false signal rates.

        Returns:
            Multiplier between 0.0 and 1.0 (1.0 = full size, 0.5 = half size).
        """
        defaults = {
            'weekend': 0.50, 'off_hours': 0.60,
            'asian_close': 0.75, 'asian': 0.80,
            'london_open': 0.90, 'default': 1.0,
        }
        mults = (
            self._param_store.get_dict('risk.session_multipliers')
            if self._param_store else defaults
        )

        def _m(name: str) -> float:
            return float(mults.get(name, defaults.get(name, 1.0)))

        if session.is_weekend:
            return _m('weekend')

        if session.primary_session == 'off_hours':
            return _m('off_hours')

        if session.primary_session == 'asian':
            if session.session_phase == 'close':
                return _m('asian_close')  # Tapering into London transition
            return _m('asian')  # Asian session: lower volume/conviction

        if session.primary_session == 'london_new_york_overlap':
            return _m('default')  # Peak session: full size

        if session.primary_session == 'london':
            if session.session_phase == 'open':
                return _m('london_open')  # Slightly cautious at open (transition noise)
            return _m('default')  # London mid/close: full size

        if session.primary_session == 'new_york':
            if session.session_phase == 'close':
                return _m('asian_close')  # Tapering volume in late NY (reuse 0.75 slot)
            return _m('default')  # NY open/mid: full size

        return _m('default')  # Default: no adjustment

    def _default_stop_loss_pct(self, atr: Optional[float], current_price: float) -> float:
        """Calculate default stop loss percentage from ATR."""
        if atr and current_price > 0:
            return min(0.15, (atr * self._config.stop_loss_atr_multiplier) / current_price)
        return 0.05  # 5% default fallback

    def record_pnl(self, pnl_usd: Decimal) -> None:
        """Record realized P&L for daily tracking."""
        self._daily_pnl += pnl_usd

    def set_daily_pnl(self, pnl_usd: Decimal) -> None:
        """Set daily P&L to a specific value (e.g., loaded from DB on restart)."""
        self._daily_pnl = pnl_usd

    def reset_daily(self) -> None:
        """Reset daily P&L counter (call at start of each trading day)."""
        self._daily_pnl = Decimal('0')

    def _reject(self, reason: str, pair: str = '?') -> RiskAssessment:
        logger.info(f"{Colors.WARNING}[Risk]{Colors.RESET} REJECTED [{pair}]: {reason}")
        z = Decimal('0')
        return RiskAssessment(
            approved=False, position_size_usd=z, position_size_qty=z,
            stop_loss_price=z, take_profit_price=z,
            risk_usd=z, reward_usd=z, reward_risk_ratio=z,
            rejection_reason=reason,
        )
