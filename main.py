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

from godzillabot.presentation.console.app import main
from godzillabot.shared.constants import Colors
import asyncio


def signal_handler(sig, frame):
    """Handle Ctrl+C with immediate exit."""
    print(f"\n\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped by user (Ctrl+C)")
    os._exit(0)  # Immediate exit without cleanup


if __name__ == "__main__":
    # Set up immediate exit handler
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print(f"\n\n{Colors.WARNING}[Exit]{Colors.RESET} GodzillaBot stopped")
        os._exit(0)  # Force immediate exit
    except Exception as e:
        print(f"\n{Colors.ERROR}[Fatal Error]{Colors.RESET} {e}")
        import traceback
        traceback.print_exc()
        os._exit(1)  # Force immediate exit