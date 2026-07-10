"""Trading cycle orchestrator - the main trading loop.

Dual-speed architecture:
  - Trading loop (slow, default 15min): scan -> analyze -> decide -> risk-check -> execute
  - Monitoring loop (fast, default 60s): SL/TP checks, trailing stops, circuit breaker
  - Daily reset loop (midnight UTC): compute metrics, reset counters, log summary
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional
from decimal import Decimal

from config import Settings
from core.value_objects import TradingPair, Price, Quantity, TradeId
from core.entities import Trade, Position
from core.enums import OrderType, TradeSide, TradeStatus
from exchange.kraken_adapter import KrakenExchangeAdapter
from services.parameter_store import ParameterStore
from persistence.repositories import (
    TradeRepository, PositionRepository, MarketDataRepository,
)
from persistence.database import Database
from services.market_data_service import MarketDataService
from services.websocket_feed import KrakenWebSocketFeed
from services.technical_analysis import (
    analyze_pair, multi_timeframe_analysis, compute_session_context,
)
from services.ai_decision_engine import AIDecisionEngine, AIDecision, MarketContext
from services.risk_manager import RiskManager
from services.portfolio_tracker import PortfolioTracker
from services.fee_calculator import calculate_fees, parse_trade_volume_payload, STARTER_ROUND_TRIP_FEE_PCT
from services.trade_journal import TradeJournal
from services.position_monitor import PositionMonitor
from services.pair_scanner import PairScanner
from services.strategy_engine import StrategyEngine
from services.grid_strategy import GridStrategy
from services.mean_reversion_strategy import MeanReversionStrategy
from services.sentiment_service import SentimentService
from services.learning_agents import LearningAgentOrchestrator
from services.accounting.events import FillEvent
from services.accounting.ledger_bridge import ShadowLedger
from services.accounting.lifecycle import OrderLifecycleStore
from constants import Colors, get_cash_balance, is_cash_asset, USD_QUOTE_SUFFIXES

logger = logging.getLogger(__name__)


class TradingOrchestrator:
    """Main trading loop orchestrator with dual-speed architecture."""

    # Fallback RT fee % if fee calculator raises (Tier 1 table default).
    TIER0_ROUND_TRIP_FEE_PCT = STARTER_ROUND_TRIP_FEE_PCT

    def __init__(
        self,
        settings: Settings,
        exchange: KrakenExchangeAdapter,
        db: Database,
        ai_engine: AIDecisionEngine,
        risk_manager: RiskManager,
        event_callback: Optional[Callable] = None,
    ):
        self._settings = settings
        self._exchange = exchange
        self._db = db
        self._ai = ai_engine
        self._risk = risk_manager
        self._event_callback = event_callback

        # Parameter store (centralized learnable parameters)
        self._param_store = ParameterStore(db)

        # Repositories
        self._trade_repo = TradeRepository(db)
        self._position_repo = PositionRepository(db)
        self._market_repo = MarketDataRepository(db)

        # Live fee tier cache (TradeVolume); refreshed on startup
        self._volume_30d = Decimal('0')
        self._live_maker: Optional[Decimal] = None
        self._live_taker: Optional[Decimal] = None

        # Shadow double-entry books (Phase 2) + order lifecycle (Phase 6)
        self._shadow = ShadowLedger(venue='KRAKEN')
        self._lifecycle = OrderLifecycleStore(db)

        # WebSocket feed for real-time market data
        self._ws_feed = KrakenWebSocketFeed()

        # Services
        self._market_data = MarketDataService(
            exchange, self._market_repo, ws_feed=self._ws_feed,
        )
        self._portfolio = PortfolioTracker(self._trade_repo, self._position_repo)
        self._portfolio.set_shadow_ledger(self._shadow)
        self._journal = TradeJournal(db)
        self._monitor = PositionMonitor(
            exchange=exchange,
            position_repo=self._position_repo,
            trade_repo=self._trade_repo,
            db=db,
            risk_config=settings.risk,
            trading_config=settings.trading,
            ws_feed=self._ws_feed,
        )
        # Allow monitor exits to post to the same shadow ledger
        self._monitor.set_shadow_ledger(self._shadow)

        # Sentiment service for Fear & Greed Index data
        self._sentiment = SentimentService()

        # Strategy engine -- routes to the right strategy per regime
        self._strategy_engine = StrategyEngine(
            regime_stability_required=settings.trading.regime_stability_required,
            param_store=self._param_store,
        )
        self._grid_strategy = GridStrategy(
            exchange=exchange,
            db=db,
            cash_reserve_pct=settings.risk.min_cash_reserve_pct,
            param_store=self._param_store,
        )
        self._mean_reversion = MeanReversionStrategy(
            param_store=self._param_store,
        )

        # Learning agents (propose parameter updates from outcome analysis)
        self._learning = LearningAgentOrchestrator(self._param_store, db)

        # Pair scanner -- dynamically discovers pairs from exchange
        scanner_enabled = getattr(settings.trading, 'scanner_enabled', False)
        scanner_top_n = getattr(settings.trading, 'scanner_top_n', 5)
        self._scanner = PairScanner(
            exchange=exchange,
            top_n=scanner_top_n,
            param_store=self._param_store,
        ) if scanner_enabled else None

        self._running = False
        self._cycle_count = 0
        self._last_daily_reset: Optional[datetime] = None
        self._last_portfolio_value: float = 0.0

        # -- Adaptive cycle state --
        self._last_volatility_pct: float = 0.0  # most recent avg ATR% across pairs

        # -- Scanner caching --
        self._cached_scanner_pairs: List[str] = []
        self._last_scanner_cycle: int = 0  # cycle count when scanner last ran

        # -- Per-pair cooldown tracking --
        # Maps pair_symbol -> cycle number when cooldown expires
        self._pair_cooldowns: Dict[str, int] = {}

        # -- Rolling win-rate tracking --
        self._trades_since_last_wr_update: int = 0
        self._last_pair_volatility: float = 0.0

        self._admin_runner = None  # optional aiohttp AppRunner

    async def _emit(self, event_type: str, data: dict) -> None:
        """Publish an event to the dashboard if a callback is configured."""
        if self._event_callback:
            try:
                await self._event_callback(event_type, data)
            except Exception:
                pass  # never let dashboard errors break trading

    async def start(self) -> None:
        """Start the trading loop with concurrent monitoring."""
        self._running = True

        admin_bind = getattr(self._settings.trading, 'admin_bind', '') or ''
        if admin_bind.strip():
            from bot.admin_server import start_admin_server
            try:
                self._admin_runner = await start_admin_server(
                    admin_bind, self,
                )
            except Exception as e:
                logger.warning(
                    f"{Colors.WARNING}[Admin]{Colors.RESET} "
                    f"Could not start admin server: {e}"
                )

        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Trading orchestrator started | Mode: {self._settings.trading.mode} | "
            f"Pairs: {', '.join(self._settings.trading.pairs)} | "
            f"Scanner: {'ON' if self._scanner else 'OFF'}"
        )

        # Initialize parameter store (must come before any service reads)
        await self._param_store.initialize()
        # Inject into risk manager (created externally, so use setter)
        self._risk.set_param_store(self._param_store)

        try:
            await self._lifecycle.ensure_schema()
        except Exception as e:
            logger.warning(f"[System] order lifecycle schema: {e}")

        # Live fee tier from TradeVolume
        await self._refresh_fee_volume()

        # (Portfolio peak is seeded AFTER trade-history sync so that FIFO
        # cost basis is populated first -- otherwise we under-seed the peak
        # when current balance value < historical invested value.)

        # Restore daily P&L from journal (survives restarts)
        try:
            today_pnl = await self._journal.get_today_realized_pnl()
            if today_pnl != 0:
                self._risk.set_daily_pnl(today_pnl)
                logger.info(
                    f"{Colors.INFO}[System]{Colors.RESET} "
                    f"Daily PnL restored from journal: ${today_pnl:+,.2f}"
                )
        except Exception:
            pass

        # Initialize grid strategy DB table
        try:
            await self._grid_strategy.initialize_db()
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"Grid DB init failed: {e}"
            )

        # Sync trade history from Kraken (populates cost basis for all positions)
        if getattr(self._settings.trading, 'sync_trade_history', True):
            try:
                await self._sync_exchange_trade_history()
            except Exception as e:
                logger.warning(
                    f"{Colors.WARNING}[System]{Colors.RESET} "
                    f"Trade history sync failed: {e}. Cost basis may be incomplete."
                )
        # Phase 4: deposit/withdrawal ledgers into shadow funding
        try:
            await self._sync_funding_ledgers()
        except Exception as e:
            logger.warning(f"[System] Funding ledger sync skipped: {e}")

        try:
            n = await self._position_repo.infer_open_position_quotes_from_trades()
            if n:
                logger.info(
                    f"{Colors.INFO}[System]{Colors.RESET} "
                    f"Inferred quote_currency for {n} open position(s) from trade history"
                )
        except Exception as e:
            logger.debug(f"Quote currency inference skipped: {e}")

        await self._reconcile_positions_with_exchange()

        # Seed portfolio peak AFTER trade history sync + reconciliation so
        # FIFO cost basis is populated and positions match the exchange.
        try:
            balances = await self._market_data.get_balances()
            cash = get_cash_balance(balances)
            total_value = cash
            for asset, qty in balances.items():
                # Kraken suffixes non-spot balances lowercase: ``.staked``,
                # ``.margin``, ``.funding``, ``.bonus``. Exclude all of them.
                if is_cash_asset(asset) or qty <= 0 or '.' in asset:
                    continue
                symbol = f"{asset}/USD"
                try:
                    md = await self._market_data.get_realtime_price(symbol)
                    if md:
                        total_value += qty * float(md.last.value)
                except Exception:
                    pass
            self._monitor.set_portfolio_peak(total_value)
            self._risk.update_portfolio_peak(total_value)
            logger.info(
                f"{Colors.INFO}[System]{Colors.RESET} "
                f"Portfolio peak initialized: ${total_value:,.2f}"
            )
        except Exception as e:
            # Public/no-key dry-run has no balances — seed a zero peak and continue.
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"Could not initialize portfolio peak from balances: {e}. "
                f"Seeding peak=0 until the first successful portfolio update."
            )
            try:
                self._monitor.set_portfolio_peak(0.0)
                self._risk.update_portfolio_peak(0.0)
            except Exception:
                pass

        # Start WebSocket feed for real-time data
        try:
            await self._ws_feed.start(
                symbols=self._settings.trading.pairs,
                book_depth=self._settings.trading.ws_book_depth,
            )
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"WebSocket feed failed to start: {e}. Continuing with REST only."
            )

        # Immediate price snapshot so the dashboard ticker is not empty for a full cycle
        try:
            await self._publish_dashboard_prices(self._settings.trading.pairs)
        except Exception as e:
            logger.debug(f"Initial price publish skipped: {e}")

        # Run all loops concurrently
        try:
            await asyncio.gather(
                self._trading_loop(),
                self._monitoring_loop(),
                self._daily_reset_loop(),
            )
        except asyncio.CancelledError:
            logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Orchestrator cancelled")
        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[FATAL]{Colors.RESET} "
                f"Orchestrator crashed: {type(e).__name__}: {e}",
                exc_info=True,
            )

    async def stop(self) -> None:
        """Stop the trading loop, cancel grid orders, and close WebSocket feed."""
        self._running = False
        if self._admin_runner:
            from bot.admin_server import stop_admin_server
            try:
                await stop_admin_server(self._admin_runner)
            except Exception:
                pass
            self._admin_runner = None
        # Cancel all active grid orders on the exchange before shutting down
        try:
            dry_run = self._settings.trading.mode == 'dry_run'
            if not dry_run:
                await self._grid_strategy.cancel_all_grids()
                logger.info(
                    f"{Colors.SYSTEM}[System]{Colors.RESET} "
                    f"All grid orders cancelled on exchange"
                )
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"Failed to cancel grid orders on shutdown: {e}"
            )
        try:
            await self._ws_feed.stop()
        except Exception:
            pass
        try:
            await self._sentiment.close()
        except Exception:
            pass
        logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Orchestrator stopping...")

    # ------------------------------------------------------------------
    # Trading loop (slow cycle)
    # ------------------------------------------------------------------

    def _compute_adaptive_interval(self) -> int:
        """Compute the next cycle interval based on market volatility.

        Returns the base interval when adaptive mode is disabled.
        When enabled, scales between fast (5min) and slow (30min) based
        on the average ATR% observed across pairs in the last cycle.
        """
        cfg = self._settings.trading
        if not cfg.adaptive_cycle_enabled:
            return cfg.cycle_interval

        vol = self._last_volatility_pct
        if vol >= cfg.volatility_fast_threshold:
            return cfg.cycle_interval_fast
        elif vol <= cfg.volatility_slow_threshold:
            return cfg.cycle_interval_slow
        else:
            return cfg.cycle_interval  # normal interval

    async def _trading_loop(self) -> None:
        """Main trading analysis loop."""
        while self._running:
            try:
                self._cycle_count += 1
                await self._run_cycle()

                interval = self._compute_adaptive_interval()
                interval_label = f"{interval}s"
                if self._settings.trading.adaptive_cycle_enabled:
                    vol_label = f"vol={self._last_volatility_pct:.1f}%"
                    interval_label = f"{interval}s ({vol_label})"
                logger.info(
                    f"{Colors.SYSTEM}[System]{Colors.RESET} "
                    f"Cycle {self._cycle_count} complete. Next in {interval_label}..."
                )
                await asyncio.sleep(interval)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"{Colors.ERROR}[System]{Colors.RESET} Cycle error: {e}")
                await asyncio.sleep(60)

    # ------------------------------------------------------------------
    # Monitoring loop (fast cycle)
    # ------------------------------------------------------------------

    async def _monitoring_loop(self) -> None:
        """Fast position monitoring loop.

        Uses a shorter interval (default 10s) when WebSocket is connected
        for near-real-time position protection. Falls back to the slower
        REST interval (default 60s) when WebSocket is unavailable.
        """
        ws_interval = getattr(self._settings.trading, 'position_check_interval', 10)
        rest_interval = getattr(self._settings.trading, 'position_check_interval_rest', 60)
        dry_run = self._settings.trading.mode == 'dry_run'

        # Wait for first trading cycle to complete before monitoring
        await asyncio.sleep(10)

        while self._running:
            try:
                # Use faster interval when WebSocket is connected
                interval = ws_interval if self._ws_feed.connected else rest_interval

                if self._monitor.is_halted:
                    logger.warning(
                        f"{Colors.WARNING}[Monitor]{Colors.RESET} "
                        f"Trading halted. Waiting for restart..."
                    )
                    # Keep dashboard market ticker alive while halted
                    await self._publish_dashboard_prices(self._settings.trading.pairs)
                    await asyncio.sleep(interval * 5)
                    continue

                actions = await self._monitor.check_positions(dry_run=dry_run)

                # Record any triggered exits in the journal
                for action in actions:
                    if action.get('reason') in ('STOP_LOSS', 'TAKE_PROFIT',
                                                 'TRAILING_STOP', 'CIRCUIT_BREAKER'):
                        pair = action.get('pair_symbol')
                        if not pair:
                            # Fall back to the position's quote currency if
                            # pair_symbol wasn't emitted -- USD is only a
                            # last-resort default (USDC/USDT assets exist).
                            asset = action.get('asset', '')
                            try:
                                pos = await self._position_repo.find_by_asset(asset)
                                quote = (pos.quote_currency if pos else 'USD') or 'USD'
                            except Exception:
                                quote = 'USD'
                            pair = f"{asset}/{quote}"
                        journal_id = await self._journal.link_open_buy_to_journal(pair)
                        if journal_id:
                            # Only record outcome if pnl_usd is concretely
                            # known; a missing value would otherwise be
                            # recorded as a $0 WIN, inflating win rate.
                            if 'pnl_usd' in action and action['pnl_usd'] is not None:
                                await self._journal.record_outcome(
                                    journal_id=journal_id,
                                    pnl_usd=float(action['pnl_usd']),
                                    pnl_pct=float(action.get('pnl_pct', 0) or 0),
                                    hold_duration_hours=float(
                                        action.get('hold_duration_hours', 0) or 0
                                    ),
                                )
                            else:
                                logger.debug(
                                    f"Skip outcome record for {pair}: "
                                    f"pnl_usd missing from action"
                                )

                        # Set cooldown after stop-loss to prevent whipsaw re-entry
                        if action.get('reason') == 'STOP_LOSS':
                            self._pair_cooldowns[pair] = (
                                self._cycle_count
                                + self._settings.trading.cooldown_stop_loss
                            )

                        # Rolling win-rate update (every 3 completed trades).
                        # ``_compute_snapshot`` returns a ``PerformanceSnapshot``
                        # dataclass with typed fields -- ``get_performance_summary``
                        # returns a string and is for the AI prompt, not here.
                        self._trades_since_last_wr_update += 1
                        if self._trades_since_last_wr_update >= 3:
                            try:
                                snap = await self._journal._compute_snapshot(lookback=50)
                                if snap.total_trades >= 10:
                                    self._risk.update_win_rate(
                                        snap.win_rate, snap.total_trades
                                    )
                                    logger.info(
                                        f"{Colors.INFO}[Risk]{Colors.RESET} "
                                        f"Rolling win rate updated: {snap.win_rate:.1%} "
                                        f"({snap.total_trades} trades)"
                                    )
                                self._trades_since_last_wr_update = 0
                            except Exception as exc:
                                logger.debug(
                                    f"Rolling win-rate update skipped: {exc}"
                                )

                await asyncio.sleep(interval)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(
                    f"{Colors.ERROR}[Monitor]{Colors.RESET} Monitor loop error: {e}"
                )
                await asyncio.sleep(rest_interval)

    # ------------------------------------------------------------------
    # Daily reset loop
    # ------------------------------------------------------------------

    async def _daily_reset_loop(self) -> None:
        """Runs at midnight UTC to compute metrics and reset counters."""
        while self._running:
            try:
                now = datetime.now(timezone.utc)

                # Run once per day when the UTC date rolls over
                if self._last_daily_reset is None or now.date() > self._last_daily_reset.date():
                    logger.info(
                        f"\n{Colors.HEADER}"
                        f"{'=' * 70}\n"
                        f"  DAILY RESET | {now.strftime('%Y-%m-%d')}\n"
                        f"{'=' * 70}"
                        f"{Colors.RESET}"
                    )

                    # Compute and store performance metrics
                    snap = await self._journal.compute_and_store_metrics()
                    if snap.total_trades > 0:
                        logger.info(
                            f"{Colors.INFO}[Daily]{Colors.RESET} "
                            f"Performance: {snap.total_trades} trades | "
                            f"Win rate: {snap.win_rate:.0%} | "
                            f"Expectancy: ${snap.expectancy:+,.2f} | "
                            f"Profit Factor: {snap.profit_factor:.2f}"
                        )

                    # Feed win rate into risk manager for adaptive sizing
                    if snap.total_trades >= 5:
                        self._risk.update_win_rate(
                            snap.win_rate, snap.total_trades,
                        )

                    # Reset daily P&L
                    self._risk.reset_daily()
                    self._last_daily_reset = now

                    # Run learning agents (propose parameter updates)
                    try:
                        proposals = await self._learning.run_all_agents()
                        applied = [p for p in proposals if p.status == 'applied']
                        pending = [p for p in proposals if p.status == 'pending']
                        if applied:
                            logger.info(
                                f"{Colors.SUCCESS}[Learning]{Colors.RESET} "
                                f"Auto-applied {len(applied)} parameter changes"
                            )
                        if pending:
                            logger.info(
                                f"{Colors.INFO}[Learning]{Colors.RESET} "
                                f"{len(pending)} proposals pending review"
                            )
                    except Exception as e:
                        logger.error(
                            f"{Colors.ERROR}[Learning]{Colors.RESET} "
                            f"Agent run failed: {e}"
                        )

                    logger.info(
                        f"{Colors.SUCCESS}[Daily]{Colors.RESET} "
                        f"Daily counters reset. New trading day started."
                    )

                # Sleep until next check (check every 30 minutes)
                await asyncio.sleep(1800)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"{Colors.ERROR}[Daily]{Colors.RESET} Reset error: {e}")
                await asyncio.sleep(1800)

    # ------------------------------------------------------------------
    # Main trading cycle
    # ------------------------------------------------------------------

    async def _run_cycle(self) -> None:
        """Execute one complete trading cycle."""
        cycle_start = datetime.now(timezone.utc)
        logger.info(
            f"\n{Colors.HEADER}"
            f"{'=' * 70}\n"
            f"  TRADING CYCLE #{self._cycle_count} | "
            f"{cycle_start.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"{'=' * 70}"
            f"{Colors.RESET}"
        )

        await self._emit("cycle_start", {
            "cycle": self._cycle_count,
            "timestamp": cycle_start.isoformat(),
        })

        # Check circuit breaker — still refresh market prices for the dashboard
        if self._monitor.is_halted:
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"Trading halted. Skipping entries/exits (prices still updated)."
            )
            await self._publish_dashboard_prices(self._settings.trading.pairs)
            return

        # Step 1: Determine which pairs to analyze
        tradeable_pairs = await self._get_tradeable_pairs()
        if not tradeable_pairs:
            logger.info(
                f"{Colors.WARNING}[System]{Colors.RESET} No tradeable pairs this cycle"
            )
            return

        # Log current FOREX session
        session = compute_session_context()
        session_label = session.primary_session.upper().replace('_', ' ')
        overlap_label = f" | Overlap: {session.overlap.upper().replace('_', '-')}" if session.overlap else ""
        weekend_label = " | WEEKEND" if session.is_weekend else ""
        logger.info(
            f"{Colors.INFO}[Session]{Colors.RESET} "
            f"{session_label} ({session.session_phase.capitalize()}) "
            f"| Volatility Bias: {session.volatility_bias.upper()}"
            f"{overlap_label}{weekend_label}"
        )
        await self._emit("session_updated", {
            "primary_session": session.primary_session,
            "session_phase": session.session_phase,
            "volatility_bias": session.volatility_bias,
            "overlap": session.overlap,
            "is_weekend": session.is_weekend,
        })

        # Step 2: Fetch market data for all relevant pairs
        all_pairs = list(set(
            tradeable_pairs +
            self._settings.trading.pairs +
            getattr(self._settings.trading, 'excluded_pairs', [])
        ))
        prices = await self._market_data.fetch_prices(all_pairs)

        if not prices:
            logger.warning(f"{Colors.WARNING}[Market]{Colors.RESET} No price data fetched")
            return

        self._log_prices(prices)

        await self._emit_price_map(prices)

        # Step 3: Get balances and portfolio
        balances = await self._market_data.get_balances()
        price_map = {sym: float(data.last.value) for sym, data in prices.items()}

        # Ensure we have prices for ALL held assets, not just tradeable pairs.
        # Without this, assets held on the exchange but outside the scanner's
        # top-N or configured pairs would be invisible on the dashboard.
        priced_assets = {sym.split('/')[0] for sym in price_map if '/' in sym}
        missing_pairs = []
        for asset in balances:
            if is_cash_asset(asset) or '.staked' in asset.lower() or asset in priced_assets:
                continue
            # Strip suffix labels (.margin, .funding, .bonus) for price lookup
            base = asset.split('.')[0] if '.' in asset else asset
            if base not in priced_assets and balances[asset] > 0:
                missing_pairs.append(f"{base}/USD")
        if missing_pairs:
            extra_prices = await self._market_data.fetch_prices(list(set(missing_pairs)))
            for sym, data in extra_prices.items():
                price_map[sym] = float(data.last.value)

        portfolio = await self._portfolio.get_portfolio_summary(price_map, balances)

        self._log_portfolio(portfolio)

        # Emit portfolio to dashboard
        await self._emit("portfolio_updated", {
            "summary": {
                "total_value_usd": float(portfolio.total_value_usd),
                "cash_usd": portfolio.cash_usd,
                "invested_usd": portfolio.invested_usd,
                "unrealized_pnl_usd": portfolio.unrealized_pnl_usd,
                "unrealized_pnl_pct": portfolio.unrealized_pnl_pct,
                "is_profitable": portfolio.is_profitable,
            },
            "positions": [
                {
                    "asset": p.asset,
                    "quantity": float(p.quantity),
                    "current_price": p.current_price,
                    "current_value_usd": p.current_value_usd,
                    "cost_basis_per_unit": p.cost_basis_per_unit,
                    "total_invested_usd": p.total_invested_usd,
                    "pnl_usd": p.pnl_usd,
                    "pnl_pct": p.pnl_pct,
                    "is_profitable": p.is_profitable,
                }
                for p in portfolio.positions
            ],
        })

        # Cache latest portfolio value for admin halt endpoint and diagnostics
        self._last_portfolio_value = float(portfolio.total_value_usd)

        # Update circuit breaker and risk manager with current portfolio value.
        # Both set_portfolio_peak and update_portfolio_peak are raise-only
        # (ratchet) — passing the current value never lowers the stored peak.
        self._monitor.set_portfolio_peak(float(portfolio.total_value_usd))
        self._risk.update_portfolio_peak(Decimal(str(portfolio.total_value_usd)))  # Decimal to risk

        # Step 4: Analyze each tradeable pair
        # Prioritize pairs with existing positions (exit decisions are urgent)
        excluded = set(getattr(self._settings.trading, 'excluded_pairs', []))
        held_assets = {p.asset for p in portfolio.positions}
        held_first = sorted(
            [p for p in tradeable_pairs if p not in excluded and p in prices],
            key=lambda s: (s.split('/')[0] not in held_assets, s),
        )

        volatilities = []
        for pair_symbol in held_first:
            # Check per-pair cooldown
            cooldown_expiry = self._pair_cooldowns.get(pair_symbol, 0)
            if self._cycle_count < cooldown_expiry:
                remaining = cooldown_expiry - self._cycle_count
                logger.debug(
                    f"[Cooldown] {pair_symbol}: skipping ({remaining} cycles left)"
                )
                continue

            try:
                self._last_pair_volatility = 0.0
                await self._analyze_and_trade(
                    pair_symbol, prices[pair_symbol], portfolio, balances, price_map,
                )
                if self._last_pair_volatility > 0:
                    volatilities.append(self._last_pair_volatility)
            except Exception as e:
                logger.error(
                    f"{Colors.ERROR}[Trade]{Colors.RESET} Error on {pair_symbol}: {e}"
                )
                self._pair_cooldowns[pair_symbol] = (
                    self._cycle_count + self._settings.trading.cooldown_rejected
                )

        # Update average volatility for adaptive cycle interval
        if volatilities:
            self._last_volatility_pct = sum(volatilities) / len(volatilities)

        elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Cycle #{self._cycle_count} completed in {elapsed:.1f}s"
        )
        await self._emit("cycle_end", {
            "cycle": self._cycle_count,
            "elapsed_seconds": elapsed,
        })

    async def _get_tradeable_pairs(self) -> List[str]:
        """Get pairs to analyze this cycle, optionally using scanner.

        The full scanner is expensive (fetches OHLCV for ~30 candidates).
        To reduce API load, it only runs every N cycles (scanner_cycle_frequency).
        Between full scans, the cached pair list is reused with held
        positions always included.
        """
        if self._scanner:
            try:
                # Get currently held assets to avoid excluding them
                positions = await self._position_repo.find_open_positions()
                held_pairs = {p.trading_pair_symbol for p in positions}

                freq = self._settings.trading.scanner_cycle_frequency
                cycles_since = self._cycle_count - self._last_scanner_cycle

                if not self._cached_scanner_pairs or cycles_since >= freq:
                    # Time for a full scanner run
                    excluded_pairs = getattr(
                        self._settings.trading, 'excluded_pairs', [],
                    )
                    opportunities = await self._scanner.scan(
                        excluded_pairs=excluded_pairs,
                    )
                    self._cached_scanner_pairs = [opp.pair for opp in opportunities]
                    self._last_scanner_cycle = self._cycle_count
                    logger.info(
                        f"{Colors.INFO}[Scanner]{Colors.RESET} "
                        f"Full scan: {len(self._cached_scanner_pairs)} pairs "
                        f"(next scan in {freq} cycles)"
                    )
                else:
                    logger.debug(
                        f"[Scanner] Using cached pairs ({cycles_since}/{freq} cycles)"
                    )

                # Always include pairs we currently hold positions in
                result = list(set(self._cached_scanner_pairs) | held_pairs)
                return result

            except Exception as e:
                logger.warning(
                    f"{Colors.WARNING}[Scanner]{Colors.RESET} "
                    f"Scanner failed, falling back to config pairs: {e}"
                )

        # Fallback: use configured pairs
        excluded = set(getattr(self._settings.trading, 'excluded_pairs', []))
        return [p for p in self._settings.trading.pairs if p not in excluded]

    async def _analyze_and_trade(
        self,
        pair_symbol: str,
        market_data,
        portfolio,
        balances: Dict[str, float],
        price_map: Dict[str, float],
    ) -> None:
        """Analyze a single pair and execute trade if warranted."""
        current_price = float(market_data.last.value)
        pair = TradingPair.from_symbol(pair_symbol)

        # Fetch OHLCV for technical analysis (multi-timeframe)
        # EMA(200) requires 210+ candles to stabilize; Kraken max per request is 720.
        ohlcv_4h = await self._market_data.fetch_ohlcv(pair_symbol, '4h', limit=250)
        ohlcv_1h = await self._market_data.fetch_ohlcv(pair_symbol, '1h', limit=250)

        # Run analysis (need sufficient candles for indicator accuracy)
        params = self._param_store.snapshot()
        if ohlcv_4h and ohlcv_1h and len(ohlcv_4h) >= 30 and len(ohlcv_1h) >= 30:
            analysis = multi_timeframe_analysis(ohlcv_4h, ohlcv_1h, params=params)
        elif ohlcv_4h and len(ohlcv_4h) >= 30:
            analysis = analyze_pair(ohlcv_4h, timeframe='4h', params=params)
        else:
            logger.warning(
                f"{Colors.WARNING}[Analysis]{Colors.RESET} "
                f"{pair_symbol}: Insufficient OHLCV data "
                f"(4h={len(ohlcv_4h) if ohlcv_4h else 0}, "
                f"1h={len(ohlcv_1h) if ohlcv_1h else 0})"
            )
            analysis = analyze_pair(ohlcv_4h or ohlcv_1h or [], timeframe='4h', params=params)

        # Get current position info
        position = await self._position_repo.find_by_asset(pair.base)
        pos_qty = float(position.quantity.value) if position and not position.is_closed else 0
        pos_entry = float(position.entry_price.value) if position and not position.is_closed else 0
        pos_pnl_pct = float(position.calculate_pnl_percentage(Price(current_price))) if pos_qty > 0 else 0

        # -- Strategy Selection with regime stability --
        raw_regime = analysis.get('regime', 'unknown')
        regime = self._strategy_engine.get_stable_regime(pair_symbol, raw_regime)
        has_grid = self._grid_strategy.has_active_grid(pair_symbol)
        strategy = self._strategy_engine.select_strategy(regime, analysis, has_grid)

        # Track volatility for adaptive cycle interval
        vol_pct = analysis.get('volatility_pct', 0.0)
        self._last_pair_volatility = vol_pct  # will be collected by _run_cycle

        logger.info(
            f"{Colors.INFO}[Strategy]{Colors.RESET} "
            f"{pair_symbol}: regime={regime} -> strategy={strategy}"
            f"{f' (raw={raw_regime}, stabilizing)' if raw_regime != regime else ''}"
        )

        # Route to grid strategy
        if strategy == 'grid_trading':
            await self._handle_grid_strategy(
                pair_symbol, pair, current_price, analysis, portfolio,
            )
            return

        # Route to cash preservation
        if strategy == 'cash_preservation':
            if has_grid:
                await self._grid_strategy.cancel_grid(pair_symbol)
            logger.info(
                f"{Colors.WARNING}[Strategy]{Colors.RESET} "
                f"{pair_symbol}: Cash preservation mode -- no trading"
            )
            return

        # Cancel stale grid when regime has shifted away from ranging.
        # strategy_engine returns 'trend_following' when has_open_grid and the
        # regime became 'strong_uptrend' or 'strong_downtrend'.  The grid orders
        # on the exchange must be cancelled before we proceed with trend-following
        # logic; otherwise they fill at stale levels while the bot trades the
        # opposite direction.
        if has_grid and strategy in ('trend_following', 'mean_reversion'):
            logger.info(
                f"{Colors.WARNING}[Strategy]{Colors.RESET} "
                f"{pair_symbol}: Cancelling stale grid (regime shifted to {regime})"
            )
            await self._grid_strategy.cancel_grid(pair_symbol)

        # Route to mean reversion strategy
        decision = None  # will be set by MR or AI below
        if strategy == 'mean_reversion':
            params = self._strategy_engine.get_strategy_params(strategy, analysis)
            has_mr_position = pos_qty > 0
            signal = self._mean_reversion.evaluate(
                current_price=current_price,
                rsi=params.get('rsi', 50),
                bb_pct_b=params.get('bb_pct_b', 0.5),
                bb_middle=params.get('bb_middle') or current_price,
                volume_ratio=params.get('volume_ratio', 1.0),
                has_position=has_mr_position,
                entry_price=pos_entry,
            )
            if signal.action != 'HOLD':
                logger.info(
                    f"{Colors.INFO}[MeanReversion]{Colors.RESET} "
                    f"{pair_symbol}: {signal.action} | {signal.reasoning}"
                )
                await self._journal.record_decision(
                    pair=pair_symbol,
                    action=signal.action,
                    confidence=signal.confidence,
                    reasoning=signal.reasoning,
                    indicators=analysis.get('indicators', {}),
                    price=current_price,
                    portfolio_value_usd=float(portfolio.total_value_usd),
                )
                if signal.action == 'BUY' and not has_mr_position:
                    # Base size comes from risk config (not a hardcoded 10%);
                    # the signal's position_size_multiplier is a relative
                    # scalar on top of the configured base.
                    base_size_pct = max(
                        0.0, min(1.0, self._settings.risk.max_position_pct),
                    )
                    sl_pct_raw = (
                        (current_price - signal.stop_loss_price) / current_price
                        if signal.stop_loss_price and signal.stop_loss_price > 0
                        else 0.02
                    )
                    tp_pct_raw = (
                        (signal.take_profit_price - current_price) / current_price
                        if signal.take_profit_price and signal.take_profit_price > 0
                        else 0.03
                    )
                    # Clamp to sane bounds (SL/TP must be positive distances).
                    sl_pct = max(0.001, min(0.5, sl_pct_raw))
                    tp_pct = max(0.001, min(1.0, tp_pct_raw))
                    decision = AIDecision(
                        action='BUY',
                        confidence=signal.confidence,
                        reasoning=signal.reasoning,
                        pair=pair_symbol,
                        stop_loss_pct=sl_pct,
                        take_profit_pct=tp_pct,
                        suggested_size_pct=max(
                            0.0, min(1.0, signal.position_size_multiplier * base_size_pct),
                        ),
                    )
                elif signal.action == 'SELL' and has_mr_position:
                    decision = AIDecision(
                        action='SELL',
                        confidence=signal.confidence,
                        reasoning=signal.reasoning,
                        pair=pair_symbol,
                        stop_loss_pct=0.0,
                        take_profit_pct=0.0,
                        suggested_size_pct=1.0,  # exit full position
                    )
                else:
                    # MR signalled BUY but a position already exists --
                    # skip both MR BUY and the downstream AI fallback to
                    # avoid pyramiding on a mean-reversion setup. An exit
                    # will be handled by the next cycle's MR SELL signal
                    # or by stop/take-profit in the position monitor.
                    return
            elif getattr(self._settings.trading, 'mean_reversion_exclusive', True):
                # MR HOLD in exclusive mode: skip AI only when MR conditions
                # are plausibly close (RSI < 35). If RSI is well above the
                # threshold, MR won't fire for a long time — let AI evaluate
                # the pair for potential SELL signals or informed HOLDs.
                params = self._strategy_engine.get_strategy_params(strategy, analysis)
                rsi_val = params.get('rsi', 50)
                if rsi_val < 35:
                    logger.info(
                        f"{Colors.INFO}[MeanReversion]{Colors.RESET} "
                        f"{pair_symbol}: HOLD (exclusive, RSI={rsi_val:.0f} -- "
                        f"near entry zone, skipping AI)"
                    )
                    await self._journal.record_decision(
                        pair=pair_symbol,
                        action='HOLD',
                        confidence=0.0,
                        reasoning=f'Mean reversion HOLD; RSI {rsi_val:.0f} near zone, skipping AI',
                        indicators=analysis.get('indicators', {}),
                        price=current_price,
                        portfolio_value_usd=float(portfolio.total_value_usd),
                    )
                    self._pair_cooldowns[pair_symbol] = (
                        self._cycle_count + self._settings.trading.cooldown_hold
                    )
                    return
                # RSI >= 35: MR conditions are far away, let AI evaluate
                logger.info(
                    f"{Colors.INFO}[MeanReversion]{Colors.RESET} "
                    f"{pair_symbol}: HOLD (RSI={rsi_val:.0f} far from MR zone, "
                    f"falling through to AI)"
                )

        # -- Trend Following / AI Decision --
        # Calculate fee break-even (maker entry, taker exit).
        # Use the configured per-trade risk as the notional trade-size estimate
        # so the fee break-even reflects realistic sizing rather than a
        # hardcoded 10% of cash.
        try:
            trade_size_pct = self._settings.risk.max_position_pct
            trade_size_est = (
                portfolio.cash_usd * trade_size_pct
                if portfolio.cash_usd > 0 else 1000
            )
            fees = calculate_fees(
                Decimal(str(max(1, trade_size_est))),
                entry_type='maker', exit_type='taker',
            )
        except Exception:
            from types import SimpleNamespace
            fees = SimpleNamespace(break_even_pct=self.TIER0_ROUND_TRIP_FEE_PCT)

        # Get learning context from journal
        perf_summary = await self._journal.get_performance_summary()
        recent_decisions = await self._journal.get_recent_decisions(pair_symbol, limit=5)
        lessons = await self._journal.get_lessons_learned(pair_symbol)

        # Compute FOREX session context for time-aware decisions
        session_ctx = compute_session_context()

        # Fetch sentiment data (Fear & Greed Index)
        sentiment_data = None
        try:
            sentiment_data = await self._sentiment.get_fear_greed()
        except Exception as e:
            logger.debug(f"Sentiment fetch failed: {e}")

        if sentiment_data:
            await self._emit("sentiment_updated", sentiment_data)

        # Get order book imbalance from WebSocket (1.0 = neutral if no data)
        ob_imbalance = await self._market_data.get_order_book_imbalance(pair_symbol)

        # Build AI context with full learning data + session + sentiment
        context = MarketContext(
            pair=pair_symbol,
            current_price=current_price,
            indicators=analysis.get('indicators', {}),
            portfolio_value_usd=float(portfolio.total_value_usd),
            cash_available_usd=portfolio.cash_usd,
            current_position_size=pos_qty,
            current_position_entry=pos_entry,
            current_unrealized_pnl_pct=pos_pnl_pct,
            fee_break_even_pct=float(fees.break_even_pct),
            performance_summary=perf_summary,
            recent_decisions=recent_decisions,
            lessons_learned=lessons,
            market_regime=analysis.get('regime', 'unknown'),
            volatility_pct=analysis.get('volatility_pct', 0.0),
            session_context=session_ctx,
            sentiment_data=sentiment_data,
            order_book_imbalance=ob_imbalance,
        )

        # Get AI decision if not already set by mean reversion
        if decision is None:
            decision = await self._ai.analyze(context)


        # Record every decision in journal (including HOLDs)
        risk_assessment_dict = None

        await self._emit("decision_made", {
            "pair": pair_symbol,
            "action": decision.action,
            "confidence": decision.confidence,
            "reasoning": decision.reasoning,
        })

        if decision.action == 'HOLD':
            await self._journal.record_decision(
                pair=pair_symbol,
                action='HOLD',
                confidence=decision.confidence,
                reasoning=decision.reasoning,
                indicators=analysis.get('indicators', {}),
                price=current_price,
                portfolio_value_usd=float(portfolio.total_value_usd),
            )
            # Set cooldown to avoid re-analyzing unchanged pair
            self._pair_cooldowns[pair_symbol] = (
                self._cycle_count + self._settings.trading.cooldown_hold
            )
            return

        # Risk check
        current_positions = {
            p.asset: p.current_value_usd for p in portfolio.positions
        }
        atr_result = analysis.get('indicators', {}).get('atr')
        atr_val = atr_result.value if atr_result else None

        assessment = self._risk.assess_trade(
            decision=decision,
            current_price=current_price,
            atr=atr_val,
            portfolio_value_usd=float(portfolio.total_value_usd),
            cash_available=portfolio.cash_usd,
            current_positions=current_positions,
            session=session_ctx,
        )

        await self._emit("risk_assessment", {
            "pair": pair_symbol,
            "approved": assessment.approved,
            "position_size_usd": assessment.position_size_usd,
            "stop_loss_price": assessment.stop_loss_price,
            "take_profit_price": assessment.take_profit_price,
            "reward_risk_ratio": assessment.reward_risk_ratio,
            "rejection_reason": assessment.rejection_reason,
        })

        # Record decision with risk assessment
        risk_assessment_dict = {
            'approved': assessment.approved,
            'position_size_usd': assessment.position_size_usd,
            'stop_loss_price': assessment.stop_loss_price,
            'take_profit_price': assessment.take_profit_price,
            'reward_risk_ratio': assessment.reward_risk_ratio,
            'rejection_reason': assessment.rejection_reason,
        }

        journal_id = await self._journal.record_decision(
            pair=pair_symbol,
            action=decision.action,
            confidence=decision.confidence,
            reasoning=decision.reasoning,
            indicators=analysis.get('indicators', {}),
            price=current_price,
            portfolio_value_usd=float(portfolio.total_value_usd),
            risk_assessment=risk_assessment_dict,
        )

        if not assessment.approved:
            # Set cooldown to avoid re-analyzing a rejected pair
            self._pair_cooldowns[pair_symbol] = (
                self._cycle_count + self._settings.trading.cooldown_rejected
            )
            return

        # Execute trade (dry run vs live)
        if self._settings.trading.mode == 'dry_run':
            logger.info(
                f"{Colors.WARNING}[DRY RUN]{Colors.RESET} "
                f"Would {decision.action} {pair_symbol}: "
                f"${assessment.position_size_usd:,.2f} "
                f"({assessment.position_size_qty:.6f} units) "
                f"@ ${current_price:,.4f} | "
                f"SL: ${assessment.stop_loss_price:,.4f} "
                f"TP: ${assessment.take_profit_price:,.4f}"
            )
        else:
            await self._execute_trade(
                pair, decision, assessment, current_price, position, journal_id,
                market_data=market_data,
            )

    async def _handle_grid_strategy(
        self,
        pair_symbol: str,
        pair: TradingPair,
        current_price: float,
        analysis: Dict,
        portfolio,
    ) -> None:
        """Handle grid trading strategy for ranging/consolidating markets.

        If a grid is active: check fills, recalibrate if needed.
        If no grid: calculate and deploy a new grid.
        """
        indicators = analysis.get('indicators', {})
        atr_ind = indicators.get('atr')
        atr_val = atr_ind.value if atr_ind else 0
        donchian = indicators.get('donchian_20', {})
        regime = analysis.get('regime', 'unknown')

        if self._grid_strategy.has_active_grid(pair_symbol):
            # Check if grid needs recalibration
            if self._grid_strategy.needs_recalibration(
                pair_symbol, current_price, atr_val, regime,
            ):
                await self._grid_strategy.cancel_grid(pair_symbol)
                # Will re-deploy below
            else:
                # Check for fills and place counter-orders
                fill_events = await self._grid_strategy.check_fills(pair_symbol)
                for event in fill_events:
                    await self._persist_grid_fill(event)
                    await self._journal.record_decision(
                        pair=pair_symbol,
                        action=event['side'].upper(),
                        confidence=0.70,
                        reasoning=(
                            f"Grid {event['side']} fill at level {event['level']} "
                            f"@ ${event['price']:,.4f}, "
                            f"profit: ${event.get('profit_usd', 0):+,.2f}"
                        ),
                        indicators=indicators,
                        price=event['price'],
                        portfolio_value_usd=float(portfolio.total_value_usd),
                    )

                # Log grid status
                summary = self._grid_strategy.get_grid_summary(pair_symbol)
                if summary:
                    logger.info(
                        f"{Colors.INFO}[Grid]{Colors.RESET} "
                        f"{pair_symbol}: {summary['open_orders']} open, "
                        f"{summary['fills_count']} fills, "
                        f"profit: ${summary['total_profit_usd']:+,.2f}"
                    )
                return

        # No active grid (or just cancelled) -- deploy new grid
        if not donchian or not donchian.get('upper') or atr_val <= 0:
            logger.info(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"{pair_symbol}: Insufficient data for grid "
                f"(donchian={bool(donchian)}, atr={atr_val})"
            )
            return

        # Calculate investable cash for grid
        min_cash = portfolio.total_value_usd * self._settings.risk.min_cash_reserve_pct
        investable = max(0, portfolio.cash_usd - min_cash)
        # Allocate a portion of investable cash to the grid. Uses
        # ``strategy.grid.allocation_pct`` from the parameter store (default
        # 0.30) so operators can tune it without a code change.
        if self._param_store is not None:
            try:
                grid_alloc_pct = float(
                    self._param_store.get_float('strategy.grid.allocation_pct', 0.30)
                )
            except Exception:
                grid_alloc_pct = 0.30
        else:
            grid_alloc_pct = 0.30
        grid_alloc_pct = max(0.01, min(1.0, grid_alloc_pct))
        grid_allocation = investable * grid_alloc_pct

        if grid_allocation < 50:  # minimum $50 for a grid
            logger.info(
                f"{Colors.WARNING}[Grid]{Colors.RESET} "
                f"{pair_symbol}: Insufficient cash for grid "
                f"(${grid_allocation:,.2f} available)"
            )
            return

        grid = self._grid_strategy.calculate_grid(
            pair=pair_symbol,
            current_price=current_price,
            donchian_upper=donchian['upper'],
            donchian_lower=donchian['lower'],
            atr=atr_val,
            investable_cash=grid_allocation,
        )

        if grid:
            session_ctx = compute_session_context()
            current_positions = {
                p.asset: p.current_value_usd for p in portfolio.positions
            }
            total_grid = self._grid_strategy.total_committed_capital_usd()
            pair_grid = self._grid_strategy.committed_capital_for_pair(pair_symbol)
            ga = self._risk.assess_grid_deployment(
                pair_symbol=pair_symbol,
                grid_allocation_usd=grid.capital_allocated,
                grid_spacing=grid.grid_spacing,
                current_price=current_price,
                portfolio_value_usd=float(portfolio.total_value_usd),
                cash_available=portfolio.cash_usd,
                current_positions=current_positions,
                total_grid_committed_usd=total_grid,
                pair_grid_committed_usd=pair_grid,
                session=session_ctx,
                grid_min_confidence=self._settings.trading.grid_min_confidence,
                fee_edge_multiplier=self._settings.trading.grid_fee_edge_multiplier,
            )
            if not ga.approved:
                logger.warning(
                    f"{Colors.WARNING}[Grid]{Colors.RESET} "
                    f"{pair_symbol}: Grid deployment rejected — {ga.rejection_reason}"
                )
                return

            dry_run = self._settings.trading.mode == 'dry_run'
            if dry_run:
                logger.info(
                    f"{Colors.WARNING}[DRY RUN]{Colors.RESET} "
                    f"Would deploy {grid.num_levels}-level grid for "
                    f"{pair_symbol}: ${grid.lower_bound:,.2f}-"
                    f"${grid.upper_bound:,.2f}"
                )
            else:
                await self._grid_strategy.deploy_grid(grid)

    async def _execute_trade(
        self,
        pair: TradingPair,
        decision,
        assessment,
        current_price: float,
        existing_position: Optional[Position],
        journal_id: Optional[int] = None,
        market_data=None,
    ) -> None:
        """Execute a live trade on the exchange.

        Uses limit orders for BUY entries (maker fee) with a timeout-based
        fill strategy. Falls back to market orders if the limit is not filled.
        SELL exits use market orders for guaranteed execution.
        """
        try:
            symbol = f"{pair.base}/{pair.quote}"
            # Phase 6b: INTENT before exchange call
            intent_id = str(TradeId.generate())
            try:
                await self._lifecycle.upsert(
                    client_order_id=intent_id,
                    pair=symbol,
                    side=decision.action.lower(),
                    state='INTENT',
                    quantity=float(
                        assessment.position_size_qty
                        if decision.action == 'BUY'
                        else (float(existing_position.quantity.value) if existing_position else 0)
                    ),
                )
            except Exception:
                pass

            if decision.action == 'BUY':
                # Use limit order at best bid for maker fee
                # Determine limit price: use bid from market_data if available,
                # otherwise use current_price as a conservative limit
                if market_data and hasattr(market_data, 'bid'):
                    limit_price = float(market_data.bid.value)
                else:
                    limit_price = current_price

                try:
                    await self._lifecycle.upsert(
                        client_order_id=intent_id, pair=symbol, side='buy',
                        state='SUBMITTED',
                    )
                except Exception:
                    pass
                order = await self._exchange.create_limit_order_with_timeout(
                    symbol=symbol,
                    side='buy',
                    amount=assessment.position_size_qty,
                    price=limit_price,
                    timeout_sec=self._settings.trading.limit_order_timeout,
                    fallback_to_market=True,
                    max_market_slippage_pct=self._settings.trading.max_market_slippage_pct,
                )

                # Check if order was actually filled
                filled_qty = order.get('filled', 0) or 0
                order_status = order.get('status', 'unknown')
                if filled_qty <= 0:
                    logger.warning(
                        f"{Colors.WARNING}[Execution]{Colors.RESET} "
                        f"BUY order for {symbol} got zero fill "
                        f"(status={order_status}), skipping"
                    )
                    if journal_id:
                        await self._mark_journal_failed_fill(journal_id)
                    return
                if filled_qty < assessment.position_size_qty * 0.99:
                    logger.warning(
                        f"{Colors.WARNING}[Execution]{Colors.RESET} "
                        f"BUY partial fill for {symbol}: "
                        f"{filled_qty:.6f}/{assessment.position_size_qty:.6f} "
                        f"({filled_qty/assessment.position_size_qty*100:.0f}%)"
                    )

            elif decision.action == 'SELL' and existing_position:
                sell_qty = float(existing_position.quantity.value)
                slip = self._settings.trading.max_market_slippage_pct
                try:
                    await self._lifecycle.upsert(
                        client_order_id=intent_id, pair=symbol, side='sell',
                        state='SUBMITTED', quantity=sell_qty,
                    )
                except Exception:
                    pass
                order = await self._exchange.execute_slippage_capped_remainder(
                    symbol, 'sell', sell_qty, slip,
                )
                filled_qty = order.get('filled', 0) or 0
                if filled_qty <= 0:
                    logger.warning(
                        f"{Colors.WARNING}[Execution]{Colors.RESET} "
                        f"SELL order for {symbol} got zero fill, skipping"
                    )
                    if journal_id:
                        await self._mark_journal_failed_fill(journal_id)
                    return
            else:
                logger.warning(
                    f"{Colors.WARNING}[Execution]{Colors.RESET} "
                    f"Unrecognized decision action: '{decision.action}' "
                    f"for {symbol}. Skipping execution."
                )
                if journal_id:
                    await self._mark_journal_failed_fill(journal_id)
                return

            # Record trade
            exec_price = order.get('average') or order.get('price') or current_price
            order_type_used = order.get('order_type', 'limit')

            if decision.action == 'BUY':
                if order_type_used == 'market_fallback':
                    trade = Trade.create_market_buy(
                        pair=pair,
                        quantity=Quantity(filled_qty),
                        price=Price(exec_price),
                        stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                        take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
                    )
                else:
                    trade = Trade.create_limit_buy(
                        pair=pair,
                        quantity=Quantity(filled_qty),
                        price=Price(exec_price),
                        stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                        take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
                    )
            else:
                trade = Trade.create_market_sell(
                    pair=pair,
                    quantity=Quantity(filled_qty),
                    price=Price(exec_price),
                )
            trade.execute(Price(exec_price))

            # Record the fee for this trade.
            # Prefer the actual fee from the exchange response (Kraken-reported).
            # Fall back to our fee schedule estimate only if exchange didn't report.
            actual_fee = 0.0
            fee_info = order.get('fee', {})
            if isinstance(fee_info, dict):
                actual_fee = float(fee_info.get('cost', 0) or 0)

            if actual_fee > 0:
                trade.fee_cost = Decimal(str(actual_fee))
            else:
                try:
                    trade_size_usd = Decimal(str(filled_qty * exec_price))
                    fee_type = 'maker' if order_type_used == 'limit' else 'taker'
                    fee_result = calculate_fees(
                        trade_amount_usd=trade_size_usd,
                        entry_type=fee_type,
                        exit_type=fee_type,
                        volume_30d_usd=self._volume_30d,
                        live_maker=self._live_maker,
                        live_taker=self._live_taker,
                    )
                    trade.fee_cost = fee_result.entry_fee_usd  # Decimal
                except Exception:
                    trade.fee_cost = Decimal('0')
            fee_info = order.get('fee', {}) if isinstance(order.get('fee'), dict) else {}
            if fee_info.get('currency'):
                trade.fee_currency = str(fee_info['currency']).upper()
            else:
                trade.fee_currency = pair.quote
            oid = order.get('id')
            if oid:
                trade.venue_order_id = str(oid)
                if not trade.venue_trade_id:
                    trade.venue_trade_id = str(oid)
            trade.client_order_id = intent_id

            try:
                await self._lifecycle.upsert(
                    client_order_id=intent_id,
                    pair=symbol,
                    side=decision.action.lower(),
                    state='FILLED',
                    quantity=float(filled_qty),
                    filled_qty=float(filled_qty),
                    venue_order_id=str(oid) if oid else None,
                )
            except Exception as e:
                logger.debug(f"lifecycle upsert: {e}")

            if decision.action == 'BUY':
                if existing_position and not existing_position.is_closed:
                    existing_position.add_to_position(
                        Quantity(filled_qty), Price(exec_price))
                    pos_to_save = existing_position
                else:
                    pos_to_save = Position(
                        asset=pair.base,
                        quantity=Quantity(filled_qty),
                        entry_price=Price(exec_price),
                        stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                        take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
                        created_at=datetime.now(timezone.utc),
                        quote_currency=pair.quote,
                    )
                async with self._db.write_transaction():
                    await self._trade_repo.save(trade, commit=False)
                    await self._position_repo.save(pos_to_save, commit=False)
                self._post_shadow_from_trade(trade)

            elif decision.action == 'SELL' and existing_position:
                sell_qty = float(existing_position.quantity.value)
                is_full_exit = filled_qty >= sell_qty * 0.99  # within 1% = full

                if is_full_exit:
                    existing_position.close(Price(exec_price))
                else:
                    remaining = sell_qty - filled_qty
                    existing_position.reduce(Quantity(filled_qty))
                    logger.warning(
                        f"{Colors.WARNING}[Execution]{Colors.RESET} "
                        f"Partial SELL fill for {symbol}: "
                        f"{filled_qty:.6f}/{sell_qty:.6f} filled, "
                        f"{remaining:.6f} remaining"
                    )

                hold_hours = 0.0
                try:
                    fc = getattr(trade, 'fee_cost', Decimal('0')) or Decimal('0')
                    slice_fee = float(fc)
                except Exception:
                    slice_fee = 0.0

                # Compute realized P&L using FIFO cost basis (consistent with
                # portfolio display) instead of Position.realized_pnl which
                # uses weighted-average entry price.
                fifo_result = await self._portfolio.calculate_fifo_realized_pnl(
                    asset=pair.base,
                    sell_qty=filled_qty,
                    exit_price=exec_price,
                    exit_fee=slice_fee,
                )
                realized_pnl = fifo_result['pnl_usd']
                pnl_pct = fifo_result['pnl_pct']

                if realized_pnl != 0:
                    self._risk.record_pnl(realized_pnl)
                if existing_position.created_at:
                    now_utc = datetime.now(timezone.utc)
                    created = existing_position.created_at
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    hold_hours = (now_utc - created).total_seconds() / 3600

                buy_journal_id = None
                if not journal_id:
                    buy_journal_id = await self._journal.link_open_buy_to_journal(
                        f"{pair.base}/{pair.quote}"
                    )

                async with self._db.write_transaction():
                    await self._trade_repo.save(trade, commit=False)
                    await self._position_repo.save(existing_position, commit=False)
                    if journal_id:
                        await self._journal.record_outcome(
                            journal_id=journal_id,
                            pnl_usd=realized_pnl,
                            pnl_pct=pnl_pct,
                            hold_duration_hours=hold_hours,
                            commit=False,
                        )
                    elif buy_journal_id:
                        await self._journal.record_outcome(
                            journal_id=buy_journal_id,
                            pnl_usd=realized_pnl,
                            pnl_pct=pnl_pct,
                            hold_duration_hours=hold_hours,
                            commit=False,
                        )
                self._post_shadow_from_trade(trade)

            logger.info(
                f"{Colors.SUCCESS}[Executed]{Colors.RESET} "
                f"{decision.action} {symbol} @ ${exec_price:,.4f} "
                f"| Qty: {order.get('filled', 0):.6f} "
                f"| Order: {order.get('id', 'N/A')}"
            )

            await self._emit("trade_executed", {
                "pair": symbol,
                "action": decision.action,
                "price": exec_price,
                "quantity": order.get('filled', 0),
                "order_id": order.get('id', 'N/A'),
            })

        except Exception as e:
            logger.error(f"{Colors.ERROR}[Execution]{Colors.RESET} Failed: {e}")

    async def _mark_journal_failed_fill(self, journal_id: int) -> None:
        """Mark a decision_journal row as SKIPPED when execution did not fill."""
        try:
            now = datetime.now(timezone.utc).isoformat()
            await self._db.execute(
                """UPDATE decision_journal
                   SET outcome = 'SKIPPED', closed_at = ?
                   WHERE id = ?""",
                (now, journal_id),
            )
            await self._db.commit()
        except Exception as e:
            logger.debug(f"Failed to mark journal {journal_id} SKIPPED: {e}")

    # ------------------------------------------------------------------
    # Fee volume + shadow accounting helpers
    # ------------------------------------------------------------------

    async def _refresh_fee_volume(self) -> None:
        """Pull TradeVolume; cache volume + live maker/taker rates."""
        try:
            raw = await self._exchange.fetch_trade_volume()
            if not raw:
                logger.info(
                    f"{Colors.INFO}[Fees]{Colors.RESET} "
                    f"TradeVolume empty; using starter table "
                    f"(maker {self.TIER0_ROUND_TRIP_FEE_PCT} RT%)"
                )
                return
            parsed = parse_trade_volume_payload(raw)
            self._volume_30d = parsed['volume_30d_usd']
            self._live_maker = parsed['maker']
            self._live_taker = parsed['taker']
            logger.info(
                f"{Colors.INFO}[Fees]{Colors.RESET} "
                f"30d volume=${self._volume_30d:,.0f} | "
                f"maker={self._live_maker} taker={self._live_taker}"
            )
        except Exception as e:
            logger.warning(f"[Fees] TradeVolume refresh failed: {e}")

    async def _sync_funding_ledgers(self) -> None:
        """Import deposit/withdrawal ledgers into shadow funding (Phase 4)."""
        imported = 0
        for kind in ('deposit', 'withdrawal'):
            try:
                result = await self._exchange.fetch_ledgers(ledger_type=kind)
            except Exception as e:
                logger.debug(f"ledgers {kind}: {e}")
                continue
            ledger = result.get('ledger') or result
            if not isinstance(ledger, dict):
                continue
            for lid, row in ledger.items():
                if not isinstance(row, dict):
                    continue
                asset = row.get('asset') or row.get('aclass') or ''
                # Kraken ZUSD etc.
                from exchange.kraken_adapter import KrakenAssetMapper
                asset = KrakenAssetMapper.from_kraken(str(asset))
                amount = abs(float(row.get('amount') or 0))
                if amount <= 0:
                    continue
                ts = row.get('time')
                if ts:
                    try:
                        date = datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
                    except (TypeError, ValueError, OSError):
                        date = datetime.now(timezone.utc).isoformat()
                else:
                    date = datetime.now(timezone.utc).isoformat()
                res = self._shadow.post_funding(
                    ref_id=str(lid), date=date, amount=str(amount),
                    currency=asset, kind=kind,
                )
                if res.ok and not res.skipped:
                    imported += 1
        if imported:
            logger.info(
                f"{Colors.INFO}[Funding]{Colors.RESET} "
                f"Posted {imported} deposit/withdrawal ledger rows to shadow"
            )

    def _post_shadow_from_trade(self, trade: Trade) -> None:
        """Best-effort shadow post; never blocks trading."""
        try:
            if trade.status != TradeStatus.EXECUTED:
                return
            ev = FillEvent.from_trade_entity(trade, venue='KRAKEN')
            res = self._shadow.post_fill(ev)
            if not res.ok:
                logger.warning(
                    f"{Colors.WARNING}[Shadow]{Colors.RESET} "
                    f"post failed {ev.venue_trade_id}: {res.error}"
                )
            elif not res.skipped:
                logger.debug(
                    f"[Shadow] posted {ev.side} {ev.base} "
                    f"hash={res.audit_hash and res.audit_hash[:12]}"
                )
        except Exception as e:
            logger.debug(f"[Shadow] skip: {e}")

    async def _emit_price_map(self, prices: dict) -> None:
        """Publish MarketData dict to the dashboard event bus."""
        if not prices:
            return
        await self._emit("prices_updated", {
            sym: {
                "bid": float(data.bid.value),
                "ask": float(data.ask.value),
                "last": float(data.last.value),
                "spread_pct": float(data.calculate_spread_percentage()),
                "volume": float(data.volume.value) if data.volume else None,
                "high_24h": float(data.high_24h.value) if data.high_24h else None,
                "low_24h": float(data.low_24h.value) if data.low_24h else None,
            }
            for sym, data in prices.items()
        })

    async def _publish_dashboard_prices(self, pairs: list) -> None:
        """Fetch REST/WS prices for configured pairs and push to the dashboard."""
        if not pairs:
            return
        try:
            prices = await self._market_data.fetch_prices(list(pairs))
            await self._emit_price_map(prices)
        except Exception as e:
            logger.debug(f"Dashboard price publish failed: {e}")

    async def _persist_grid_fill(self, event: Dict) -> None:
        """Write grid fill into trades + shadow (Phase 5 unification)."""
        try:
            pair_s = event.get('pair') or ''
            if '/' not in pair_s:
                return
            base, quote = pair_s.split('/', 1)
            side = str(event.get('side', '')).upper()
            if side not in ('BUY', 'SELL'):
                return
            qty = float(event.get('quantity') or 0)
            price = float(event.get('price') or 0)
            if qty <= 0 or price <= 0:
                return
            oid = str(event.get('order_id') or '')
            venue_tid = oid or f"grid-{base}-{event.get('level')}-{price}"
            # Dedupe
            if await self._trade_repo.get_by_venue_trade_id(venue_tid):
                return
            trade_id = f"grid_{venue_tid}"[:100]
            if len(trade_id) < 3:
                trade_id = f"grid-{TradeId.generate().value[:12]}"
            if await self._trade_repo.get(trade_id):
                return
            now = datetime.now(timezone.utc)
            trade = Trade(
                id=TradeId(trade_id),
                pair=TradingPair(base, quote),
                side=TradeSide(side),
                quantity=Quantity(qty),
                price=Price(price),
                order_type=OrderType.LIMIT,
                status=TradeStatus.EXECUTED,
                created_at=now,
                executed_at=now,
                executed_price=Price(price),
                fee_cost=float(event.get('fee_cost') or 0),
                fee_currency=(event.get('fee_currency') or quote),
                venue_trade_id=venue_tid,
                venue_order_id=oid or None,
            )
            await self._trade_repo.save(trade)
            self._post_shadow_from_trade(trade)
            logger.info(
                f"{Colors.SUCCESS}[Grid]{Colors.RESET} "
                f"Persisted fill to trades+shadow: {side} {qty} {base} @ {price}"
            )
        except Exception as e:
            logger.warning(f"[Grid] persist fill failed: {e}")

    # ------------------------------------------------------------------
    # Trade history sync (Kraken -> local DB for cost basis)
    # ------------------------------------------------------------------

    async def _reconcile_positions_with_exchange(self) -> None:
        """Log CRITICAL when DB open position qty exceeds exchange balance."""
        recon = getattr(self._settings, 'reconciliation', None)
        if recon is None or not recon.enabled:
            return
        try:
            from services.accounting.recon import build_report

            balances = await self._exchange.get_balance()
            open_positions = await self._position_repo.find_open_positions()
            books: dict = {}
            exchange_cov: dict = {}
            for pos in open_positions:
                # Sum across all suffix variants (spot + staked + margin +
                # funding + bonus): Kraken reports ``BTC``, ``BTC.staked``,
                # etc. as distinct keys. A position counts if the TOTAL
                # held across all slots covers the DB quantity.
                asset = pos.asset
                prefix = f"{asset}."
                bal = float(balances.get(asset) or 0.0)
                for key, val in balances.items():
                    if key.startswith(prefix):
                        try:
                            bal += float(val or 0.0)
                        except (TypeError, ValueError):
                            continue
                qty = float(pos.quantity.value)
                books[asset] = qty
                exchange_cov[asset] = bal
            report = build_report(books, exchange_cov, relative_tolerance=0.05)
            for finding in report.findings:
                if finding.severity == 'CRITICAL':
                    logger.error(
                        f"{Colors.ERROR}[RECONCILE]{Colors.RESET} "
                        f"CRITICAL: {finding.message}"
                    )
                elif finding.severity == 'WARN':
                    logger.warning(
                        f"{Colors.WARNING}[RECONCILE]{Colors.RESET} "
                        f"WARN: {finding.message}"
                    )
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[RECONCILE]{Colors.RESET} "
                f"Reconciliation skipped: {e}"
            )
        # Check for orphaned open orders on the exchange
        try:
            await self._reconcile_open_orders()
        except Exception as e:
            logger.debug(f"Open order reconciliation skipped: {e}")

    async def _reconcile_open_orders(self) -> None:
        """Detect open orders on the exchange that the bot does not track."""
        recon = getattr(self._settings, 'reconciliation', None)
        if recon is None or not recon.enabled:
            return
        try:
            open_orders = await self._exchange.fetch_open_orders()
            if not open_orders:
                return
            for order in open_orders:
                oid = order.get('id', '?')
                symbol = order.get('symbol', '?')
                side = order.get('side', '?')
                amount = order.get('amount', 0)
                price = order.get('price', 0)
                created = order.get('datetime', '?')
                # Check if this order exists in our trade repo
                trade = await self._trade_repo.get(oid)
                if trade is None:
                    logger.error(
                        f"{Colors.ERROR}[RECONCILE]{Colors.RESET} "
                        f"CRITICAL: orphaned open order on exchange — "
                        f"id={oid} {side} {amount} {symbol} @ {price} "
                        f"(created {created}). Not tracked by bot."
                    )
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[RECONCILE]{Colors.RESET} "
                f"Open order reconciliation skipped: {e}"
            )

    async def _sync_exchange_trade_history(self) -> None:
        """Import trade history from Kraken to populate cost basis.

        Fetches all historical trades from the exchange and inserts any
        that are missing from the local trades table. This ensures FIFO
        cost basis works for positions acquired outside the bot (manual
        trades, transfers, etc.).

        Uses the Kraken trade ID as the primary key to avoid duplicates.
        Imports USD and USDC-quoted trades (USDC treated as USD-equivalent).
        """
        logger.info(
            f"{Colors.INFO}[System]{Colors.RESET} "
            f"Syncing trade history from Kraken..."
        )

        # Fetch all trades from exchange (paginated via CCXT)
        all_trades = []
        since = None  # start from the beginning
        while True:
            batch = await self._exchange.get_trade_history(
                symbol=None, since=since, limit=500,
            )
            if not batch:
                break
            all_trades.extend(batch)
            # Advance past the last trade's timestamp
            last_ts = batch[-1].get('timestamp')
            if last_ts:
                since = last_ts + 1
            else:
                break
            if len(batch) < 500:
                break
            await asyncio.sleep(1.0)  # rate limit courtesy

        if not all_trades:
            logger.info(
                f"{Colors.INFO}[System]{Colors.RESET} "
                f"No trade history found on exchange."
            )
            return

        # Filter to USD-equivalent-quoted trades for cost basis.
        # USDC and USDT are treated as 1:1 USD for FIFO calculations.
        supported_quotes = USD_QUOTE_SUFFIXES
        usd_trades = [
            t for t in all_trades
            if any(t.get('symbol', '').endswith(q) for q in supported_quotes)
        ]

        imported = 0
        skipped = 0
        for t in usd_trades:
            venue_tid = str(t.get('id') or '')
            if not venue_tid:
                continue
            trade_id = f"kraken_{venue_tid}"
            # A-01: dedupe by venue_trade_id first, then by primary key
            existing = await self._trade_repo.get_by_venue_trade_id(venue_tid)
            if existing is None:
                existing = await self._trade_repo.get(trade_id)
            if existing:
                skipped += 1
                continue

            # Parse the trade into our Trade entity
            symbol = t['symbol']
            base, quote = symbol.split('/')
            side = t['side'].upper()
            amount = float(t.get('amount', 0))
            price = float(t.get('average') or t.get('price', 0))
            fee_cost = Decimal('0')
            fee_currency = quote
            fee_info = t.get('fee', {})
            if isinstance(fee_info, dict):
                fee_cost = Decimal(str(fee_info.get('cost', 0) or 0))
                if fee_info.get('currency'):
                    fee_currency = str(fee_info['currency']).upper()

            ts = t.get('timestamp')
            if ts:
                created_at = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
            else:
                created_at = datetime.now(timezone.utc)

            if amount <= 0 or price <= 0:
                continue

            if side not in ('BUY', 'SELL'):
                # Unknown side would corrupt cost basis; skip loudly rather
                # than defaulting to BUY.
                logger.warning(
                    f"[Sync] Skipping trade {trade_id}: unknown side {side!r}"
                )
                continue

            trade = Trade(
                id=TradeId(trade_id),
                pair=TradingPair(base, quote),
                side=TradeSide(side),
                quantity=Quantity(amount),
                price=Price(price),
                order_type=OrderType(t.get('type', 'market').upper()) if t.get('type', '').upper() in ('MARKET', 'LIMIT') else OrderType.MARKET,
                status=TradeStatus.EXECUTED,
                created_at=created_at,
                executed_at=created_at,
                executed_price=Price(price),
                fee_cost=fee_cost,
                fee_currency=fee_currency,
                venue_trade_id=venue_tid,
                venue_order_id=str(t.get('order') or t.get('order_id') or '') or None,
            )
            try:
                await self._trade_repo.save(trade)
                self._post_shadow_from_trade(trade)
                imported += 1
            except Exception as e:
                logger.debug(f"[Sync] Skip trade {trade_id}: {e}")

        logger.info(
            f"{Colors.SUCCESS}[System]{Colors.RESET} "
            f"Trade history sync complete: "
            f"{imported} imported, {skipped} already in DB, "
            f"{len(all_trades)} total from exchange "
            f"({len(usd_trades)} USD/USDC-quoted)"
        )
        if imported:
            logger.info(
                f"{Colors.INFO}[Shadow]{Colors.RESET} "
                f"audit_hash={self._shadow.audit_hash()[:16]}… "
                f"posted={len(self._shadow._posted_ids)}"
            )

    # ------------------------------------------------------------------
    # Logging helpers
    # ------------------------------------------------------------------

    def _log_prices(self, prices: Dict) -> None:
        """Log fetched prices."""
        logger.info(
            f"\n{Colors.INFO}[Market Data]{Colors.RESET} "
            f"Updated {len(prices)} pairs"
        )
        for sym, data in prices.items():
            spread_pct = float(data.calculate_spread_percentage())
            logger.info(
                f" {Colors.SUBTREE}{sym}: ${float(data.last.value):,.8f} "
                f"(Spread: {spread_pct:.3f}%)"
            )

    def _log_portfolio(self, portfolio) -> None:
        """Log portfolio summary in the preferred format."""
        logger.info(
            f"\n{Colors.HEADER}[CURRENT PORTFOLIO]{Colors.RESET}\n"
            f"{'=' * 70}\n"
            f"PORTFOLIO VALUE: ${portfolio.total_value_usd:,.2f} "
            f"(${portfolio.cash_usd:,.2f} cash)"
        )

        if portfolio.positions:
            logger.info("\nHOLDINGS BREAKDOWN:")
            for pos in portfolio.positions:
                logger.info(
                    f"{Colors.SUBTREE}{pos.asset}: {float(pos.quantity):.6f} "
                    f"(${pos.current_value_usd:,.4f} USD @ ${pos.current_price:,.4f})"
                )
                if pos.cost_basis_per_unit > 0:
                    logger.info(
                        f"   {Colors.SUBTREE}Cost Basis: ${pos.cost_basis_per_unit:,.4f} "
                        f"| Total Invested: ${pos.total_invested_usd:,.2f}"
                    )
                    logger.info(
                        f"   {Colors.SUBTREE}Current Value: ${pos.current_value_usd:,.2f} "
                        f"| P&L: {pos.pnl_pct:+.1f}% (${pos.pnl_usd:+,.2f}) "
                        f"{'<< PROFITABLE' if pos.is_profitable else '!! BELOW COST BASIS'}"
                    )
                else:
                    logger.info(
                        f"   {Colors.SUBTREE}Cost Basis: UNKNOWN (no trade history)"
                )

        logger.info(
            f"\nUNREALIZED P&L: ${portfolio.unrealized_pnl_usd:+,.2f} "
            f"{'<< PROFITABLE' if portfolio.is_profitable else '!! AT LOSS'}\n"
            f"{'=' * 70}"
        )
