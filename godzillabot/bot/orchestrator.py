"""Trading cycle orchestrator - the main trading loop.

Dual-speed architecture:
  - Trading loop (slow, default 15min): scan -> analyze -> decide -> risk-check -> execute
  - Monitoring loop (fast, default 60s): SL/TP checks, trailing stops, circuit breaker
  - Daily reset loop (midnight UTC): compute metrics, reset counters, log summary
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional
from decimal import Decimal

from godzillabot.config import Settings
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.entities import Trade, Position
from godzillabot.core.enums import OrderType
from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.persistence.repositories import (
    TradeRepository, PositionRepository, MarketDataRepository,
)
from godzillabot.persistence.database import Database
from godzillabot.services.market_data_service import MarketDataService
from godzillabot.services.technical_analysis import (
    analyze_pair, multi_timeframe_analysis, compute_session_context,
)
from godzillabot.services.ai_decision_engine import AIDecisionEngine, MarketContext
from godzillabot.services.risk_manager import RiskManager
from godzillabot.services.portfolio_tracker import PortfolioTracker
from godzillabot.services.fee_calculator import calculate_fees
from godzillabot.services.trade_journal import TradeJournal
from godzillabot.services.position_monitor import PositionMonitor
from godzillabot.services.pair_scanner import PairScanner
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class TradingOrchestrator:
    """Main trading loop orchestrator with dual-speed architecture."""

    def __init__(
        self,
        settings: Settings,
        exchange: KrakenExchangeAdapter,
        db: Database,
        ai_engine: AIDecisionEngine,
        risk_manager: RiskManager,
    ):
        self._settings = settings
        self._exchange = exchange
        self._db = db
        self._ai = ai_engine
        self._risk = risk_manager

        # Repositories
        self._trade_repo = TradeRepository(db)
        self._position_repo = PositionRepository(db)
        self._market_repo = MarketDataRepository(db)

        # Services
        self._market_data = MarketDataService(exchange, self._market_repo)
        self._portfolio = PortfolioTracker(self._trade_repo, self._position_repo)
        self._journal = TradeJournal(db)
        self._monitor = PositionMonitor(
            exchange=exchange,
            position_repo=self._position_repo,
            trade_repo=self._trade_repo,
            db=db,
            risk_config=settings.risk,
            trading_config=settings.trading,
        )

        # Pair scanner -- dynamically discovers pairs from exchange
        scanner_enabled = getattr(settings.trading, 'scanner_enabled', False)
        scanner_top_n = getattr(settings.trading, 'scanner_top_n', 5)
        self._scanner = PairScanner(
            exchange=exchange,
            top_n=scanner_top_n,
        ) if scanner_enabled else None

        self._running = False
        self._cycle_count = 0
        self._last_daily_reset: Optional[datetime] = None

    async def start(self) -> None:
        """Start the trading loop with concurrent monitoring."""
        self._running = True
        dry_run = self._settings.trading.mode == 'dry_run'

        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Trading orchestrator started | Mode: {self._settings.trading.mode} | "
            f"Pairs: {', '.join(self._settings.trading.pairs)} | "
            f"Scanner: {'ON' if self._scanner else 'OFF'}"
        )

        # Initialize portfolio peak for circuit breaker
        try:
            balances = await self._market_data.get_balances()
            cash = balances.get('USD', 0.0)
            self._monitor.set_portfolio_peak(cash)
        except Exception:
            pass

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
        """Stop the trading loop."""
        self._running = False
        logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Orchestrator stopping...")

    # ------------------------------------------------------------------
    # Trading loop (slow cycle)
    # ------------------------------------------------------------------

    async def _trading_loop(self) -> None:
        """Main trading analysis loop."""
        while self._running:
            try:
                self._cycle_count += 1
                await self._run_cycle()

                interval = self._settings.trading.cycle_interval
                logger.info(
                    f"{Colors.SYSTEM}[System]{Colors.RESET} "
                    f"Cycle {self._cycle_count} complete. Next in {interval}s..."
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
        """Fast position monitoring loop."""
        interval = getattr(self._settings.trading, 'position_check_interval', 60)
        dry_run = self._settings.trading.mode == 'dry_run'

        # Wait for first trading cycle to complete before monitoring
        await asyncio.sleep(10)

        while self._running:
            try:
                if self._monitor.is_halted:
                    logger.warning(
                        f"{Colors.WARNING}[Monitor]{Colors.RESET} "
                        f"Trading halted by circuit breaker. Waiting..."
                    )
                    await asyncio.sleep(interval * 5)
                    continue

                actions = await self._monitor.check_positions(dry_run=dry_run)

                # Record any triggered exits in the journal
                for action in actions:
                    if action.get('reason') in ('STOP_LOSS', 'TAKE_PROFIT',
                                                 'TRAILING_STOP', 'CIRCUIT_BREAKER'):
                        pair = f"{action['asset']}/USD"
                        journal_id = await self._journal.link_open_buy_to_journal(pair)
                        if journal_id:
                            await self._journal.record_outcome(
                                journal_id=journal_id,
                                pnl_usd=action.get('pnl_usd', 0),
                                pnl_pct=action.get('pnl_pct', 0),
                                hold_duration_hours=action.get('hold_duration_hours', 0),
                            )

                await asyncio.sleep(interval)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(
                    f"{Colors.ERROR}[Monitor]{Colors.RESET} Monitor loop error: {e}"
                )
                await asyncio.sleep(interval)

    # ------------------------------------------------------------------
    # Daily reset loop
    # ------------------------------------------------------------------

    async def _daily_reset_loop(self) -> None:
        """Runs at midnight UTC to compute metrics and reset counters."""
        while self._running:
            try:
                now = datetime.now(timezone.utc)

                # Check if we should run (once per day, after midnight)
                if self._last_daily_reset is None or now.date() > self._last_daily_reset.date():
                    if now.hour >= 0:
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

                        # Reset daily P&L
                        self._risk.reset_daily()
                        self._last_daily_reset = now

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
        cycle_start = datetime.now()
        logger.info(
            f"\n{Colors.HEADER}"
            f"{'=' * 70}\n"
            f"  TRADING CYCLE #{self._cycle_count} | "
            f"{cycle_start.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"{'=' * 70}"
            f"{Colors.RESET}"
        )

        # Check circuit breaker
        if self._monitor.is_halted:
            logger.warning(
                f"{Colors.WARNING}[System]{Colors.RESET} "
                f"Trading halted by circuit breaker. Skipping cycle."
            )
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

        # Step 3: Get balances and portfolio
        balances = await self._market_data.get_balances()
        price_map = {sym: float(data.last.value) for sym, data in prices.items()}
        portfolio = await self._portfolio.get_portfolio_summary(price_map, balances)

        self._log_portfolio(portfolio)

        # Update circuit breaker with current portfolio value
        self._monitor.set_portfolio_peak(portfolio.total_value_usd)

        # Step 4: Analyze each tradeable pair
        excluded = set(getattr(self._settings.trading, 'excluded_pairs', []))
        for pair_symbol in tradeable_pairs:
            if pair_symbol in excluded or pair_symbol not in prices:
                continue

            try:
                await self._analyze_and_trade(
                    pair_symbol, prices[pair_symbol], portfolio, balances, price_map,
                )
            except Exception as e:
                logger.error(
                    f"{Colors.ERROR}[Trade]{Colors.RESET} Error on {pair_symbol}: {e}"
                )

        elapsed = (datetime.now() - cycle_start).total_seconds()
        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Cycle #{self._cycle_count} completed in {elapsed:.1f}s"
        )

    async def _get_tradeable_pairs(self) -> List[str]:
        """Get pairs to analyze this cycle, optionally using scanner."""
        if self._scanner:
            try:
                # Get currently held assets to avoid excluding them
                positions = await self._position_repo.find_open_positions()
                held_pairs = {f"{p.asset}/USD" for p in positions}

                opportunities = await self._scanner.scan()
                scanned_pairs = [opp.pair for opp in opportunities]

                # Always include pairs we currently hold positions in
                result = list(set(scanned_pairs) | held_pairs)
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
        ohlcv_4h = await self._market_data.fetch_ohlcv(pair_symbol, '4h', limit=100)
        ohlcv_1h = await self._market_data.fetch_ohlcv(pair_symbol, '1h', limit=100)

        # Run analysis
        if ohlcv_4h and ohlcv_1h and len(ohlcv_1h) >= 30:
            analysis = multi_timeframe_analysis(ohlcv_4h, ohlcv_1h)
        else:
            analysis = analyze_pair(ohlcv_4h or [], timeframe='4h')

        # Get current position info
        position = await self._position_repo.find_by_asset(pair.base)
        pos_qty = float(position.quantity.value) if position and not position.is_closed else 0
        pos_entry = float(position.entry_price.value) if position and not position.is_closed else 0
        pos_pnl_pct = float(position.calculate_pnl_percentage(Price(current_price))) if pos_qty > 0 else 0

        # Calculate fee break-even
        trade_size_est = portfolio.cash_usd * 0.1 if portfolio.cash_usd > 0 else 1000
        fees = calculate_fees(Decimal(str(trade_size_est)))

        # Get learning context from journal
        perf_summary = await self._journal.get_performance_summary()
        recent_decisions = await self._journal.get_recent_decisions(pair_symbol, limit=5)
        lessons = await self._journal.get_lessons_learned(pair_symbol)

        # Compute FOREX session context for time-aware decisions
        session_ctx = compute_session_context()

        # Build AI context with full learning data + session awareness
        context = MarketContext(
            pair=pair_symbol,
            current_price=current_price,
            indicators=analysis.get('indicators', {}),
            portfolio_value_usd=portfolio.total_value_usd,
            cash_available_usd=portfolio.cash_usd,
            current_position_size=pos_qty,
            current_position_entry=pos_entry,
            current_pnl_pct=pos_pnl_pct,
            fee_break_even_pct=float(fees.break_even_pct),
            performance_summary=perf_summary,
            recent_decisions=recent_decisions,
            lessons_learned=lessons,
            market_regime=analysis.get('regime', 'unknown'),
            volatility_pct=analysis.get('volatility_pct', 0.0),
            session_context=session_ctx,
        )

        # Get AI decision
        decision = await self._ai.analyze(context)

        # Record every decision in journal (including HOLDs)
        risk_assessment_dict = None

        if decision.action == 'HOLD':
            await self._journal.record_decision(
                pair=pair_symbol,
                action='HOLD',
                confidence=decision.confidence,
                reasoning=decision.reasoning,
                indicators=analysis.get('indicators', {}),
                price=current_price,
                portfolio_value=portfolio.total_value_usd,
            )
            return

        # Risk check
        current_positions = {
            p.asset: p.current_value_usd for p in portfolio.positions
        }
        atr_val = analysis.get('indicators', {}).get('atr')

        assessment = self._risk.assess_trade(
            decision=decision,
            current_price=current_price,
            atr=atr_val,
            portfolio_value=portfolio.total_value_usd,
            cash_available=portfolio.cash_usd,
            current_positions=current_positions,
            session=session_ctx,
        )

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
            portfolio_value=portfolio.total_value_usd,
            risk_assessment=risk_assessment_dict,
        )

        if not assessment.approved:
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
            )

    async def _execute_trade(
        self,
        pair: TradingPair,
        decision,
        assessment,
        current_price: float,
        existing_position: Optional[Position],
        journal_id: Optional[int] = None,
    ) -> None:
        """Execute a live trade on the exchange."""
        try:
            symbol = f"{pair.base}/{pair.quote}"

            if decision.action == 'BUY':
                order = await self._exchange.create_order(
                    symbol=symbol, type='market', side='buy',
                    amount=assessment.position_size_qty,
                )
            elif decision.action == 'SELL' and existing_position:
                sell_qty = float(existing_position.quantity.value)
                order = await self._exchange.create_order(
                    symbol=symbol, type='market', side='sell',
                    amount=sell_qty,
                )
            else:
                return

            # Record trade
            exec_price = order.get('average') or order.get('price') or current_price
            if decision.action == 'BUY':
                trade = Trade.create_market_buy(
                    pair=pair,
                    quantity=Quantity(order.get('filled') or assessment.position_size_qty),
                    price=Price(exec_price),
                    stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                    take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
                )
            else:
                trade = Trade.create_market_sell(
                    pair=pair,
                    quantity=Quantity(order.get('filled') or float(existing_position.quantity.value)),
                    price=Price(exec_price),
                )
            trade.execute(Price(exec_price))
            await self._trade_repo.save(trade)

            # Update position
            if decision.action == 'BUY':
                if existing_position and not existing_position.is_closed:
                    existing_position.add_to_position(
                        Quantity(assessment.position_size_qty), Price(exec_price))
                    await self._position_repo.save(existing_position)
                else:
                    new_pos = Position(
                        asset=pair.base,
                        quantity=Quantity(assessment.position_size_qty),
                        entry_price=Price(exec_price),
                        stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                        take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
                        created_at=datetime.now(),
                    )
                    await self._position_repo.save(new_pos)

            elif decision.action == 'SELL' and existing_position:
                existing_position.close(Price(exec_price))
                await self._position_repo.save(existing_position)

                # Record P&L
                realized_pnl = 0.0
                pnl_pct = 0.0
                hold_hours = 0.0
                if existing_position.realized_pnl:
                    realized_pnl = float(existing_position.realized_pnl.amount)
                    self._risk.record_pnl(realized_pnl)
                entry = float(existing_position.entry_price.value)
                if entry > 0:
                    pnl_pct = (exec_price - entry) / entry * 100
                if existing_position.created_at:
                    now_utc = datetime.now(timezone.utc)
                    created = existing_position.created_at
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    hold_hours = (now_utc - created).total_seconds() / 3600

                # Record outcome in journal
                if journal_id:
                    await self._journal.record_outcome(
                        journal_id=journal_id,
                        pnl_usd=realized_pnl,
                        pnl_pct=pnl_pct,
                        hold_duration_hours=hold_hours,
                    )
                else:
                    # Try to find the matching BUY journal entry
                    buy_journal_id = await self._journal.link_open_buy_to_journal(
                        f"{pair.base}/{pair.quote}"
                    )
                    if buy_journal_id:
                        await self._journal.record_outcome(
                            journal_id=buy_journal_id,
                            pnl_usd=realized_pnl,
                            pnl_pct=pnl_pct,
                            hold_duration_hours=hold_hours,
                        )

            logger.info(
                f"{Colors.SUCCESS}[Executed]{Colors.RESET} "
                f"{decision.action} {symbol} @ ${exec_price:,.4f} "
                f"| Qty: {order.get('filled', 0):.6f} "
                f"| Order: {order.get('id', 'N/A')}"
            )

        except Exception as e:
            logger.error(f"{Colors.ERROR}[Execution]{Colors.RESET} Failed: {e}")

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
                    f"{Colors.SUBTREE}{pos.asset}: {pos.quantity:.6f} "
                    f"(${pos.current_value_usd:,.4f} USD @ ${pos.current_price:,.4f})"
                )
                logger.info(
                    f"   {Colors.SUBTREE}Cost Basis: ${pos.cost_basis_per_unit:,.4f} "
                    f"| Total Invested: ${pos.total_invested_usd:,.2f}"
                )
                logger.info(
                    f"   {Colors.SUBTREE}Current Value: ${pos.current_value_usd:,.2f} "
                    f"| P&L: {pos.pnl_pct:+.1f}% (${pos.pnl_usd:+,.2f}) "
                    f"{'<< PROFITABLE' if pos.is_profitable else '!! BELOW COST BASIS'}"
                )

        logger.info(
            f"\nUNREALIZED P&L: ${portfolio.unrealized_pnl_usd:+,.2f} "
            f"{'<< PROFITABLE' if portfolio.is_profitable else '!! AT LOSS'}\n"
            f"{'=' * 70}"
        )
