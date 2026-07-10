"""GodzillaBot v0.5.5.

Entry point:
  Dry run:       python main.py --dry-run
  Live trading:  python main.py --live
  Backtest:      python main.py --backtest --pair BTC/USD --bars 720
  Walk-forward:  python main.py --backtest --optimize --pair ETH/USD --bars 2000
"""

import argparse
import asyncio
import logging
import sys
import os
import signal


def _parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='GodzillaBot v0.5.5',
    )
    parser.add_argument(
        '--backtest', action='store_true',
        help='Run backtest mode instead of live trading',
    )
    parser.add_argument(
        '--pair', default='BTC/USD',
        help='Pair to backtest (default: BTC/USD)',
    )
    parser.add_argument(
        '--bars', type=int, default=720,
        help='Number of 1h candles to fetch (default: 720 = 30 days)',
    )
    parser.add_argument(
        '--capital', type=float, default=600.0,
        help='Starting capital for backtest (default: $600)',
    )
    parser.add_argument(
        '--optimize', action='store_true',
        help='Run walk-forward optimization instead of single backtest',
    )
    parser.add_argument(
        '--dashboard', action='store_true',
        help='Start web dashboard (FastAPI + React UI)',
    )
    parser.add_argument(
        '--port', type=int, default=8080,
        help='Dashboard port (default: 8080)',
    )
    parser.add_argument(
        '--host', default='127.0.0.1',
        help='Dashboard bind host (default: 127.0.0.1 -- loopback only). '
             'Pass 0.0.0.0 to expose on the LAN (requires '
             'GODZILLABOT_DASHBOARD_TOKEN).',
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        '--dry-run', action='store_true', dest='dry_run',
        help='Force dry_run mode (no real orders placed)',
    )
    mode_group.add_argument(
        '--live', action='store_true',
        help='Force live trading mode (real orders)',
    )
    return parser.parse_args()


async def run_backtest(args: argparse.Namespace) -> None:
    """Run the backtester with paginated OHLCV data from the exchange.

    This is a fully separate execution path from live trading -- no
    positions, orders, or side effects.

    Args:
        args: Parsed CLI arguments with pair, bars, capital, optimize flags.
    """
    from dotenv import load_dotenv
    load_dotenv()

    from config import load_settings
    from exchange.kraken_adapter import KrakenExchangeAdapter
    from services.backtester import Backtester
    from services.risk_manager import RiskManager

    settings = load_settings()

    from logging_setup import setup_logging
    setup_logging(
        level=settings.logging.level,
        log_file=settings.logging.log_file if settings.logging.file_enabled else None,
        console_enabled=settings.logging.console_enabled,
    )

    api_key = os.getenv('KRAKEN_API_KEY', '')
    api_secret = os.getenv('KRAKEN_SECRET_KEY', '')

    adapter = KrakenExchangeAdapter(api_key, api_secret)

    print(f"\n{'=' * 60}")
    print(f"  GODZILLABOT BACKTEST MODE")
    print(f"{'=' * 60}")
    print(f"  Pair:    {args.pair}")
    print(f"  Bars:    {args.bars} (1h candles)")
    print(f"  Capital: ${args.capital:,.2f}")
    print(f"  Mode:    {'Walk-Forward Optimization' if args.optimize else 'Single Backtest'}")
    print(f"{'=' * 60}\n")

    try:
        # Initialize with public-only access (OHLCV doesn't need auth)
        await adapter.initialize(require_auth=False)

        print(f"  Fetching {args.bars} candles for {args.pair}...")
        ohlcv_data = await adapter.fetch_ohlcv_paginated(
            symbol=args.pair,
            timeframe='1h',
            total_bars=args.bars,
        )

        if not ohlcv_data:
            print(f"  ERROR: No OHLCV data returned for {args.pair}")
            return

        print(f"  Received {len(ohlcv_data)} candles. Running analysis...\n")

        risk_mgr = RiskManager(settings.risk, settings.trading)
        backtester = Backtester(
            risk_config=settings.risk,
            initial_capital=args.capital,
            risk_manager=risk_mgr,
            trading_config=settings.trading,
            backtest_slippage_pct=settings.backtest_slippage_pct,
            backtest_half_spread_pct=settings.backtest_half_spread_pct,
        )

        if args.optimize:
            wf_result = await backtester.walk_forward_optimize(
                ohlcv_data, pair=args.pair,
            )
            if wf_result.get('best_params'):
                print(f"\n  BEST PARAMETERS: {wf_result['best_params']}")
                if wf_result.get('train_result'):
                    print(wf_result['train_result'].summary())
                if wf_result.get('test_result'):
                    print("\n  OUT-OF-SAMPLE VALIDATION:")
                    print(wf_result['test_result'].summary())
            else:
                print("  Walk-forward optimization could not complete (insufficient data).")
        else:
            result = await backtester.run(ohlcv_data, pair=args.pair)
            print(result.summary())

    except Exception as e:
        print(f"  ERROR: Backtest failed: {e}")
        logging.exception("Backtest error")
    finally:
        await adapter.close()


