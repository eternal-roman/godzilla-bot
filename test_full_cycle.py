#!/usr/bin/env python3
"""Test full trading cycle execution."""

import sys
import os
import asyncio
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from godzillabot.presentation.console.app import ConsoleApplication
from godzillabot.shared.config import ConfigLoader
from godzillabot.infrastructure.logging import setup_logging
from godzillabot.shared.constants import Colors


async def test_full_cycle():
    """Test full trading cycle execution."""
    print(f"{Colors.SYSTEM}[Test]{Colors.RESET} Testing full trading cycle...")
    
    try:
        setup_logging('INFO')
        loader = ConfigLoader()
        settings = loader.load()
        app = ConsoleApplication(settings, mode='dry_run')
        
        await app.initialize()
        print(f"{Colors.SUCCESS}[Test]{Colors.RESET} Application initialized")
        
        await app._orchestrator.start()
        print(f"{Colors.SUCCESS}[Test]{Colors.RESET} Trading cycle started")
        
        # Run for 5 seconds to complete one cycle
        await asyncio.sleep(5)
        
        await app._orchestrator.stop()
        print(f"{Colors.SUCCESS}[Test]{Colors.RESET} Trading cycle stopped")
        
        await app.shutdown()
        print(f"{Colors.SUCCESS}[Test]{Colors.RESET} Application shutdown")
        
        print(f"\n{Colors.SUCCESS}[Test]{Colors.RESET} Full cycle test passed!")
        return True
        
    except Exception as e:
        print(f"\n{Colors.ERROR}[Test]{Colors.RESET} Test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    success = asyncio.run(test_full_cycle())
    sys.exit(0 if success else 1)

