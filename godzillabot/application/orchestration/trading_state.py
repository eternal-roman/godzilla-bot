"""Trading state machine implementation."""

from enum import Enum
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict, Any

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.infrastructure.logging.dual_logging_adapter import DualLoggingAdapter


class TradingState(Enum):
    """Trading cycle states with clear descriptions."""
    IDLE = "IDLE"  # Ready for next trading cycle action
    FETCHING_MARKET_DATA = "FETCHING_MARKET_DATA"
    ANALYZING_MARKET = "ANALYZING_MARKET"
    EVALUATING_SIGNALS = "EVALUATING_SIGNALS"  # Evaluating Turtle Trading signals
    EVALUATING_DECISION = "EVALUATING_DECISION"
    EXECUTING_TRADE = "EXECUTING_TRADE"
    MONITORING_POSITIONS = "MONITORING_POSITIONS"
    ERROR = "ERROR"  # Recovering from error
    SHUTDOWN = "SHUTDOWN"


@dataclass
class StateTransition:
    """Represents a state transition."""
    from_state: TradingState
    to_state: TradingState
    timestamp: datetime
    reason: str
    metadata: Optional[Dict[str, Any]] = None


class TradingStateMachine:
    """Manages trading cycle state transitions."""
    
    # Valid state transitions
    VALID_TRANSITIONS = {
        TradingState.IDLE: [
            TradingState.FETCHING_MARKET_DATA,
            TradingState.MONITORING_POSITIONS,
            TradingState.SHUTDOWN
        ],
        TradingState.FETCHING_MARKET_DATA: [
            TradingState.ANALYZING_MARKET,
            TradingState.ERROR,
            TradingState.IDLE
        ],
        TradingState.ANALYZING_MARKET: [
            TradingState.EVALUATING_SIGNALS,
            TradingState.MONITORING_POSITIONS,
            TradingState.ERROR,
            TradingState.IDLE
        ],
        TradingState.EVALUATING_SIGNALS: [
            TradingState.EVALUATING_DECISION,
            TradingState.ERROR,
            TradingState.IDLE
        ],
        TradingState.EVALUATING_DECISION: [
            TradingState.EXECUTING_TRADE,
            TradingState.MONITORING_POSITIONS,
            TradingState.IDLE
        ],
        TradingState.EXECUTING_TRADE: [
            TradingState.MONITORING_POSITIONS,
            TradingState.ERROR,
            TradingState.IDLE
        ],
        TradingState.MONITORING_POSITIONS: [
            TradingState.IDLE,
            TradingState.EXECUTING_TRADE,
            TradingState.ERROR
        ],
        TradingState.ERROR: [
            TradingState.IDLE,
            TradingState.SHUTDOWN
        ],
        TradingState.SHUTDOWN: []  # Terminal state
    }
    
    def __init__(self, initial_state: TradingState = TradingState.IDLE, dual_logger: Optional[DualLoggingAdapter] = None):
        """Initialize state machine.
        
        Args:
            initial_state: Starting state
            dual_logger: Optional dual logging adapter for consistent formatting
        """
        self._current_state = initial_state
        self._state_history = []
        self._logger = StructuredLogger(__name__)
        self._dual_logger = dual_logger
        
        # Record initial state
        self._state_history.append(
            StateTransition(
                from_state=initial_state,
                to_state=initial_state,
                timestamp=datetime.now(),
                reason="Initialization"
            )
        )
    
    @property
    def current_state(self) -> TradingState:
        """Get current state."""
        return self._current_state
    
    @property
    def state_history(self) -> list[StateTransition]:
        """Get state transition history."""
        return self._state_history.copy()
    
    def can_transition_to(self, target_state: TradingState) -> bool:
        """Check if transition to target state is valid.
        
        Args:
            target_state: State to transition to
            
        Returns:
            True if transition is valid
        """
        valid_targets = self.VALID_TRANSITIONS.get(self._current_state, [])
        return target_state in valid_targets
    
    def transition_to(
        self,
        target_state: TradingState,
        reason: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Transition to a new state.
        
        Args:
            target_state: State to transition to
            reason: Reason for transition
            metadata: Optional transition metadata
            
        Returns:
            True if transition was successful
        """
        if not self.can_transition_to(target_state):
            self._logger.warning(
                f"Invalid state transition attempted: {self._current_state.value} -> {target_state.value}",
                from_state=self._current_state.value,
                to_state=target_state.value,
                reason=reason
            )
            return False
        
        # Record transition
        transition = StateTransition(
            from_state=self._current_state,
            to_state=target_state,
            timestamp=datetime.now(),
            reason=reason,
            metadata=metadata
        )
        
        self._state_history.append(transition)
        self._current_state = target_state
        
        # More descriptive state transition logging
        state_descriptions = {
            TradingState.IDLE: "Ready for next trading action",
            TradingState.FETCHING_MARKET_DATA: "Getting live market prices",
            TradingState.ANALYZING_MARKET: "Analyzing market conditions",
            TradingState.EVALUATING_SIGNALS: "Evaluating Turtle Trading signals",
            TradingState.EVALUATING_DECISION: "Evaluating trading decision",
            TradingState.EXECUTING_TRADE: "Executing trading order",
            TradingState.MONITORING_POSITIONS: "Monitoring open positions",
            TradingState.ERROR: "Recovering from error",
            TradingState.SHUTDOWN: "Shutting down"
        }
        
        from_desc = state_descriptions.get(transition.from_state, transition.from_state.value)
        to_desc = state_descriptions.get(transition.to_state, transition.to_state.value)
        
        # Use dual logger for consistent formatting if available
        if self._dual_logger:
            self._dual_logger.log_workflow_transition(
                from_state=transition.from_state.value,
                to_state=transition.to_state.value,
                reason=reason
            )
        else:
            # Fallback to structured logger
            self._logger.info(
                f"[Workflow] {transition.from_state.value} → {transition.to_state.value} | {to_desc}",
                from_state=transition.from_state.value,
                to_state=transition.to_state.value,
                reason=reason
            )
        
        return True
    
    def reset(self) -> None:
        """Reset state machine to idle."""
        self.transition_to(
            TradingState.IDLE,
            reason="State machine reset"
        )
    
    def is_terminal(self) -> bool:
        """Check if in terminal state."""
        return self._current_state == TradingState.SHUTDOWN
    
    def get_allowed_transitions(self) -> list[TradingState]:
        """Get list of allowed transitions from current state."""
        return self.VALID_TRANSITIONS.get(self._current_state, [])