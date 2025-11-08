"""Candidate discovery service for evaluating alternative trading pairs.

This service maintains a prioritized list of trading candidates and evaluates them
only when current trading pairs don't meet profit/entry criteria. Designed for
scalability with rate limiting, caching, and efficient batch evaluation.
"""

from dataclasses import dataclass
from typing import List, Dict, Optional, Set
from datetime import datetime, timedelta
from enum import Enum

from godzillabot.core.value_objects import TradingPair
from godzillabot.infrastructure.logging import StructuredLogger


class CandidatePriority(Enum):
    """Priority levels for trading candidates."""
    HIGH = "HIGH"  # Major pairs (BTC, ETH, etc.)
    MEDIUM = "MEDIUM"  # Established altcoins
    LOW = "LOW"  # Smaller cap or less liquid pairs


@dataclass
class TradingCandidate:
    """Represents a trading candidate pair."""
    pair: TradingPair
    priority: CandidatePriority
    last_evaluated: Optional[datetime] = None
    evaluation_score: Optional[float] = None
    has_signal: bool = False
    signal_confidence: float = 0.0
    
    def __str__(self) -> str:
        return f"{self.pair.base}/{self.pair.quote}"


class CandidateDiscoveryService:
    """Service for discovering and evaluating trading candidates.
    
    Architecture:
    - Maintains prioritized candidate pool
    - Only evaluates when current pairs lack signals
    - Respects API rate limits with batch processing
    - Caches evaluation results to minimize API calls
    - Scales efficiently with configurable pool size
    """
    
    # Curated candidate pool - prioritized by liquidity and market cap
    # Format: (base, quote, priority)
    DEFAULT_CANDIDATE_POOL = [
        # High priority - Major pairs
        ("BTC", "USD", CandidatePriority.HIGH),
        ("ETH", "USD", CandidatePriority.HIGH),
        ("SOL", "USD", CandidatePriority.HIGH),
        ("DOT", "USD", CandidatePriority.HIGH),
        ("LINK", "USD", CandidatePriority.HIGH),
        
        # Medium priority - Established altcoins
        ("AVAX", "USD", CandidatePriority.MEDIUM),
        ("MATIC", "USD", CandidatePriority.MEDIUM),
        ("ATOM", "USD", CandidatePriority.MEDIUM),
        ("ALGO", "USD", CandidatePriority.MEDIUM),
        ("XRP", "USD", CandidatePriority.MEDIUM),
        ("LTC", "USD", CandidatePriority.MEDIUM),
        ("BCH", "USD", CandidatePriority.MEDIUM),
        ("ETC", "USD", CandidatePriority.MEDIUM),
        
        # Lower priority - Smaller cap
        ("DOGE", "USD", CandidatePriority.LOW),
        ("SHIB", "USD", CandidatePriority.LOW),
        ("UNI", "USD", CandidatePriority.LOW),
        ("AAVE", "USD", CandidatePriority.LOW),
    ]
    
    def __init__(
        self,
        max_candidates_per_evaluation: int = 10,
        evaluation_cache_minutes: int = 60,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize candidate discovery service.
        
        Args:
            max_candidates_per_evaluation: Max candidates to evaluate per cycle
            evaluation_cache_minutes: Cache evaluation results for this many minutes
            logger: Optional logger
        """
        self._max_candidates = max_candidates_per_evaluation
        self._cache_duration = timedelta(minutes=evaluation_cache_minutes)
        self._logger = logger or StructuredLogger(__name__)
        
        # Initialize candidate pool
        self._candidates: List[TradingCandidate] = []
        self._evaluation_cache: Dict[str, Dict] = {}  # pair_symbol -> evaluation data
        
        # Build candidate list from pool
        self._initialize_candidates()
    
    def _initialize_candidates(self) -> None:
        """Initialize candidate pool from default list."""
        for base, quote, priority in self.DEFAULT_CANDIDATE_POOL:
            pair = TradingPair(base, quote)
            candidate = TradingCandidate(
                pair=pair,
                priority=priority
            )
            self._candidates.append(candidate)
        
        self._logger.info(
            f"[Candidate Discovery] Initialized {len(self._candidates)} candidates "
            f"(High: {sum(1 for c in self._candidates if c.priority == CandidatePriority.HIGH)}, "
            f"Medium: {sum(1 for c in self._candidates if c.priority == CandidatePriority.MEDIUM)}, "
            f"Low: {sum(1 for c in self._candidates if c.priority == CandidatePriority.LOW)})"
        )
    
    def get_candidates_for_evaluation(
        self,
        exclude_pairs: Optional[Set[str]] = None,
        priority_filter: Optional[CandidatePriority] = None
    ) -> List[TradingCandidate]:
        """Get candidates ready for evaluation.
        
        Args:
            exclude_pairs: Set of pair symbols to exclude (e.g., current trading pairs)
            priority_filter: Only return candidates of this priority or higher
            
        Returns:
            List of candidates ready for evaluation, prioritized
        """
        exclude = exclude_pairs or set()
        
        # Filter candidates
        candidates = []
        for candidate in self._candidates:
            pair_str = str(candidate)
            
            # Skip excluded pairs
            if pair_str in exclude:
                continue
            
            # Apply priority filter
            if priority_filter:
                priority_order = {
                    CandidatePriority.HIGH: 3,
                    CandidatePriority.MEDIUM: 2,
                    CandidatePriority.LOW: 1
                }
                if priority_order.get(candidate.priority, 0) < priority_order.get(priority_filter, 0):
                    continue
            
            # Check cache expiration
            if candidate.last_evaluated:
                cache_age = datetime.now() - candidate.last_evaluated
                if cache_age < self._cache_duration:
                    # Use cached result
                    continue
            
            candidates.append(candidate)
        
        # Sort by priority (HIGH first), then by last evaluated (oldest first)
        candidates.sort(
            key=lambda c: (
                c.priority.value != CandidatePriority.HIGH.value,
                c.last_evaluated or datetime.min
            )
        )
        
        # Limit to max candidates
        return candidates[:self._max_candidates]
    
    def update_candidate_evaluation(
        self,
        pair: TradingPair,
        has_signal: bool,
        confidence: float,
        evaluation_score: Optional[float] = None
    ) -> None:
        """Update candidate evaluation results.
        
        Args:
            pair: Trading pair that was evaluated
            has_signal: Whether pair has a valid trading signal
            confidence: Signal confidence (0.0-1.0)
            evaluation_score: Optional overall evaluation score
        """
        pair_str = str(pair)
        
        # Find candidate
        candidate = None
        for c in self._candidates:
            if str(c.pair) == pair_str:
                candidate = c
                break
        
        if candidate:
            candidate.last_evaluated = datetime.now()
            candidate.has_signal = has_signal
            candidate.signal_confidence = confidence
            candidate.evaluation_score = evaluation_score
            
            # Update cache
            self._evaluation_cache[pair_str] = {
                'has_signal': has_signal,
                'confidence': confidence,
                'score': evaluation_score,
                'timestamp': datetime.now()
            }
            
            self._logger.debug(
                f"[Candidate Discovery] Updated evaluation for {pair_str}: "
                f"signal={has_signal}, confidence={confidence:.1%}"
            )
        else:
            self._logger.warning(f"[Candidate Discovery] Candidate {pair_str} not found in pool")
    
    def get_top_candidates(
        self,
        exclude_pairs: Optional[Set[str]] = None,
        min_confidence: float = 0.7,
        limit: int = 5
    ) -> List[TradingCandidate]:
        """Get top candidates with signals above confidence threshold.
        
        Args:
            exclude_pairs: Set of pair symbols to exclude
            min_confidence: Minimum confidence threshold
            limit: Maximum number of candidates to return
            
        Returns:
            List of top candidates sorted by confidence
        """
        exclude = exclude_pairs or set()
        
        # Filter candidates with signals above threshold
        candidates_with_signals = [
            c for c in self._candidates
            if c.has_signal
            and c.signal_confidence >= min_confidence
            and str(c.pair) not in exclude
        ]
        
        # Sort by confidence (highest first)
        candidates_with_signals.sort(
            key=lambda c: c.signal_confidence,
            reverse=True
        )
        
        return candidates_with_signals[:limit]
    
    def get_candidate_count(self) -> int:
        """Get total number of candidates in pool."""
        return len(self._candidates)
    
    def get_evaluation_stats(self) -> Dict[str, int]:
        """Get statistics about candidate evaluations."""
        evaluated = sum(1 for c in self._candidates if c.last_evaluated is not None)
        with_signals = sum(1 for c in self._candidates if c.has_signal)
        
        return {
            'total_candidates': len(self._candidates),
            'evaluated': evaluated,
            'with_signals': with_signals,
            'high_priority': sum(1 for c in self._candidates if c.priority == CandidatePriority.HIGH),
            'medium_priority': sum(1 for c in self._candidates if c.priority == CandidatePriority.MEDIUM),
            'low_priority': sum(1 for c in self._candidates if c.priority == CandidatePriority.LOW)
        }

