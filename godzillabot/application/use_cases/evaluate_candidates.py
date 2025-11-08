"""Use case for evaluating trading candidates efficiently.

Evaluates alternative trading pairs when current pairs don't meet criteria.
Designed for scalability with batch processing and rate limiting.
"""

from dataclasses import dataclass
from typing import List, Dict, Optional, Any
from datetime import datetime

from godzillabot.core.value_objects import TradingPair
from godzillabot.application.services.candidate_discovery_service import (
    CandidateDiscoveryService,
    TradingCandidate
)
from godzillabot.application.use_cases.analyze_market import (
    AnalyzeMarketUseCase,
    MarketAnalysisRequest,
    MarketAnalysisResult,
    TechnicalSignal
)
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


@dataclass
class CandidateEvaluationRequest:
    """Request to evaluate trading candidates."""
    exclude_pairs: List[str]  # Current trading pairs to exclude
    max_candidates: int = 10  # Maximum candidates to evaluate
    min_confidence_threshold: float = 0.7  # Minimum confidence for signal
    priority_filter: Optional[str] = None  # Optional priority filter


@dataclass
class CandidateEvaluationResult:
    """Result of candidate evaluation."""
    candidates_evaluated: int
    candidates_with_signals: int
    top_candidates: List[Dict[str, Any]]  # Top candidates with signals
    evaluation_time_seconds: float
    api_calls_made: int


