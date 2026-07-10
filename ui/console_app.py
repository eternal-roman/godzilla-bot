"""Main console application - initializes all components and runs the bot."""

import os
import logging
from typing import Optional

from dotenv import load_dotenv

from config import Settings, load_settings
from logging_setup import setup_logging
from constants import Colors
from exchange.kraken_adapter import KrakenExchangeAdapter
from persistence.database import Database
from services.ai_decision_engine import AIDecisionEngine
from services.risk_manager import RiskManager
from bot.orchestrator import TradingOrchestrator

logger = logging.getLogger(__name__)

BANNER = f"""
{Colors.HEADER}
 ██████   ██████  ██████  ███████ ██ ██      ██       █████  ██████   ██████  ████████
██       ██    ██ ██   ██    ███  ██ ██      ██      ██   ██ ██   ██ ██    ██    ██
██   ███ ██    ██ ██   ██   ███   ██ ██      ██      ███████ ██████  ██    ██    ██
██    ██ ██    ██ ██   ██  ███    ██ ██      ██      ██   ██ ██   ██ ██    ██    ██
 ██████   ██████  ██████  ███████ ██ ███████ ███████ ██   ██ ██████   ██████     ██
{Colors.RESET}
{Colors.SYSTEM} v0.5.5 | Kraken spot trading{Colors.RESET}
{'=' * 70}
"""


class ConsoleApplication:
    """Main application that wires everything together."""

    def __init__(self, config_path: str = "config.json", mode_override: Optional[str] = None):
        self._settings: Optional[Settings] = None
        self._config_path = config_path
        self._mode_override = mode_override
        self._orchestrator: Optional[TradingOrchestrator] = None
        self._exchange: Optional[KrakenExchangeAdapter] = None
        self._database: Optional[Database] = None

    async def run(self) -> None:
        """Initialize and run the trading bot."""
        try:
            print(BANNER)

            # Load environment and config
            load_dotenv()
            self._settings = load_settings(self._config_path)

            # Apply CLI mode override if provided
            if self._mode_override:
                self._settings.trading.mode = self._mode_override

            # Setup logging
            setup_logging(
                level=self._settings.logging.level,
                log_file=self._settings.logging.log_file if self._settings.logging.file_enabled else None,
                console_enabled=self._settings.logging.console_enabled,
            )

            logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} GodzillaBot v0.5.5 initializing...")

            api_key = (os.getenv('KRAKEN_API_KEY') or '').strip()
            api_secret = (os.getenv('KRAKEN_SECRET_KEY') or '').strip()
            mode = self._settings.trading.mode
            # Live always needs credentials. Dry-run can use public market data only.
            if mode == 'live' and (not api_key or not api_secret):
                logger.error(
                    f"{Colors.ERROR}[System]{Colors.RESET} "
                    f"Live mode requires KRAKEN_API_KEY and KRAKEN_SECRET_KEY"
                )
                return
            if mode == 'dry_run' and (not api_key or not api_secret):
                logger.warning(
                    f"{Colors.WARNING}[System]{Colors.RESET} "
                    f"No Kraken API keys — dry-run with public market data only "
                    f"(no balances, no private history, no real orders)"
                )

            ai_key = os.getenv(self._settings.ai.api_key_env, '')
            if not ai_key and self._settings.ai.enabled:
                logger.warning(
                    f"{Colors.WARNING}[System]{Colors.RESET} "
                    f"AI key ({self._settings.ai.api_key_env}) not set. AI decisions disabled."
                )
                self._settings.ai.enabled = False

            # Initialize database
            self._database = Database(self._settings.trading.db_path)
            await self._database.initialize()
            await self._database.validate_on_startup()
            logger.info(f"{Colors.SUCCESS}[System]{Colors.RESET} Database initialized")

            # Initialize exchange
            self._exchange = KrakenExchangeAdapter(
                api_key=api_key,
                api_secret=api_secret,
                timeout=self._settings.exchange.timeout,
            )
            require_auth = mode == 'live'
            await self._exchange.initialize(require_auth=require_auth)

            # Initialize AI engine
            ai_engine = AIDecisionEngine(self._settings.ai)

            # Initialize risk manager (passes TradingConfig for confidence_threshold)
            risk_manager = RiskManager(
                self._settings.risk, trading_config=self._settings.trading,
            )

            # Create orchestrator
            self._orchestrator = TradingOrchestrator(
                settings=self._settings,
                exchange=self._exchange,
                db=self._database,
                ai_engine=ai_engine,
                risk_manager=risk_manager,
            )

            logger.info(
                f"{Colors.SUCCESS}[System]{Colors.RESET} All components initialized\n"
                f"  Mode: {self._settings.trading.mode}\n"
                f"  AI: {self._settings.ai.provider}/{self._settings.ai.model} "
                f"({'enabled' if self._settings.ai.enabled else 'disabled'})\n"
                f"  Pairs: {', '.join(self._settings.trading.pairs)}\n"
                f"  Excluded: {', '.join(self._settings.trading.excluded_pairs)}\n"
                f"  Cycle: {self._settings.trading.cycle_interval}s"
            )

            # Run the orchestrator
            await self._orchestrator.start()

        except KeyboardInterrupt:
            logger.info(f"\n{Colors.SYSTEM}[System]{Colors.RESET} Shutdown requested...")
        except Exception as e:
            logger.error(f"{Colors.ERROR}[System]{Colors.RESET} Fatal error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await self._shutdown()

    async def _shutdown(self) -> None:
        """Clean shutdown of all components."""
        logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} Shutting down...")

        if self._orchestrator:
            await self._orchestrator.stop()

        if self._exchange:
            try:
                await self._exchange.close()
            except Exception as e:
                logger.warning(f"Exchange close error during shutdown: {e}")

        if self._database:
            try:
                await self._database.close()
            except Exception as e:
                logger.warning(f"Database close error during shutdown: {e}")

        logger.info(f"{Colors.SYSTEM}[System]{Colors.RESET} GodzillaBot stopped.")
