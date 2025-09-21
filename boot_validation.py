#!/usr/bin/env python3
"""
GodzillaBot Boot Validation Script

Run this script before starting GodzillaBot to validate the entire system.

Usage:
    python boot_validation.py [mode] [--quiet]
    
Examples:
    python boot_validation.py backtest
    python boot_validation.py dry_run --quiet
    python boot_validation.py live
"""

import asyncio
import sys
import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Add project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

# Fix Windows console encoding for Unicode characters
if sys.platform == "win32":
    try:
        import locale
        import codecs
        sys.stdout = codecs.getwriter('utf-8')(sys.stdout.detach())
        sys.stderr = codecs.getwriter('utf-8')(sys.stderr.detach())
    except:
        os.environ['GODZILLABOT_SIMPLE_BANNER'] = '1'

from godzillabot.core.boot_loader import run_boot_validation


async def main():
    """Main boot validation entry point."""
    # Parse arguments
    mode = "dry_run"
    verbose = True
    
    if len(sys.argv) > 1:
        mode = sys.argv[1]
    
    if "--quiet" in sys.argv:
        verbose = False
    
    # Validate mode
    if mode not in ["live", "dry_run", "backtest"]:
        print(f"❌ Invalid mode: {mode}")
        print("Valid modes: live, dry_run, backtest")
        sys.exit(1)
    
    try:
        # Run boot validation
        report = await run_boot_validation(mode=mode, verbose=verbose)
        
        # Print final result
        if report.is_system_ready:
            print(f"🎉 GodzillaBot is ready for {mode.upper()} mode!")
            sys.exit(0)
        else:
            print(f"💥 GodzillaBot is NOT ready - {len(report.critical_failures)} critical failures detected!")
            sys.exit(1)
    
    except KeyboardInterrupt:
        print("\n⏹️  Boot validation interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"💥 Boot validation failed with unexpected error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
