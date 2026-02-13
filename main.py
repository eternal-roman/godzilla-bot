"""GodzillaBot v3.0.0 - AI-Powered Cryptocurrency Trading Bot.

Entry point. Run with: python main.py
"""

import asyncio
import sys
import os
import signal


def main():
    """Main entry point."""
    # Windows console encoding fix
    if sys.platform == 'win32':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    from godzillabot.ui.console_app import ConsoleApplication

    app = ConsoleApplication()

    # Handle Ctrl+C gracefully
    if sys.platform == 'win32':
        # Windows: use signal handler
        def handler(signum, frame):
            print("\nShutdown signal received...")
            os._exit(0)
        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)

    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        print("\nShutdown requested.")
    except SystemExit:
        pass


if __name__ == "__main__":
    main()
