"""Market data display for console application."""

from typing import Dict, Optional, Any
from datetime import datetime

from godzillabot.shared.constants import Colors
from godzillabot.infrastructure.messaging.event_bus import EventHandler
from godzillabot.core.events import MarketDataFetchedEvent
from godzillabot.application.queries.market_analysis import MarketAnalysisSummary


class MarketDisplay(EventHandler):
    """Display market information in console."""
    
    def __init__(self):
        """Initialize market display."""
        self._last_update: Optional[datetime] = None
        self._market_data: Dict[str, Any] = {}
    
    async def handle(self, event: MarketDataFetchedEvent) -> None:
        """Handle market data events."""
        self._last_update = datetime.now()
        # Store market data from event
        self._market_data[str(event.pair)] = {
            'last': event.last_price,
            'bid': event.bid,
            'ask': event.ask,
            'volume': event.volume
        }
    
    def display_analysis(self, analysis: MarketAnalysisSummary) -> None:
        """Display market analysis summary.
        
        Args:
            analysis: Market analysis summary to display
        """
        print(f"\n{Colors.INFO}{'═' * 70}{Colors.RESET}")
        print(analysis.format_for_display())
        print(f"{Colors.INFO}{'═' * 70}{Colors.RESET}\n")
    
    def display_prices(self, market_data: Dict[str, Dict[str, Any]]) -> None:
        """Display current market prices.
        
        Args:
            market_data: Dictionary of pair -> price data
        """
        print(f"\n{Colors.INFO}[Market Prices]{Colors.RESET}")
        print(f"{'Pair':<12} {'Last':>12} {'Bid':>12} {'Ask':>12} {'Spread':>8} {'Volume':>15}")
        print("─" * 75)
        
        for pair, data in market_data.items():
            last = data.get('last', 0)
            bid = data.get('bid', 0)
            ask = data.get('ask', 0)
            spread = ask - bid if bid > 0 and ask > 0 else 0
            spread_pct = (spread / bid * 100) if bid > 0 else 0
            volume = data.get('volume', 0)
            
            print(
                f"{pair:<12} "
                f"${last:>11,.2f} "
                f"${bid:>11,.2f} "
                f"${ask:>11,.2f} "
                f"{spread_pct:>7.3f}% "
                f"{volume:>15,.2f}"
            )
    
    def display_ticker(self, pair: str, data: Dict[str, Any]) -> None:
        """Display ticker information for a single pair.
        
        Args:
            pair: Trading pair
            data: Market data for the pair
        """
        last = data.get('last', 0)
        change_24h = data.get('change_24h', 0)
        change_pct = data.get('change_24h_pct', 0)
        high_24h = data.get('high_24h', 0)
        low_24h = data.get('low_24h', 0)
        volume_24h = data.get('volume_24h', 0)
        
        change_color = Colors.SUCCESS if change_24h >= 0 else Colors.ERROR
        change_sign = "+" if change_24h >= 0 else ""
        
        print(
            f"{Colors.INFO}[{pair}]{Colors.RESET} "
            f"${last:,.2f} "
            f"{change_color}{change_sign}${abs(change_24h):,.2f} "
            f"({change_sign}{change_pct:.2f}%){Colors.RESET} | "
            f"24h: ${low_24h:,.2f} - ${high_24h:,.2f} | "
            f"Vol: {volume_24h:,.2f}"
        )
    
    def display_signals(self, signals: Dict[str, Dict[str, Any]]) -> None:
        """Display trading signals.
        
        Args:
            signals: Dictionary of pair -> signal data
        """
        print(f"\n{Colors.INFO}[Trading Signals]{Colors.RESET}")
        
        for pair, signal_data in signals.items():
            signal = signal_data.get('signal', 'HOLD')
            confidence = signal_data.get('confidence', 0)
            indicators = signal_data.get('indicators', {})
            
            # Signal color
            if signal == 'BUY':
                signal_color = Colors.SUCCESS
                signal_icon = "▲"
            elif signal == 'SELL':
                signal_color = Colors.ERROR
                signal_icon = "▼"
            else:
                signal_color = Colors.WARNING
                signal_icon = "━"
            
            print(
                f"{signal_color}{signal_icon} {pair}: {signal}{Colors.RESET} "
                f"(Confidence: {confidence:.1%}) | "
                f"RSI: {indicators.get('rsi', 'N/A')} | "
                f"MACD: {indicators.get('macd_signal', 'N/A')}"
            )
    
    def get_last_update(self) -> Optional[datetime]:
        """Get timestamp of last update."""
        return self._last_update