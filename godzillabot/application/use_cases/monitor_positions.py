"""Monitor positions use case."""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from datetime import datetime

from godzillabot.core.repositories import PositionRepository, MarketDataRepository
from godzillabot.core.value_objects import Price, TradingPair
from godzillabot.infrastructure.messaging.event_bus import AsyncEventBus
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class PositionAlert:
    """Alert for position monitoring."""
    alert_type: str  # STOP_LOSS_HIT, PROFIT_TARGET_REACHED, etc.
    asset: str
    message: str
    current_price: Price
    target_price: Price
    recommended_action: str  # CLOSE, MONITOR, etc.


@dataclass
class PositionMonitoringRequest:
    """Request to monitor positions."""
    check_stop_loss: bool = True
    check_take_profit: bool = True
    check_trailing_stop: bool = False


class MonitorPositionsUseCase:
    """Use case for monitoring open positions."""
    
    def __init__(
        self,
        position_repo: PositionRepository,
        market_data_repo: MarketDataRepository,
        event_bus: AsyncEventBus
    ):
        """Initialize use case.
        
        Args:
            position_repo: Position repository
            market_data_repo: Market data repository
            event_bus: Event bus for publishing events
        """
        self._position_repo = position_repo
        self._market_data_repo = market_data_repo
        self._event_bus = event_bus
        self._logger = StructuredLogger(__name__)
    
    async def execute(
        self,
        request: PositionMonitoringRequest
    ) -> List[PositionAlert]:
        """Monitor positions and generate alerts.
        
        Args:
            request: Monitoring parameters
            
        Returns:
            List of position alerts
        """
        alerts = []
        
        try:
            # Get all open positions
            positions = await self._position_repo.find_by_status('OPEN')
            
            for position in positions:
                # Get current market price
                pair = TradingPair(position.asset, 'USD')  # Assume USD pairs
                market_data = await self._market_data_repo.get_latest(pair)
                
                if not market_data:
                    self._logger.warning(
                        f"No market data for {pair}, skipping position monitoring"
                    )
                    continue
                
                # Update position with current price
                position.update_price(market_data.last)
                await self._position_repo.update(position)
                
                # Check stop loss
                if request.check_stop_loss and position.stop_loss:
                    if market_data.last.value <= position.stop_loss.value:
                        alerts.append(PositionAlert(
                            alert_type="STOP_LOSS_HIT",
                            asset=position.asset,
                            message=f"Stop loss hit for {position.asset}",
                            current_price=market_data.last,
                            target_price=position.stop_loss,
                            recommended_action="CLOSE"
                        ))
                
                # Check take profit
                if request.check_take_profit and position.take_profit:
                    if market_data.last.value >= position.take_profit.value:
                        alerts.append(PositionAlert(
                            alert_type="PROFIT_TARGET_REACHED",
                            asset=position.asset,
                            message=f"Take profit reached for {position.asset}",
                            current_price=market_data.last,
                            target_price=position.take_profit,
                            recommended_action="CLOSE"
                        ))
                
                # Check if approaching stop loss (warning)
                if position.stop_loss:
                    stop_distance = (market_data.last.value - position.stop_loss.value) / market_data.last.value
                    if stop_distance < 0.01:  # Within 1% of stop loss
                        alerts.append(PositionAlert(
                            alert_type="STOP_LOSS_APPROACHING",
                            asset=position.asset,
                            message=f"Price approaching stop loss for {position.asset}",
                            current_price=market_data.last,
                            target_price=position.stop_loss,
                            recommended_action="MONITOR"
                        ))
                
                # Log position status
                pnl_pct = position.unrealized_pnl_percentage.value if position.unrealized_pnl_percentage else 0
                self._logger.debug(
                    f"Position {position.asset}: Current=${market_data.last.value:.2f}, "
                    f"P&L={pnl_pct:.1f}%"
                )
            
            if alerts:
                self._logger.info(f"Generated {len(alerts)} position alerts")
            
            return alerts
            
        except Exception as e:
            self._logger.error(f"Error monitoring positions: {e}")
            raise