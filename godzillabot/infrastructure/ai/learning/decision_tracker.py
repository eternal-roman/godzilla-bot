"""AI decision tracking and correlation system for learning and adaptation."""

import hashlib
import time
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timedelta
from decimal import Decimal
from dataclasses import dataclass, field
from enum import Enum

from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.core.value_objects import TradingPair, Price, Money


class DecisionOutcome(Enum):
    """Outcome classification for AI decisions."""
    PENDING = "pending"
    SUCCESSFUL = "successful"  
    FAILED = "failed"
    PARTIAL = "partial"
    CANCELLED = "cancelled"


@dataclass
class AIDecisionRecord:
    """Record of an AI decision with context."""
    decision_id: str
    timestamp: datetime
    query_hash: str
    decision: Dict[str, Any]
    market_context: Dict[str, Any]
    portfolio_context: Dict[str, Any]
    confidence: float
    reasoning: str
    model_used: str
    
    # Correlation tracking
    correlated_trades: List[str] = field(default_factory=list)
    outcome: DecisionOutcome = DecisionOutcome.PENDING
    outcome_timestamp: Optional[datetime] = None
    
    # Performance metrics
    accuracy_score: Optional[float] = None
    profit_impact: Optional[Decimal] = None
    execution_delay: Optional[float] = None  # Time from decision to trade


@dataclass 
class TradeCorrelation:
    """Correlation between AI decision and trade execution."""
    decision_id: str
    trade_id: str
    correlation_timestamp: datetime
    trade_result: Dict[str, Any]
    profit_loss: Optional[Decimal] = None
    execution_quality: Optional[float] = None  # 0.0 to 1.0
    
    def calculate_correlation_strength(self) -> float:
        """Calculate correlation strength between decision and outcome."""
        # Base correlation is 1.0 for successful execution
        base_correlation = 1.0 if self.profit_loss and self.profit_loss > 0 else 0.0
        
        # Adjust for execution quality
        if self.execution_quality:
            base_correlation *= self.execution_quality
        
        return base_correlation


