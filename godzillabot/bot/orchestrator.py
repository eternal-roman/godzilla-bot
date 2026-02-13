"""Trading cycle orchestrator - the main trading loop.

Clean, focused orchestrator: fetch -> analyze -> decide -> risk-check -> execute -> track.
Replaces the 1,787-line monolith with ~250 focused lines.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Optional, Any, List
from decimal import Decimal

from godzillabot.config import Settings
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from godzillabot.core.entities import Trade, Position
from godzillabot.core.enums import OrderSide, OrderType, ExecutionStatus
from godzillabot.exchange.kraken_adapter import KrakenExchangeAdapter
from godzillabot.persistence.repositories import (
    TradeRepository, PositionRepository, MarketDataRepository,
)
from godzillabot.persistence.database import Database
from godzillabot.services.market_data_service import MarketDataService
from godzillabot.services.technical_analysis import analyze_pair
from godzillabot.services.ai_decision_engine import AIDecisionEngine, MarketContext
from godzillabot.services.risk_manager import RiskManager
from godzillabot.services.portfolio_tracker import PortfolioTracker
from godzillabot.services.fee_calculator import calculate_fees
from godzillabot.constants import Colors

logger = logging.getLogger(__name__)


class TradingOrchestrator:
    """Main trading loop orchestrator."""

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

        self._running = False
        self._cycle_count = 0

    async def start(self) -> None:
        """Start the trading loop."""
        self._running = True
        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Trading orchestrator started | Mode: {self._settings.trading.mode} | "
            f"Pairs: {', '.join(self._settings.trading.pairs)}"
        )

        while self._running:
            try:
                self._cycle_count += 1
                await self._run_cycle()

                # Wait for next cycle
                interval = self._settings.trading.cycle_interval
                logger.info(
                    f"{Colors.SYSTEM}[System]{Colors.RESET} "
                    f"Cycle {self._cycle_count} complete. Next in {interval}s..."
                )
                await asyncio.sleep(interval)

            except asyncio.CancelledError:
                logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Orchestrator cancelled")
                break
            except Exception as e:
                logger.error(f"{Colors.ERROR}[System]{Colors.RESET} Cycle error: {e}")
                await asyncio.sleep(60)  # back off on error

    async def stop(self) -> None:
        """Stop the trading loop."""
        self._running = False
        logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Orchestrator stopping...")

    async def _run_cycle(self) -> None:
        """Execute one complete trading cycle."""
        cycle_start = datetime.now()
        logger.info(
            f"\n{Colors.HEADER}"
            f"{'=' * 70}\n"
            f"  TRADING CYCLE #{self._cycle_count} | {cycle_start.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"{'=' * 70}"
            f"{Colors.RESET}"
        )

        # Step 1: Fetch market data
        all_pairs = list(set(self._settings.trading.pairs + self._settings.trading.excluded_pairs))
        prices = await self._market_data.fetch_prices(all_pairs)

        if not prices:
            logger.warning(f"{Colors.WARNING}[Market]{Colors.RESET} No price data fetched")
            return

        self._log_prices(prices)

        # Step 2: Get balances and portfolio
        balances = await self._market_data.get_balances()
        price_map = {sym: float(data.last.value) for sym, data in prices.items()}
        portfolio = await self._portfolio.get_portfolio_summary(price_map, balances)

        self._log_portfolio(portfolio)

        # Step 3: Analyze each tradeable pair
        tradeable_pairs = [
            p for p in self._settings.trading.pairs
            if p not in self._settings.trading.excluded_pairs
        ]

        for pair_symbol in tradeable_pairs:
            if pair_symbol not in prices:
                continue

            try:
                await self._analyze_and_trade(
                    pair_symbol, prices[pair_symbol], portfolio, balances, price_map,
                )
            except Exception as e:
                logger.error(f"{Colors.ERROR}[Trade]{Colors.RESET} Error on {pair_symbol}: {e}")

        elapsed = (datetime.now() - cycle_start).total_seconds()
        logger.info(
            f"{Colors.SYSTEM}[System]{Colors.RESET} "
            f"Cycle #{self._cycle_count} completed in {elapsed:.1f}s"
        )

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

        # Fetch OHLCV for technical analysis
        ohlcv = await self._market_data.fetch_ohlcv(pair_symbol, '4h', limit=100)
        analysis = analyze_pair(ohlcv)

        # Get current position info
        position = await self._position_repo.find_by_asset(pair.base)
        pos_qty = float(position.quantity.value) if position and not position.is_closed else 0
        pos_entry = float(position.entry_price.value) if position and not position.is_closed else 0
        pos_pnl_pct = float(position.calculate_pnl_percentage(Price(current_price))) if pos_qty > 0 else 0

        # Calculate fee break-even
        trade_size_est = portfolio.cash_usd * 0.1 if portfolio.cash_usd > 0 else 1000
        fees = calculate_fees(Decimal(str(trade_size_est)))

        # Build AI context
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
        )

        # Get AI decision
        decision = await self._ai.analyze(context)

        if decision.action == 'HOLD':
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
        )

        if not assessment.approved:
            return

        # Execute trade (dry run vs live)
        if self._settings.trading.mode == 'dry_run':
            logger.info(
                f"{Colors.WARNING}[DRY RUN]{Colors.RESET} "
                f"Would {decision.action} {pair_symbol}: "
                f"${assessment.position_size_usd:,.2f} ({assessment.position_size_qty:.6f} units) "
                f"@ ${current_price:,.4f} | "
                f"SL: ${assessment.stop_loss_price:,.4f} TP: ${assessment.take_profit_price:,.4f}"
            )
        else:
            await self._execute_trade(
                pair, decision, assessment, current_price, position,
            )

    async def _execute_trade(
        self,
        pair: TradingPair,
        decision,
        assessment,
        current_price: float,
        existing_position: Optional[Position],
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
            trade = Trade.create_market_buy(
                pair=pair,
                quantity=Quantity(order.get('filled') or assessment.position_size_qty),
                price=Price(exec_price),
                stop_loss=Price(assessment.stop_loss_price) if assessment.stop_loss_price > 0 else None,
                take_profit=Price(assessment.take_profit_price) if assessment.take_profit_price > 0 else None,
            ) if decision.action == 'BUY' else Trade.create_market_sell(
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
                if existing_position.realized_pnl:
                    self._risk.record_pnl(float(existing_position.realized_pnl.amount))

            logger.info(
                f"{Colors.SUCCESS}[Executed]{Colors.RESET} "
                f"{decision.action} {symbol} @ ${exec_price:,.4f} "
                f"| Qty: {order.get('filled', 0):.6f} "
                f"| Order: {order.get('id', 'N/A')}"
            )

        except Exception as e:
            logger.error(f"{Colors.ERROR}[Execution]{Colors.RESET} Failed: {e}")

    def _log_prices(self, prices: Dict) -> None:
        """Log fetched prices."""
        logger.info(f"\n{Colors.INFO}[Market Data]{Colors.RESET} Updated {len(prices)} pairs")
        for sym, data in prices.items():
            spread_pct = float(data.calculate_spread_percentage())
            logger.info(
                f" {Colors.SUBTREE}{sym}: ${float(data.last.value):,.8f} "
                f"(Spread: {spread_pct:.3f}%)"
            )

    def _log_portfolio(self, portfolio) -> None:
        """Log portfolio summary in the preferred format."""
        pnl_symbol = "PROFITABLE" if portfolio.is_profitable else "AT LOSS"
        pnl_indicator = "<<" if portfolio.is_profitable else "!!"

        logger.info(
            f"\n{Colors.HEADER}[CURRENT PORTFOLIO]{Colors.RESET}\n"
            f"{'=' * 70}\n"
            f"PORTFOLIO VALUE: ${portfolio.total_value_usd:,.2f} "
            f"(${portfolio.cash_usd:,.2f} cash)"
        )

        if portfolio.positions:
            logger.info("\nHOLDINGS BREAKDOWN:")
            for pos in portfolio.positions:
                status = f"{pnl_indicator} {pnl_symbol}" if pos.is_profitable else f"!! BELOW COST BASIS"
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
