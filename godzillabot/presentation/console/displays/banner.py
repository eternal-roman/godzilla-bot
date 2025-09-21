"""Banner display for console application."""

import os
from datetime import datetime
from godzillabot.shared.constants import Colors


class BannerDisplay:
    """Display banner for GodzillaBot."""
    
    def show(self) -> None:
        """Display the application banner."""
        # Check if simple banner fallback is enabled
        if os.getenv('GODZILLABOT_SIMPLE_BANNER'):
            self.show_simple()
            return
            
        try:
            banner = f"""
{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════════════╗
║                                                                      ║
║   ██████╗  ██████╗ ██████╗ ███████╗██╗██╗     ██╗      █████╗        ║
║  ██╔════╝ ██╔═══██╗██╔══██╗╚══███╔╝██║██║     ██║     ██╔══██╗       ║
║  ██║  ███╗██║   ██║██║  ██║  ███╔╝ ██║██║     ██║     ███████║       ║
║  ██║   ██║██║   ██║██║  ██║ ███╔╝  ██║██║     ██║     ██╔══██║       ║
║  ╚██████╔╝╚██████╔╝██████╔╝███████╗██║███████╗███████╗██║  ██║       ║
║   ╚═════╝  ╚═════╝ ╚═════╝ ╚══════╝╚═╝╚══════╝╚══════╝╚═╝  ╚═╝       ║
║                                                                      ║
║                    Crypto Trading Bot v2.0.0                         ║
║                                                                      ║
╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}

{Colors.INFO}[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]{Colors.RESET} Welcome to GodzillaBot
"""
            print(banner)
        except UnicodeEncodeError:
            # Fallback to simple banner if Unicode fails
            self.show_simple()
    
    def show_simple(self) -> None:
        """Display a simple banner."""
        print(f"\n{Colors.SUCCESS}=== GodzillaBot v2.0.0 ==={Colors.RESET}")
        print(f"{Colors.INFO}Crypto Trading Bot{Colors.RESET}\n")