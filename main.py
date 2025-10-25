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


async def validate_startup_requirements(mode: str) -> bool:
    """Validate essential startup requirements without full bootloader."""
    try:
        print(f"{Colors.SYSTEM}[System]{Colors.RESET} Validating startup requirements...")
        
        # 1. Validate core imports
        try:
            from godzillabot.core.entities import Trade, Position
            from godzillabot.core.value_objects import TradingPair, Price, Quantity, Money
            from godzillabot.shared.config import ConfigLoader, Settings
            from godzillabot.infrastructure.logging import StructuredLogger
        except ImportError as e:
            print(f"{Colors.ERROR}[System]{Colors.RESET} Core import failed: {e}")
            return False
        
        # 2. Validate environment variables
        api_key = os.getenv('KRAKEN_API_KEY')
        secret = os.getenv('KRAKEN_SECRET_KEY')
        xai_key = os.getenv('XAI_API_KEY')
        
        if not api_key or not secret:
            print(f"{Colors.ERROR}[System]{Colors.RESET} Missing Kraken API credentials (KRAKEN_API_KEY, KRAKEN_SECRET_KEY)")
            return False
        
        if not xai_key:
            print(f"{Colors.ERROR}[System]{Colors.RESET} Missing xAI API key (XAI_API_KEY)")
            return False
        
        # 3. Validate database connectivity
        try:
            from godzillabot.infrastructure.persistence.sqlite import SQLiteDatabase
            
            db = SQLiteDatabase("data/godzillabot.db")
            await db.initialize()
            
            # Quick connectivity test
            cursor = await db.execute("SELECT 1")
            result = await cursor.fetchone()
            if result[0] != 1:
                raise RuntimeError("Database test query failed")
            
            await db.close()
            
        except Exception as e:
            print(f"{Colors.ERROR}[System]{Colors.RESET} Database validation failed: {e}")
            return False
        
        # 4. Validate configuration
        try:
            config_loader = ConfigLoader()
            settings = config_loader.load()
            
            if not settings.trading.pairs:
                print(f"{Colors.ERROR}[System]{Colors.RESET} No trading pairs configured")
                return False
                
        except Exception as e:
            print(f"{Colors.ERROR}[System]{Colors.RESET} Configuration validation failed: {e}")
            return False
        
        print(f"{Colors.SUCCESS}[System]{Colors.RESET} Startup requirements validated successfully")
        return True
        
    except Exception as e:
        print(f"{Colors.ERROR}[System]{Colors.RESET} Startup validation failed: {e}")
        return False


async def main_with_validation():
    """Main entry point with essential startup validation."""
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
        "--skip-validation",
        action="store_true",
        help="Skip startup validation"
    )
    
    # Handle legacy positional mode argument
    if len(sys.argv) > 1 and sys.argv[1] in ["live", "dry_run", "backtest"] and not sys.argv[1].startswith('--'):
        # Convert positional mode to --mode flag for compatibility
        sys.argv = [sys.argv[0], '--mode', sys.argv[1]] + sys.argv[2:]
    
    args = parser.parse_args()
    mode = args.mode
    
    # Run essential startup validation (unless --skip-validation flag is provided)
    if not args.skip_validation:
        if not await validate_startup_requirements(mode):
            print(f"{Colors.ERROR}[System]{Colors.RESET} Startup validation failed! Fix the issues above and try again.")
            os._exit(1)
    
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
        asyncio.run(main_with_validation())
    except KeyboardInterrupt:
        print(f"\n\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped")
        os._exit(0)  # Force immediate exit
    except Exception as e:
        print(f"\n{Colors.ERROR}[Fatal Error]{Colors.RESET} {e}")
        import traceback
        traceback.print_exc()
        os._exit(1)  # Force immediate exit