class EvaluateCandidatesUseCase:
    """Use case for evaluating trading candidates.
    
    Evaluates candidates efficiently:
    - Batch processing with rate limiting
    - Only evaluates when needed
    - Caches results to minimize API calls
    - Returns top candidates sorted by signal quality
    """
    
    def __init__(
        self,
        candidate_service: CandidateDiscoveryService,
        analyze_market: AnalyzeMarketUseCase,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize candidate evaluation use case.
        
        Args:
            candidate_service: Candidate discovery service
            analyze_market: Market analysis use case
            logger: Optional logger
        """
        self._candidate_service = candidate_service
        self._analyze_market = analyze_market
        self._logger = logger or StructuredLogger(__name__)
    
    async def execute(
        self,
        request: CandidateEvaluationRequest
    ) -> CandidateEvaluationResult:
        """Evaluate trading candidates.
        
        Args:
            request: Evaluation request
            
        Returns:
            Evaluation result with top candidates
        """
        start_time = datetime.now()
        api_calls = 0
        
        try:
            # Get candidates ready for evaluation
            exclude_set = set(request.exclude_pairs)
            candidates = self._candidate_service.get_candidates_for_evaluation(
                exclude_pairs=exclude_set,
                priority_filter=None  # Evaluate all priorities
            )
            
            if not candidates:
                self._logger.info(
                    "[Candidate Evaluation] No candidates ready for evaluation "
                    "(all cached or excluded)"
                )
                return CandidateEvaluationResult(
                    candidates_evaluated=0,
                    candidates_with_signals=0,
                    top_candidates=[],
                    evaluation_time_seconds=0.0,
                    api_calls_made=0
                )
            
            # Limit to max candidates
            candidates = candidates[:request.max_candidates]
            
            self._logger.info(
                f"[Candidate Evaluation] Evaluating {len(candidates)} candidates "
                f"(excluded: {', '.join(request.exclude_pairs)})"
            )
            
            # Evaluate each candidate
            candidates_with_signals = []
            evaluation_results = []
            
            for i, candidate in enumerate(candidates, 1):
                try:
                    self._logger.debug(
                        f"[Candidate Evaluation] [{i}/{len(candidates)}] "
                        f"Evaluating {candidate.pair.base}/{candidate.pair.quote}..."
                    )
                    
                    # Analyze market for this candidate
                    analysis_request = MarketAnalysisRequest(
                        pair=candidate.pair,
                        timeframes=['4h', '1d']  # Use same timeframes as main trading
                    )
                    
                    analysis_result = await self._analyze_market.execute(analysis_request)
                    api_calls += 1  # Count API calls
                    
                    # Extract signal information
                    has_signal = analysis_result.signal in [TechnicalSignal.BUY, TechnicalSignal.SELL]
                    confidence = analysis_result.confidence
                    
                    # Calculate evaluation score (combines signal quality and confidence)
                    evaluation_score = self._calculate_evaluation_score(
                        analysis_result,
                        has_signal
                    )
                    
                    # Update candidate service
                    self._candidate_service.update_candidate_evaluation(
                        pair=candidate.pair,
                        has_signal=has_signal,
                        confidence=confidence,
                        evaluation_score=evaluation_score
                    )
                    
                    # Track candidates with signals above threshold
                    if has_signal and confidence >= request.min_confidence_threshold:
                        candidates_with_signals.append({
                            'pair': f"{candidate.pair.base}/{candidate.pair.quote}",
                            'signal': analysis_result.signal.value,
                            'confidence': confidence,
                            'score': evaluation_score,
                            'entry': float(analysis_result.suggested_entry.value) if analysis_result.suggested_entry else None,
                            'stop_loss': float(analysis_result.suggested_stop_loss.value) if analysis_result.suggested_stop_loss else None,
                            'take_profit': float(analysis_result.suggested_take_profit.value) if analysis_result.suggested_take_profit else None,
                            'reasoning': analysis_result.analysis,
                            'turtle_system': analysis_result.technical_indicators.get('turtle_system', 'Unknown') if analysis_result.technical_indicators else 'Unknown'
                        })
                        
                        self._logger.info(
                            f"{Colors.SUCCESS}[Candidate]{Colors.RESET} "
                            f"{candidate.pair.base}/{candidate.pair.quote}: "
                            f"{analysis_result.signal.value} signal "
                            f"(confidence: {confidence:.1%}, score: {evaluation_score:.2f})"
                        )
                    
                    evaluation_results.append({
                        'pair': str(candidate.pair),
                        'has_signal': has_signal,
                        'confidence': confidence
                    })
                    
                except Exception as e:
                    self._logger.warning(
                        f"[Candidate Evaluation] Failed to evaluate "
                        f"{candidate.pair.base}/{candidate.pair.quote}: {e}"
                    )
                    continue
            
            # Sort candidates by score (highest first)
            candidates_with_signals.sort(key=lambda x: x['score'], reverse=True)
            
            evaluation_time = (datetime.now() - start_time).total_seconds()
            
            self._logger.info(
                f"[Candidate Evaluation] Completed: {len(candidates_with_signals)}/{len(candidates)} "
                f"candidates with signals above {request.min_confidence_threshold:.1%} threshold "
                f"({evaluation_time:.1f}s, {api_calls} API calls)"
            )
            
            return CandidateEvaluationResult(
                candidates_evaluated=len(candidates),
                candidates_with_signals=len(candidates_with_signals),
                top_candidates=candidates_with_signals,
                evaluation_time_seconds=evaluation_time,
                api_calls_made=api_calls
            )
            
        except Exception as e:
            self._logger.error(f"[Candidate Evaluation] Evaluation failed: {e}")
            evaluation_time = (datetime.now() - start_time).total_seconds()
            return CandidateEvaluationResult(
                candidates_evaluated=0,
                candidates_with_signals=0,
                top_candidates=[],
                evaluation_time_seconds=evaluation_time,
                api_calls_made=api_calls
            )
    
    def _calculate_evaluation_score(
        self,
        analysis: MarketAnalysisResult,
        has_signal: bool
    ) -> float:
        """Calculate overall evaluation score for candidate.
        
        Score combines:
        - Signal confidence (0.0-1.0)
        - Signal type (BUY/SELL > HOLD)
        - Risk/reward ratio (if available)
        
        Args:
            analysis: Market analysis result
            has_signal: Whether candidate has a valid signal
            
        Returns:
            Evaluation score (0.0-1.0)
        """
        if not has_signal:
            return 0.0
        
        # Base score from confidence
        score = analysis.confidence
        
        # Boost for BUY signals (we prefer long positions)
        if analysis.signal == TechnicalSignal.BUY:
            score *= 1.1  # 10% boost
        
        # Consider risk/reward if available
        if analysis.suggested_entry and analysis.suggested_stop_loss and analysis.suggested_take_profit:
            try:
                entry = float(analysis.suggested_entry.value)
                stop_loss = float(analysis.suggested_stop_loss.value)
                take_profit = float(analysis.suggested_take_profit.value)
                
                # Calculate risk/reward ratio
                risk = abs(entry - stop_loss)
                reward = abs(take_profit - entry)
                
                if risk > 0:
                    risk_reward_ratio = reward / risk
                    # Boost for good risk/reward (2:1 or better)
                    if risk_reward_ratio >= 2.0:
                        score *= 1.15  # 15% boost
                    elif risk_reward_ratio >= 1.5:
                        score *= 1.05  # 5% boost
            except (ValueError, TypeError):
                pass  # Skip if calculation fails
        
        # Cap at 1.0
        return min(score, 1.0)

