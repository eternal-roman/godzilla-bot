"""Mock AI adapter for testing and backtesting."""

from typing import Dict, Any, Optional
import random

from godzillabot.core.value_objects import Quantity
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class MockAIAdapter:
    """Mock AI adapter for backtesting."""
    
    def __init__(self):
        """Initialize mock AI adapter."""
        self._logger = StructuredLogger(__name__)
        self._decision_count = 0
        
        self._logger.info(
            f"{Colors.INFO}[Mock AI]{Colors.RESET} Initialized (Mock Mode)"
        )
    
    async def get_trading_decision(
        self,
        market_analysis: Dict[str, Any],
        portfolio_status: Any,
        trading_history: Optional[Any] = None
    ) -> Dict[str, Any]:
        """Get mock trading decision.
        
        Args:
            market_analysis: Market analysis results
            portfolio_status: Current portfolio status
            trading_history: Optional trading history
            
        Returns:
            Trading decision
        """
        self._decision_count += 1
        
        # Simple mock logic based on market conditions
        decisions = []
        
        for pair, analysis in market_analysis.items():
            # Base decision on market condition and signals
            try:
                # Handle both enum and string signal formats
                if hasattr(analysis, 'signal'):
                    if hasattr(analysis.signal, 'value'):
                        signal = analysis.signal.value
                    else:
                        signal = str(analysis.signal)
                    confidence = float(analysis.confidence)
                else:
                    # Fallback to conservative values
                    signal = 'HOLD'
                    confidence = 0.0
                
                # Add some randomness for realistic backtesting
                confidence_adjustment = random.uniform(-0.1, 0.1)
                adjusted_confidence = max(0.0, min(1.0, confidence + confidence_adjustment))
                
                # Determine action
                if signal == 'BUY' and adjusted_confidence > 0.7:
                    action = 'BUY'
                elif signal == 'SELL' and adjusted_confidence > 0.7:
                    action = 'SELL'
                else:
                    action = 'HOLD'
            except Exception as e:
                self._logger.warning(f"Error processing analysis for {pair}: {e}")
                action = 'HOLD'
                adjusted_confidence = 0.0
            
            # Calculate position size (conservative)
            if action != 'HOLD':
                # Use 10% of available capital
                try:
                    available = float(portfolio_status.cash_balance.amount)
                    position_value = available * 0.1
                    
                    # Convert to quantity based on current price
                    if hasattr(analysis, 'suggested_entry') and analysis.suggested_entry:
                        price = float(analysis.suggested_entry.value)
                        quantity = position_value / price
                    else:
                        quantity = 0.01  # Default small amount
                except Exception:
                    quantity = 0.01  # Safe fallback
            else:
                quantity = 0
                
                decision = {
                    'action': action,
                    'pair': str(pair),
                    'confidence': adjusted_confidence,
                    'reasoning': f"Mock decision based on {signal} signal",
                    'risk_assessment': 'medium'
                }
                
                if quantity > 0:
                    decision['quantity'] = Quantity(quantity)
                
                decisions.append(decision)
        
        # Return the highest confidence decision
        if decisions:
            best_decision = max(decisions, key=lambda d: d['confidence'])
            
            self._logger.info(
                f"{Colors.INFO}[Mock AI]{Colors.RESET} Decision #{self._decision_count}: "
                f"{best_decision['action']} {best_decision.get('pair', '')} "
                f"(Confidence: {best_decision['confidence']:.1%})"
            )
            
            return best_decision
        
        # Default to HOLD
        self._logger.info(
            f"{Colors.INFO}[Mock AI]{Colors.RESET} Decision #{self._decision_count}: HOLD "
            "(No confident signals)"
        )
        
        return {
            'action': 'HOLD',
            'confidence': 0.0,
            'reasoning': 'No confident trading signals',
            'risk_assessment': 'low'
        }