"""Turtle Trading-focused asset discovery service.

Discovers and evaluates top 100 assets for Turtle Trading strategy suitability
during trading cycle wait periods. Respects Kraken API rate limits and focuses
on assets with sufficient volume, liquidity, and volatility for breakout trading.
"""

import asyncio
from typing import List, Dict, Any, Optional, Set
from datetime import datetime, timedelta
from decimal import Decimal
from dataclasses import dataclass

from godzillabot.core.value_objects import TradingPair, Price, Volume
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


@dataclass
class TurtleTradingCandidate:
    """Candidate asset for Turtle Trading strategy."""
    asset: str
    pair: TradingPair
    current_price: Price
    volume_24h: Volume
    market_cap_rank: Optional[int]
    evaluation_score: float  # 0.0-1.0
    suitability_reasons: List[str]
    disqualification_reasons: List[str]
    last_evaluated: datetime
    
    def is_suitable(self) -> bool:
        """Check if candidate meets minimum requirements."""
        return len(self.disqualification_reasons) == 0 and self.evaluation_score >= 0.6


class TurtleTradingDiscoveryService:
    """Service for discovering Turtle Trading candidates from top 100 assets.
    
    Methodology:
    1. Fetch top 100 assets by market cap/volume from Kraken
    2. Evaluate each for Turtle Trading suitability:
       - Minimum 24h volume: $1M USD (ensures liquidity)
       - Price range: $0.01-$100,000 (affordable position sizing)
       - Volatility: Sufficient for breakout detection
       - Market cap: Top 100 (established assets)
    3. Score candidates based on:
       - Volume (higher = better)
       - Price stability (not too volatile, not too stable)
       - Market cap rank (higher rank = better)
    4. Rate limit: 1 request per 3 seconds (Kraken public API)
    5. Process 20-30 candidates per hour wait period
    """
    
    # Turtle Trading requirements
    MIN_24H_VOLUME_USD = 1_000_000  # $1M minimum for liquidity
    MIN_PRICE = Decimal('0.01')  # Minimum price to avoid micro-cap
    MAX_PRICE = Decimal('100000')  # Maximum price for affordable position sizing
    MIN_MARKET_CAP_RANK = 100  # Top 100 assets only
    
    # Rate limiting (Kraken public API: ~1/sec, but we use 3s for safety)
    API_CALL_INTERVAL = 3.0  # seconds between API calls
    MAX_CANDIDATES_PER_CYCLE = 25  # Process 25 candidates per hour wait
    
    def __init__(
        self,
        exchange_service,
        market_data_repo,
        config_loader,
        config_file: str = "config.json",
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize Turtle Trading discovery service.
        
        Args:
            exchange_service: Exchange service for fetching market data
            market_data_repo: Market data repository
            config_loader: Configuration loader for updating trading pairs
            config_file: Path to configuration file (default: "config.json")
            logger: Optional logger
        """
        self._exchange_service = exchange_service
        self._market_data_repo = market_data_repo
        self._config_loader = config_loader
        self._config_file = config_file
        self._logger = logger or StructuredLogger(__name__)
        
        # Track evaluated candidates
        self._evaluated_candidates: Dict[str, TurtleTradingCandidate] = {}
        self._last_discovery_run: Optional[datetime] = None
        
    async def discover_candidates_during_wait(
        self,
        wait_duration_seconds: int,
        exclude_pairs: Optional[Set[str]] = None,
        current_trading_pairs: Optional[List[str]] = None
    ) -> List[TurtleTradingCandidate]:
        """Discover and evaluate candidates during trading cycle wait period.
        
        Args:
            wait_duration_seconds: How long to wait (used to calculate how many to process)
            exclude_pairs: Pairs to exclude from evaluation
            current_trading_pairs: Currently configured trading pairs
            
        Returns:
            List of suitable Turtle Trading candidates
        """
        exclude = exclude_pairs or set()
        current_pairs = current_trading_pairs or []
        
        self._logger.info("")
        self._logger.info(f"{Colors.INFO}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self._logger.info(f"{Colors.INFO}║  Turtle Trading Asset Discovery - Finding Superior Entry Candidates  ║{Colors.RESET}")
        self._logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self._logger.info("")
        
        # Calculate how many candidates we can evaluate during wait period
        # Each evaluation takes ~3 seconds (API call + processing)
        max_evaluations = min(
            self.MAX_CANDIDATES_PER_CYCLE,
            int(wait_duration_seconds / self.API_CALL_INTERVAL)
        )
        
        self._logger.info(
            f"Discovery Parameters:"
        )
        self._logger.info(f"  └─ Wait Duration: {wait_duration_seconds}s")
        self._logger.info(f"  └─ Max Evaluations: {max_evaluations} candidates")
        self._logger.info(f"  └─ Rate Limit: {self.API_CALL_INTERVAL}s between calls")
        self._logger.info("")
        
        # Get top 100 assets from Kraken
        try:
            top_assets = await self._get_top_100_assets()
            self._logger.info(f"Fetched {len(top_assets)} assets from Kraken markets")
        except Exception as e:
            self._logger.error(f"Failed to fetch top assets: {e}")
            return []
        
        # Filter out already-traded pairs
        candidates_to_evaluate = []
        for asset in top_assets:
            pair_symbol = f"{asset}/USD"
            if pair_symbol in exclude or pair_symbol in current_pairs:
                continue
            candidates_to_evaluate.append(asset)
        
        # Limit to max evaluations
        candidates_to_evaluate = candidates_to_evaluate[:max_evaluations]
        
        if not candidates_to_evaluate:
            self._logger.info("No new candidates to evaluate (all already in trading pairs)")
            return []
        
        self._logger.info(f"Evaluating {len(candidates_to_evaluate)} candidates for Turtle Trading suitability...")
        self._logger.info("")
        
        # Evaluate candidates with rate limiting
        suitable_candidates = []
        evaluated_count = 0
        
        for i, asset in enumerate(candidates_to_evaluate, 1):
            try:
                # Rate limiting
                if i > 1:
                    await asyncio.sleep(self.API_CALL_INTERVAL)
                
                self._logger.info(
                    f"[{i}/{len(candidates_to_evaluate)}] Evaluating {asset}/USD...",
                    end=" "
                )
                
                candidate = await self._evaluate_candidate(asset, "USD")
                
                if candidate:
                    evaluated_count += 1
                    self._evaluated_candidates[f"{asset}/USD"] = candidate
                    
                    if candidate.is_suitable():
                        suitable_candidates.append(candidate)
                        self._logger.info(
                            f"{Colors.SUCCESS}✓ SUITABLE{Colors.RESET} "
                            f"(Score: {candidate.evaluation_score:.2f})"
                        )
                        self._logger.info(f"  └─ Reasons: {', '.join(candidate.suitability_reasons)}")
                    else:
                        self._logger.info(
                            f"{Colors.WARNING}✗ NOT SUITABLE{Colors.RESET} "
                            f"(Score: {candidate.evaluation_score:.2f})"
                        )
                        if candidate.disqualification_reasons:
                            self._logger.info(
                                f"  └─ Issues: {', '.join(candidate.disqualification_reasons)}"
                            )
                else:
                    self._logger.info(f"{Colors.WARNING}✗ EVALUATION FAILED{Colors.RESET}")
                    
            except Exception as e:
                self._logger.warning(f"Error evaluating {asset}: {e}")
                continue
        
        # Summary
        self._logger.info("")
        self._logger.info(f"{Colors.INFO}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
        self._logger.info(f"{Colors.INFO}║  Discovery Summary                                                  ║{Colors.RESET}")
        self._logger.info(f"{Colors.INFO}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
        self._logger.info("")
        self._logger.info(f"  └─ Evaluated: {evaluated_count} candidates")
        self._logger.info(f"  └─ Suitable: {len(suitable_candidates)} candidates")
        self._logger.info("")
        
        if suitable_candidates:
            self._logger.info(f"{Colors.SUCCESS}Top Suitable Candidates:{Colors.RESET}")
            # Sort by evaluation score
            suitable_candidates.sort(key=lambda c: c.evaluation_score, reverse=True)
            for candidate in suitable_candidates[:5]:  # Show top 5
                volume_usd = float(candidate.volume_24h.value) * float(candidate.current_price.value)
                self._logger.info(
                    f"  └─ {candidate.asset}/USD: Score {candidate.evaluation_score:.2f} "
                    f"| Price: ${candidate.current_price.value:.4f} "
                    f"| Volume: ${volume_usd:,.0f}"
                )
            self._logger.info("")
            
            # CRITICAL: Automatically add suitable candidates to trading pairs configuration
            # This ensures they're immediately available for purchase decisions
            newly_added = await self._add_suitable_candidates_to_config(suitable_candidates)
            
            if newly_added:
                self._logger.info("")
                self._logger.info(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
                self._logger.info(f"{Colors.SUCCESS}║  Added {len(newly_added)} New Trading Pairs to Configuration          ║{Colors.RESET}")
                self._logger.info(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
                self._logger.info("")
                for pair_symbol in newly_added:
                    self._logger.info(f"  └─ {Colors.SUCCESS}✓{Colors.RESET} {pair_symbol} - Now available for Turtle Trading")
                self._logger.info("")
                self._logger.info(f"{Colors.INFO}[Info]{Colors.RESET} These pairs will be evaluated in the next trading cycle")
                self._logger.info("")
        
        self._last_discovery_run = datetime.now()
        return suitable_candidates
    
    async def _add_suitable_candidates_to_config(
        self,
        suitable_candidates: List[TurtleTradingCandidate]
    ) -> List[str]:
        """Add suitable candidates to trading pairs configuration.
        
        Args:
            suitable_candidates: List of suitable candidates to add
            
        Returns:
            List of newly added pair symbols
        """
        if not suitable_candidates:
            return []
        
        try:
            # Load current configuration
            settings = self._config_loader.load_from_file(self._config_file)
            current_pairs = set(settings.trading.pairs)
            
            # Add suitable candidates (sorted by score, highest first)
            suitable_candidates.sort(key=lambda c: c.evaluation_score, reverse=True)
            newly_added = []
            
            for candidate in suitable_candidates:
                pair_symbol = f"{candidate.asset}/{candidate.pair.quote}"
                
                # Skip if already in config
                if pair_symbol in current_pairs:
                    continue
                
                # Add to configuration
                settings.trading.pairs.append(pair_symbol)
                current_pairs.add(pair_symbol)
                newly_added.append(pair_symbol)
                
                # Fetch and save initial market data for the new pair
                try:
                    market_data = await self._exchange_service.get_market_data(candidate.pair)
                    if market_data:
                        await self._market_data_repo.save(market_data)
                        self._logger.debug(
                            f"Fetched initial market data for {pair_symbol}: "
                            f"${market_data.last.value:.4f}"
                        )
                except Exception as e:
                    self._logger.warning(f"Failed to fetch market data for {pair_symbol}: {e}")
                    # Continue anyway - market data will be fetched in next cycle
            
            # Save updated configuration atomically
            if newly_added:
                try:
                    # Use atomic file write to prevent corruption
                    import tempfile
                    import shutil
                    from pathlib import Path
                    
                    config_path = Path(self._config_file)
                    # Write to temp file first, then rename (atomic on most filesystems)
                    temp_file = config_path.with_suffix('.tmp')
                    self._config_loader.save_to_file(settings, str(temp_file))
                    shutil.move(str(temp_file), str(config_path))
                    
                    self._logger.info(
                        f"Updated {self._config_file} with {len(newly_added)} new trading pairs"
                    )
                except Exception as e:
                    self._logger.error(f"Failed to save configuration: {e}")
                    # Don't return newly_added if save failed - config wasn't updated
                    return []
            
            return newly_added
            
        except Exception as e:
            self._logger.error(f"Failed to add candidates to configuration: {e}")
            return []
    
    async def _get_top_100_assets(self) -> List[str]:
        """Get top 100 assets by market cap/volume from Kraken.
        
        Returns:
            List of asset symbols (e.g., ['BTC', 'ETH', 'SOL', ...])
        """
        try:
            # Get all markets from Kraken
            if not hasattr(self._exchange_service, '_exchange'):
                raise ValueError("Exchange service not initialized")
            
            exchange = self._exchange_service._exchange
            markets = exchange.markets
            
            # Extract USD pairs and sort by volume
            usd_pairs = []
            for symbol, market in markets.items():
                if '/USD' in symbol and market.get('active', False):
                    base = market.get('base', '')
                    quote = market.get('quote', '')
                    if quote == 'USD' and base:
                        # Get volume data
                        volume_24h = market.get('quoteVolume', 0) or market.get('volume', 0) or 0
                        usd_pairs.append({
                            'asset': base,
                            'symbol': symbol,
                            'volume': float(volume_24h) if volume_24h else 0
                        })
            
            # Sort by volume (descending) and take top 100
            usd_pairs.sort(key=lambda x: x['volume'], reverse=True)
            top_100 = [pair['asset'] for pair in usd_pairs[:100]]
            
            return top_100
            
        except Exception as e:
            self._logger.error(f"Failed to get top 100 assets: {e}")
            # Fallback to known top assets if API fails
            return [
                'BTC', 'ETH', 'SOL', 'XRP', 'ADA', 'AVAX', 'DOT', 'LINK', 'MATIC',
                'UNI', 'ATOM', 'LTC', 'BCH', 'ALGO', 'XLM', 'ETC', 'FIL', 'AAVE',
                'GRT', 'SAND', 'MANA', 'AXS', 'THETA', 'FLOW', 'NEAR', 'ICP', 'APT',
                'ARB', 'OP', 'SUI', 'SEI', 'TIA', 'INJ', 'RUNE', 'FTM', 'EGLD'
            ]
    
    async def _evaluate_candidate(
        self,
        asset: str,
        quote_currency: str = "USD"
    ) -> Optional[TurtleTradingCandidate]:
        """Evaluate a single candidate for Turtle Trading suitability.
        
        Args:
            asset: Asset symbol (e.g., 'BTC')
            quote_currency: Quote currency (default: 'USD')
            
        Returns:
            TurtleTradingCandidate if evaluation succeeds, None otherwise
        """
        try:
            pair = TradingPair(asset, quote_currency)
            
            # Fetch market data
            market_data = await self._exchange_service.get_market_data(pair)
            if not market_data:
                return None
            
            current_price = market_data.last
            volume_24h = market_data.volume
            
            # Convert volume to USD if needed
            volume_usd = float(volume_24h.value) * float(current_price.value)
            
            # Evaluate suitability
            suitability_reasons = []
            disqualification_reasons = []
            score = 0.0
            
            # Check 1: Minimum volume requirement
            if volume_usd >= self.MIN_24H_VOLUME_USD:
                suitability_reasons.append(f"Volume: ${volume_usd:,.0f}")
                score += 0.3
            else:
                disqualification_reasons.append(
                    f"Insufficient volume: ${volume_usd:,.0f} < ${self.MIN_24H_VOLUME_USD:,.0f}"
                )
            
            # Check 2: Price range
            price_value = current_price.value
            if self.MIN_PRICE <= price_value <= self.MAX_PRICE:
                suitability_reasons.append(f"Price: ${price_value:.4f}")
                score += 0.2
            else:
                disqualification_reasons.append(
                    f"Price out of range: ${price_value:.4f} "
                    f"(must be ${self.MIN_PRICE}-${self.MAX_PRICE})"
                )
            
            # Check 3: Volatility (spread as proxy)
            if market_data.ask and market_data.bid:
                spread = float(market_data.ask.value) - float(market_data.bid.value)
                spread_pct = (spread / float(current_price.value)) * 100 if current_price.value > 0 else 0
                
                # Good spread: 0.01% - 0.5% (not too tight, not too wide)
                if 0.01 <= spread_pct <= 0.5:
                    suitability_reasons.append(f"Spread: {spread_pct:.3f}%")
                    score += 0.2
                elif spread_pct > 0.5:
                    disqualification_reasons.append(f"Spread too wide: {spread_pct:.2f}%")
                else:
                    # Very tight spread is actually good for liquidity
                    score += 0.15
            
            # Check 4: Market cap rank (if available)
            # We already filtered to top 100, so assume all are ranked
            score += 0.1  # Base score for being in top 100
            
            # Check 5: Price stability (24h high/low range)
            if market_data.high_24h and market_data.low_24h:
                high = float(market_data.high_24h.value)
                low = float(market_data.low_24h.value)
                price_range_pct = ((high - low) / low) * 100 if low > 0 else 0
                
                # Good volatility: 2% - 15% daily range (enough for breakouts, not too volatile)
                if 2.0 <= price_range_pct <= 15.0:
                    suitability_reasons.append(f"Volatility: {price_range_pct:.1f}%")
                    score += 0.2
                elif price_range_pct > 15.0:
                    disqualification_reasons.append(f"Too volatile: {price_range_pct:.1f}% daily range")
                else:
                    # Low volatility might not be good for breakouts
                    score += 0.1
            
            return TurtleTradingCandidate(
                asset=asset,
                pair=pair,
                current_price=current_price,
                volume_24h=volume_24h,  # Use original base currency volume from market_data
                market_cap_rank=None,  # Would need separate API call
                evaluation_score=min(score, 1.0),
                suitability_reasons=suitability_reasons,
                disqualification_reasons=disqualification_reasons,
                last_evaluated=datetime.now()
            )
            
        except Exception as e:
            self._logger.debug(f"Error evaluating {asset}: {e}")
            return None
    
    def get_discovery_stats(self) -> Dict[str, Any]:
        """Get statistics about discovery runs."""
        suitable = sum(1 for c in self._evaluated_candidates.values() if c.is_suitable())
        
        return {
            'total_evaluated': len(self._evaluated_candidates),
            'suitable_candidates': suitable,
            'last_discovery_run': self._last_discovery_run,
            'top_candidates': [
                {
                    'asset': c.asset,
                    'score': c.evaluation_score,
                    'price': float(c.current_price.value),
                    'volume_usd': float(c.volume_24h.value) * float(c.current_price.value)
                }
                for c in sorted(
                    [c for c in self._evaluated_candidates.values() if c.is_suitable()],
                    key=lambda x: x.evaluation_score,
                    reverse=True
                )[:10]
            ]
        }