class AIDecisionTracker:
    """Tracks AI decisions and correlates them with trade outcomes."""
    
    def __init__(
        self,
        learning_enabled: bool = True,
        max_decision_history: int = 1000,
        correlation_window_hours: int = 24,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize decision tracker.
        
        Args:
            learning_enabled: Whether to enable learning features
            max_decision_history: Maximum decisions to keep in memory
            correlation_window_hours: Time window for correlating decisions with trades
            logger: Optional logger
        """
        self._learning_enabled = learning_enabled
        self._max_history = max_decision_history
        self._correlation_window = timedelta(hours=correlation_window_hours)
        self._logger = logger or StructuredLogger(__name__)
        
        # Decision storage
        self._decisions: Dict[str, AIDecisionRecord] = {}
        self._correlations: Dict[str, TradeCorrelation] = {}
        self._decision_queue: List[str] = []  # FIFO queue for memory management
        
        # Learning metrics
        self._confidence_calibration: Dict[str, List[float]] = {}
        self._model_performance: Dict[str, Dict[str, Any]] = {}
        
        self._logger.info(
            f"AI Decision Tracker initialized: "
            f"Learning {'enabled' if learning_enabled else 'disabled'}, "
            f"History limit: {max_decision_history}, "
            f"Correlation window: {correlation_window_hours}h"
        )
    
    def log_decision(
        self,
        query: str,
        decision: Dict[str, Any],
        market_context: Dict[str, Any],
        portfolio_context: Dict[str, Any],
        model_used: str = "grok-4-fast-reasoning"
    ) -> str:
        """Log an AI decision for future correlation.
        
        Args:
            query: The query/prompt sent to AI
            decision: AI decision response
            market_context: Market conditions at decision time
            portfolio_context: Portfolio status at decision time
            model_used: AI model used for decision
            
        Returns:
            Unique decision ID for later correlation
        """
        # Generate unique decision ID
        decision_id = self._generate_decision_id(query, decision)
        
        # Create query hash for pattern analysis
        query_hash = hashlib.sha256(query.encode()).hexdigest()[:16]
        
        # Create decision record
        record = AIDecisionRecord(
            decision_id=decision_id,
            timestamp=datetime.now(),
            query_hash=query_hash,
            decision=decision.copy(),
            market_context=market_context.copy(),
            portfolio_context=portfolio_context.copy(),
            confidence=decision.get('confidence', 0.0),
            reasoning=decision.get('reasoning', ''),
            model_used=model_used
        )
        
        # Store decision
        self._decisions[decision_id] = record
        self._decision_queue.append(decision_id)
        
        # Manage memory
        self._cleanup_old_decisions()
        
        # Log for analysis
        if self._learning_enabled:
            self._logger.info(
                f"AI Decision logged: {decision_id[:8]} | "
                f"Action: {decision.get('action', 'HOLD')} | "
                f"Confidence: {decision.get('confidence', 0):.1%}",
                decision_id=decision_id,
                action=decision.get('action'),
                confidence=decision.get('confidence'),
                model=model_used
            )
        
        return decision_id
    
    def correlate_trade(
        self,
        decision_id: str,
        trade_result: Dict[str, Any],
        profit_loss: Optional[Decimal] = None
    ) -> str:
        """Correlate a trade execution with an AI decision.
        
        Args:
            decision_id: ID of the AI decision
            trade_result: Trade execution result
            profit_loss: Profit/loss from the trade
            
        Returns:
            Correlation ID for tracking
        """
        # Generate correlation ID
        correlation_id = hashlib.sha256(
            f"{decision_id}:{time.time()}".encode()
        ).hexdigest()[:16]
        
        # Create correlation record
        correlation = TradeCorrelation(
            decision_id=decision_id,
            trade_id=trade_result.get('trade_id', 'unknown'),
            correlation_timestamp=datetime.now(),
            trade_result=trade_result.copy(),
            profit_loss=profit_loss,
            execution_quality=self._calculate_execution_quality(trade_result)
        )
        
        # Store correlation
        self._correlations[correlation_id] = correlation
        
        # Update decision record
        if decision_id in self._decisions:
            decision_record = self._decisions[decision_id]
            decision_record.correlated_trades.append(correlation_id)
            
            # Update outcome based on trade result
            if trade_result.get('success', False):
                if profit_loss and profit_loss > 0:
                    decision_record.outcome = DecisionOutcome.SUCCESSFUL
                elif profit_loss and profit_loss < 0:
                    decision_record.outcome = DecisionOutcome.FAILED
                else:
                    decision_record.outcome = DecisionOutcome.PARTIAL
            else:
                decision_record.outcome = DecisionOutcome.FAILED
            
            decision_record.outcome_timestamp = datetime.now()
            decision_record.profit_impact = profit_loss
            
            # Calculate execution delay
            if 'executed_at' in trade_result:
                try:
                    executed_at = datetime.fromisoformat(trade_result['executed_at'])
                    delay = (executed_at - decision_record.timestamp).total_seconds()
                    decision_record.execution_delay = delay
                except:
                    pass
        
        # Log correlation for analysis
        if self._learning_enabled:
            outcome_status = "✓" if profit_loss and profit_loss > 0 else "✗"
            self._logger.info(
                f"Trade correlated: {decision_id[:8]} → {correlation_id[:8]} | "
                f"P&L: ${profit_loss or 0:+.2f} {outcome_status}",
                decision_id=decision_id,
                correlation_id=correlation_id,
                profit_loss=float(profit_loss) if profit_loss else 0.0,
                trade_success=profit_loss and profit_loss > 0
            )
        
        return correlation_id
    
    def analyze_decision_patterns(
        self,
        lookback_days: int = 30,
        min_decisions: int = 10
    ) -> Dict[str, Any]:
        """Analyze patterns in AI decisions and outcomes.
        
        Args:
            lookback_days: Days to look back for analysis
            min_decisions: Minimum decisions needed for analysis
            
        Returns:
            Pattern analysis results
        """
        if not self._learning_enabled:
            return {'learning_disabled': True}
        
        # Get recent decisions
        cutoff_date = datetime.now() - timedelta(days=lookback_days)
        recent_decisions = [
            record for record in self._decisions.values()
            if record.timestamp >= cutoff_date and record.outcome != DecisionOutcome.PENDING
        ]
        
        if len(recent_decisions) < min_decisions:
            return {
                'insufficient_data': True,
                'decision_count': len(recent_decisions),
                'required_minimum': min_decisions
            }
        
        # Confidence calibration analysis
        confidence_analysis = self._analyze_confidence_calibration(recent_decisions)
        
        # Action success rates
        action_analysis = self._analyze_action_success_rates(recent_decisions)
        
        # Market condition correlation
        market_analysis = self._analyze_market_condition_patterns(recent_decisions)
        
        # Model performance comparison
        model_analysis = self._analyze_model_performance(recent_decisions)
        
        return {
            'analysis_period_days': lookback_days,
            'total_decisions': len(recent_decisions),
            'confidence_calibration': confidence_analysis,
            'action_success_rates': action_analysis,
            'market_condition_patterns': market_analysis,
            'model_performance': model_analysis,
            'recommendations': self._generate_learning_recommendations(
                confidence_analysis, action_analysis, market_analysis
            )
        }
    
    def get_adaptive_confidence_threshold(
        self,
        base_threshold: float = 0.7,
        lookback_decisions: int = 50
    ) -> float:
        """Calculate adaptive confidence threshold based on recent performance.
        
        Args:
            base_threshold: Base confidence threshold
            lookback_decisions: Number of recent decisions to analyze
            
        Returns:
            Adjusted confidence threshold
        """
        if not self._learning_enabled:
            return base_threshold
        
        # Get recent successful decisions
        recent_decisions = list(self._decisions.values())[-lookback_decisions:]
        successful_decisions = [
            d for d in recent_decisions 
            if d.outcome == DecisionOutcome.SUCCESSFUL and d.profit_impact and d.profit_impact > 0
        ]
        
        if len(recent_decisions) < 10:  # Not enough data
            return base_threshold
        
        success_rate = len(successful_decisions) / len(recent_decisions)
        
        # Adjust threshold based on recent performance
        if success_rate > 0.8:  # Excellent performance
            adjusted_threshold = base_threshold * 0.9  # Lower threshold (more aggressive)
        elif success_rate > 0.6:  # Good performance
            adjusted_threshold = base_threshold * 0.95
        elif success_rate < 0.4:  # Poor performance
            adjusted_threshold = base_threshold * 1.2  # Higher threshold (more conservative)
        elif success_rate < 0.5:  # Below average
            adjusted_threshold = base_threshold * 1.1
        else:
            adjusted_threshold = base_threshold
        
        # Ensure reasonable bounds
        return max(0.5, min(0.95, adjusted_threshold))
    
    def _generate_decision_id(self, query: str, decision: Dict[str, Any]) -> str:
        """Generate unique decision ID."""
        timestamp = int(time.time() * 1000)  # Millisecond precision
        content = f"{query}:{decision.get('action', 'HOLD')}:{timestamp}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]
    
    def _calculate_execution_quality(self, trade_result: Dict[str, Any]) -> float:
        """Calculate execution quality score."""
        quality_score = 1.0
        
        # Reduce score for execution failures
        if not trade_result.get('success', False):
            quality_score *= 0.1
        
        # Adjust for slippage if available
        if 'slippage' in trade_result:
            slippage = abs(trade_result['slippage'])
            if slippage > 0.001:  # More than 0.1% slippage
                quality_score *= (1.0 - min(slippage, 0.5))  # Cap penalty at 50%
        
        # Adjust for execution time if available
        if 'execution_time_ms' in trade_result:
            exec_time = trade_result['execution_time_ms']
            if exec_time > 5000:  # More than 5 seconds
                quality_score *= 0.9
            elif exec_time > 10000:  # More than 10 seconds
                quality_score *= 0.8
        
        return max(0.0, min(1.0, quality_score))
    
    def _analyze_confidence_calibration(self, decisions: List[AIDecisionRecord]) -> Dict[str, Any]:
        """Analyze how well AI confidence predicts actual success."""
        confidence_buckets = {
            'very_high': {'range': (0.9, 1.0), 'decisions': [], 'success_rate': 0.0},
            'high': {'range': (0.8, 0.9), 'decisions': [], 'success_rate': 0.0},
            'medium': {'range': (0.7, 0.8), 'decisions': [], 'success_rate': 0.0},
            'low': {'range': (0.6, 0.7), 'decisions': [], 'success_rate': 0.0},
            'very_low': {'range': (0.0, 0.6), 'decisions': [], 'success_rate': 0.0}
        }
        
        # Categorize decisions by confidence
        for decision in decisions:
            confidence = decision.confidence
            for bucket_name, bucket_data in confidence_buckets.items():
                min_conf, max_conf = bucket_data['range']
                if min_conf <= confidence < max_conf:
                    bucket_data['decisions'].append(decision)
                    break
        
        # Calculate success rates for each bucket
        for bucket_name, bucket_data in confidence_buckets.items():
            bucket_decisions = bucket_data['decisions']
            if bucket_decisions:
                successful = sum(
                    1 for d in bucket_decisions 
                    if d.outcome == DecisionOutcome.SUCCESSFUL
                )
                bucket_data['success_rate'] = successful / len(bucket_decisions)
                bucket_data['count'] = len(bucket_decisions)
            else:
                bucket_data['count'] = 0
        
        return confidence_buckets
    
    def _analyze_action_success_rates(self, decisions: List[AIDecisionRecord]) -> Dict[str, Any]:
        """Analyze success rates by action type."""
        action_stats = {}
        
        for decision in decisions:
            action = decision.decision.get('action', 'HOLD')
            
            if action not in action_stats:
                action_stats[action] = {
                    'total': 0,
                    'successful': 0,
                    'failed': 0,
                    'avg_confidence': 0.0,
                    'avg_profit': 0.0,
                    'success_rate': 0.0
                }
            
            stats = action_stats[action]
            stats['total'] += 1
            
            if decision.outcome == DecisionOutcome.SUCCESSFUL:
                stats['successful'] += 1
            elif decision.outcome == DecisionOutcome.FAILED:
                stats['failed'] += 1
            
            # Update averages
            stats['avg_confidence'] = (
                (stats['avg_confidence'] * (stats['total'] - 1) + decision.confidence) / stats['total']
            )
            
            if decision.profit_impact:
                current_avg = stats['avg_profit']
                stats['avg_profit'] = (
                    (current_avg * (stats['total'] - 1) + float(decision.profit_impact)) / stats['total']
                )
        
        # Calculate final success rates
        for action, stats in action_stats.items():
            if stats['total'] > 0:
                stats['success_rate'] = stats['successful'] / stats['total']
        
        return action_stats
    
    def _analyze_market_condition_patterns(self, decisions: List[AIDecisionRecord]) -> Dict[str, Any]:
        """Analyze decision success patterns by market conditions."""
        condition_patterns = {}
        
        for decision in decisions:
            market_context = decision.market_context
            
            # Extract market condition indicators
            volatility = market_context.get('avg_volatility', 0.0)
            trend = market_context.get('overall_trend', 'unknown')
            
            # Categorize volatility
            vol_category = 'high' if volatility > 0.05 else 'medium' if volatility > 0.02 else 'low'
            
            # Create pattern key
            pattern_key = f"{trend}_{vol_category}_volatility"
            
            if pattern_key not in condition_patterns:
                condition_patterns[pattern_key] = {
                    'total_decisions': 0,
                    'successful_decisions': 0,
                    'avg_confidence': 0.0,
                    'avg_profit': 0.0,
                    'success_rate': 0.0
                }
            
            pattern = condition_patterns[pattern_key]
            pattern['total_decisions'] += 1
            
            if decision.outcome == DecisionOutcome.SUCCESSFUL:
                pattern['successful_decisions'] += 1
            
            # Update averages
            total = pattern['total_decisions']
            pattern['avg_confidence'] = (
                (pattern['avg_confidence'] * (total - 1) + decision.confidence) / total
            )
            
            if decision.profit_impact:
                pattern['avg_profit'] = (
                    (pattern['avg_profit'] * (total - 1) + float(decision.profit_impact)) / total
                )
        
        # Calculate success rates
        for pattern_key, pattern in condition_patterns.items():
            if pattern['total_decisions'] > 0:
                pattern['success_rate'] = pattern['successful_decisions'] / pattern['total_decisions']
        
        return condition_patterns
    
    def _analyze_model_performance(self, decisions: List[AIDecisionRecord]) -> Dict[str, Any]:
        """Analyze performance by AI model."""
        model_stats = {}
        
        for decision in decisions:
            model = decision.model_used
            
            if model not in model_stats:
                model_stats[model] = {
                    'total_decisions': 0,
                    'successful': 0,
                    'avg_confidence': 0.0,
                    'avg_execution_delay': 0.0,
                    'total_profit': 0.0,
                    'success_rate': 0.0
                }
            
            stats = model_stats[model]
            stats['total_decisions'] += 1
            
            if decision.outcome == DecisionOutcome.SUCCESSFUL:
                stats['successful'] += 1
            
            # Update averages
            total = stats['total_decisions']
            stats['avg_confidence'] = (
                (stats['avg_confidence'] * (total - 1) + decision.confidence) / total
            )
            
            if decision.execution_delay:
                stats['avg_execution_delay'] = (
                    (stats['avg_execution_delay'] * (total - 1) + decision.execution_delay) / total
                )
            
            if decision.profit_impact:
                stats['total_profit'] += float(decision.profit_impact)
        
        # Calculate success rates
        for model, stats in model_stats.items():
            if stats['total_decisions'] > 0:
                stats['success_rate'] = stats['successful'] / stats['total_decisions']
        
        return model_stats
    
    def _generate_learning_recommendations(
        self,
        confidence_analysis: Dict[str, Any],
        action_analysis: Dict[str, Any],
        market_analysis: Dict[str, Any]
    ) -> List[str]:
        """Generate learning-based recommendations."""
        recommendations = []
        
        # Confidence threshold recommendations
        high_conf_success = confidence_analysis.get('high', {}).get('success_rate', 0.0)
        medium_conf_success = confidence_analysis.get('medium', {}).get('success_rate', 0.0)
        
        if high_conf_success > 0.8:
            recommendations.append("High confidence decisions performing well - consider lowering threshold")
        elif medium_conf_success < 0.5:
            recommendations.append("Medium confidence decisions underperforming - consider raising threshold")
        
        # Action-specific recommendations
        for action, stats in action_analysis.items():
            if stats['total'] >= 5:  # Enough data
                if stats['success_rate'] < 0.4:
                    recommendations.append(f"{action} decisions have low success rate ({stats['success_rate']:.1%}) - review strategy")
                elif stats['success_rate'] > 0.8:
                    recommendations.append(f"{action} decisions performing excellently ({stats['success_rate']:.1%})")
        
        # Market condition recommendations
        best_conditions = []
        worst_conditions = []
        
        for condition, stats in market_analysis.items():
            if stats['total_decisions'] >= 3:
                if stats['success_rate'] > 0.8:
                    best_conditions.append(condition)
                elif stats['success_rate'] < 0.3:
                    worst_conditions.append(condition)
        
        if best_conditions:
            recommendations.append(f"Best performing conditions: {', '.join(best_conditions)}")
        if worst_conditions:
            recommendations.append(f"Avoid trading in: {', '.join(worst_conditions)}")
        
        return recommendations
    
    def _cleanup_old_decisions(self) -> None:
        """Clean up old decisions to manage memory."""
        while len(self._decision_queue) > self._max_history:
            old_decision_id = self._decision_queue.pop(0)
            
            # Remove from main storage
            if old_decision_id in self._decisions:
                del self._decisions[old_decision_id]
            
            # Remove associated correlations
            correlations_to_remove = [
                corr_id for corr_id, corr in self._correlations.items()
                if corr.decision_id == old_decision_id
            ]
            
            for corr_id in correlations_to_remove:
                del self._correlations[corr_id]
    
    def get_recent_performance_summary(self, days: int = 7) -> Dict[str, Any]:
        """Get recent performance summary for dashboard."""
        cutoff_date = datetime.now() - timedelta(days=days)
        recent_decisions = [
            record for record in self._decisions.values()
            if record.timestamp >= cutoff_date
        ]
        
        if not recent_decisions:
            return {'no_recent_decisions': True}
        
        # Calculate metrics
        total_decisions = len(recent_decisions)
        completed_decisions = [d for d in recent_decisions if d.outcome != DecisionOutcome.PENDING]
        successful_decisions = [d for d in completed_decisions if d.outcome == DecisionOutcome.SUCCESSFUL]
        
        total_profit = sum(
            float(d.profit_impact) for d in completed_decisions 
            if d.profit_impact
        )
        
        avg_confidence = sum(d.confidence for d in recent_decisions) / len(recent_decisions)
        
        return {
            'period_days': days,
            'total_decisions': total_decisions,
            'completed_decisions': len(completed_decisions),
            'successful_decisions': len(successful_decisions),
            'success_rate': len(successful_decisions) / len(completed_decisions) if completed_decisions else 0.0,
            'total_profit': total_profit,
            'avg_confidence': avg_confidence,
            'learning_status': 'active' if self._learning_enabled else 'disabled'
        }