def main():
    """Main entry point."""
    # Windows console encoding fix
    if sys.platform == 'win32':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    args = _parse_args()

    # Flag validation: warn on ignored flags
    if args.pair != 'BTC/USD' and not args.backtest:
        print("  WARNING: --pair is only used with --backtest; ignoring.")
    if args.port != 8080 and not args.dashboard:
        print("  WARNING: --port is only used with --dashboard; ignoring.")

    if args.backtest:
        # Backtest mode -- separate execution path, no live trading
        try:
            asyncio.run(run_backtest(args))
        except KeyboardInterrupt:
            print("\nBacktest interrupted.")
        return

    if args.dashboard:
        # Web dashboard mode -- FastAPI serves React UI + trading engine
        mode = 'live' if args.live else 'dry_run'
        try:
            import uvicorn
            from dashboard.app import create_app
            # Safety: if operator chose 0.0.0.0 (LAN exposure), require an
            # auth token to avoid shipping a kill-switch on an open port.
            host = args.host
            if host in ('0.0.0.0', '::') and not os.getenv('GODZILLABOT_DASHBOARD_TOKEN'):
                print(
                    "\n  ERROR: refusing to bind dashboard to "
                    f"{host} without GODZILLABOT_DASHBOARD_TOKEN set.\n"
                    "  Either set the env var or use --host 127.0.0.1."
                )
                return
            app = create_app(mode=mode)
            print(f"\n  GodzillaBot Dashboard starting on http://{host}:{args.port}")
            print(f"  Mode: {mode} | Press Ctrl+Break to stop\n")
            uvicorn.run(app, host=host, port=args.port, log_level="warning")
        except KeyboardInterrupt:
            print("\nDashboard stopped.")
        except ImportError as e:
            print(f"\n  ERROR: Dashboard dependencies missing: {e}")
            print("  Install with: pip install fastapi uvicorn[standard]")
        return

    # Live trading mode (headless console)
    from ui.console_app import ConsoleApplication

    # Determine mode override from CLI flags
    mode_override = None
    if args.dry_run:
        mode_override = 'dry_run'
    elif args.live:
        mode_override = 'live'
        print("\n  WARNING: LIVE mode — real orders may be placed. Prefer --dry-run first.\n")

    app = ConsoleApplication(mode_override=mode_override)

    # Use Ctrl+Break (SIGBREAK) for shutdown on Windows so Ctrl+C
    # remains available for copy/paste in the terminal.
    if sys.platform == 'win32':
        def handler(signum, frame):
            print("\nShutdown signal received...")
            raise KeyboardInterrupt()
        signal.signal(signal.SIGBREAK, handler)
        print("  Press Ctrl+Break to stop the bot.\n")

    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        print("\nShutdown requested.")
    except SystemExit:
        pass


if __name__ == "__main__":
    main()
