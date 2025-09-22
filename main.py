#!/usr/bin/env python3
"""GodzillaBot main entry point."""

import sys
import os
import signal
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Fix Windows console encoding for Unicode characters
if sys.platform == "win32":
    try:
        import locale
        import codecs
        # Set UTF-8 encoding for Windows console
        sys.stdout = codecs.getwriter('utf-8')(sys.stdout.detach())
        sys.stderr = codecs.getwriter('utf-8')(sys.stderr.detach())
    except:
        # Fallback to simple banner if Unicode fails
        os.environ['GODZILLABOT_SIMPLE_BANNER'] = '1'

# Add the project root to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Console app now imported inline to avoid argument parsing conflicts
from godzillabot.shared.constants import Colors
import asyncio


def signal_handler(sig, frame):
    """Handle Ctrl+C with immediate exit."""
    print(f"\n\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped by user (Ctrl+C)")
    os._exit(0)  # Immediate exit without cleanup


async def main_with_boot_validation():
    """Main entry point with boot validation."""
    import argparse
    
    # Parse command line arguments properly
    parser = argparse.ArgumentParser(description="GodzillaBot - Crypto Trading Bot")
    parser.add_argument(
        "--mode",
        choices=["live", "dry_run", "backtest"],
        default="dry_run",
        help="Trading mode"
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to configuration file"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="Logging level"
    )
    parser.add_argument(
        "--skip-boot",
        action="store_true",
        help="Skip boot validation"
    )
    
    # Handle legacy positional mode argument
    if len(sys.argv) > 1 and sys.argv[1] in ["live", "dry_run", "backtest"] and not sys.argv[1].startswith('--'):
        # Convert positional mode to --mode flag for compatibility
        sys.argv = [sys.argv[0], '--mode', sys.argv[1]] + sys.argv[2:]
    
    args = parser.parse_args()
    mode = args.mode
    
    # Run boot validation first (unless --skip-boot flag is provided)
    if not args.skip_boot:
        print(f"{Colors.INFO}[Boot]{Colors.RESET} Running system validation...")
        
        try:
            from godzillabot.core.boot_loader import run_boot_validation
            
            # Run boot validation (quiet mode for main startup)
            report = await run_boot_validation(mode=mode, verbose=False)
            
            if not report.is_system_ready:
                print(f"{Colors.ERROR}[Boot]{Colors.RESET} System validation failed!")
                print(f"{Colors.ERROR}[Boot]{Colors.RESET} Run 'python boot_validation.py {mode}' for detailed report")
                for failure in report.critical_failures:
                    print(f"{Colors.ERROR}[Critical]{Colors.RESET} {failure.name}: {failure.message}")
                os._exit(1)
            
            print(f"{Colors.SUCCESS}[Boot]{Colors.RESET} System validation passed ({report.passed_checks}/{report.total_checks} checks)")
            
        except Exception as e:
            print(f"{Colors.ERROR}[Boot]{Colors.RESET} Boot validation failed: {e}")
            print(f"{Colors.INFO}[Boot]{Colors.RESET} Continuing with startup (use --skip-boot to disable validation)")
    
    # Run the main application
    from godzillabot.presentation.console.app import ConsoleApplication
    from godzillabot.shared.config import ConfigLoader
    from godzillabot.infrastructure.logging import setup_logging
    
    # Setup logging
    setup_logging(level=args.log_level)
    
    # Load configuration
    config_loader = ConfigLoader()
    settings = config_loader.load_from_file(args.config)
    
    # Validate configuration
    config_loader.validate(settings)
    
    # Create and run application
    app = ConsoleApplication(settings, mode=args.mode)
    
    try:
        await app.initialize()
        await app.run()
    except KeyboardInterrupt:
        # Immediate exit on Ctrl+C - don't hang in shutdown
        print(f"\n{Colors.WARNING}[Interrupted]{Colors.RESET} Stopping GodzillaBot...")
        await app.shutdown()
        return
    except Exception as e:
        print(f"{Colors.ERROR}[Fatal]{Colors.RESET} {e}")
        import traceback
        traceback.print_exc()
        await app.shutdown()
        os._exit(1)
    finally:
        # Ensure cleanup even on normal exit
        await app.shutdown()


if __name__ == "__main__":
    # Set up immediate exit handler
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        asyncio.run(main_with_boot_validation())
    except KeyboardInterrupt:
        print(f"\n\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped")
        os._exit(0)  # Force immediate exit
    except Exception as e:
        print(f"\n{Colors.ERROR}[Fatal Error]{Colors.RESET} {e}")
        import traceback
        traceback.print_exc()
        os._exit(1)  # Force immediate exit