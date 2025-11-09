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
       - Volume: Graded scoring ($1M minimum, higher = better)
       - Price range: $0.01-$100,000 (affordable position sizing)
       - Liquidity: Spread-based evaluation (tight spread = better)
       - Volatility: Minimum 2% daily range (required for meaningful breakouts)
       - Historical data: 55+ days required for System 2 Donchian channels
       - Channel width: Evaluated for meaningful breakout potential
       - Market cap: Top 100 (established assets)
    3. Score candidates based on:
       - Volume (graded: $50M+ = 0.35, $10M-$50M = 0.30, $5M-$10M = 0.25, $1M-$5M = 0.20)
       - Price range (0.20)
       - Spread/liquidity (0.10-0.25)
       - Market cap rank (0.10)
       - Volatility (0.20 if 2-15%, disqualify if <2% or >15%)
       - Historical data availability (0.15)
       - Channel width (0.0-0.20, optional)
    4. Rate limit: 1 request per 3 seconds (Kraken public API)
    5. Process 20-30 candidates per hour wait period
    6. Only the single best candidate (highest score) is added per discovery cycle
    """
    
    # Turtle Trading requirements
    MIN_24H_VOLUME_USD = 1_000_000  # $1M minimum for liquidity
    MIN_PRICE = Decimal('0.01')  # Minimum price to avoid micro-cap
    MAX_PRICE = Decimal('100000')  # Maximum price for affordable position sizing
    MIN_MARKET_CAP_RANK = 100  # Top 100 assets only
    
    # Turtle Trading System 2 requirements (most demanding)
    MIN_HISTORICAL_DAYS = 55  # System 2 needs 55-day channels
    MIN_CHANNEL_WIDTH_PCT = 2.0  # Minimum 2% channel width for meaningful breakouts
    MIN_VOLATILITY_PCT = 2.0  # Minimum 2% daily volatility for breakouts
    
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
            
            # CRITICAL: Automatically add only the BEST suitable candidate to trading pairs configuration
            # Since funds are limited, only the highest-scoring candidate is added per discovery cycle
            # This ensures the best opportunity is immediately available for purchase decisions
            newly_added = await self._add_suitable_candidates_to_config(suitable_candidates)
            
            if newly_added:
                self._logger.info("")
                self._logger.info(f"{Colors.SUCCESS}╔══════════════════════════════════════════════════════════════════════╗{Colors.RESET}")
                self._logger.info(f"{Colors.SUCCESS}║  Added Best Candidate to Trading Pairs Configuration              ║{Colors.RESET}")
                self._logger.info(f"{Colors.SUCCESS}╚══════════════════════════════════════════════════════════════════════╝{Colors.RESET}")
                self._logger.info("")
                for pair_symbol in newly_added:
                    self._logger.info(f"  └─ {Colors.SUCCESS}✓{Colors.RESET} {pair_symbol} - Now available for Turtle Trading")
                self._logger.info("")
                self._logger.info(f"{Colors.INFO}[Info]{Colors.RESET} This pair will be evaluated in the next trading cycle")
                self._logger.info("")
        
        self._last_discovery_run = datetime.now()
        return suitable_candidates
    
    async def _add_suitable_candidates_to_config(
        self,
        suitable_candidates: List[TurtleTradingCandidate]
    ) -> List[str]:
        """Add only the single best suitable candidate to trading pairs configuration.
        
        Since funds are limited, only the highest-scoring candidate is added per discovery cycle.
        
        Args:
            suitable_candidates: List of suitable candidates to evaluate
            
        Returns:
            List with single newly added pair symbol (or empty if none added)
        """
        if not suitable_candidates:
            return []
        
        try:
            # Load current configuration
            settings = self._config_loader.load_from_file(self._config_file)
            current_pairs = set(settings.trading.pairs)
            
            # Sort by score (highest first) and select only the best candidate
            suitable_candidates.sort(key=lambda c: c.evaluation_score, reverse=True)
            best_candidate = suitable_candidates[0]
            
            pair_symbol = f"{best_candidate.asset}/{best_candidate.pair.quote}"
            
            # Skip if already in config
            if pair_symbol in current_pairs:
                self._logger.info(
                    f"Best candidate {pair_symbol} (score: {best_candidate.evaluation_score:.2f}) "
                    f"already in trading pairs - skipping"
                )
                return []
            
            # Add only the best candidate to configuration
            settings.trading.pairs.append(pair_symbol)
            
            # Fetch and save initial market data for the new pair
            try:
                market_data = await self._exchange_service.get_market_data(best_candidate.pair)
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
                    f"{Colors.SUCCESS}✓ Added best candidate{Colors.RESET} "
                    f"{pair_symbol} (score: {best_candidate.evaluation_score:.2f}) "
                    f"to trading pairs"
                )
                self._logger.info(
                    f"  └─ Reasons: {', '.join(best_candidate.suitability_reasons)}"
                )
                
                # Log other suitable candidates that weren't selected (for reference)
                if len(suitable_candidates) > 1:
                    self._logger.info(
                        f"  └─ Note: {len(suitable_candidates) - 1} other suitable candidate(s) "
                        f"not added (limited funds - only best candidate selected)"
                    )
                    # Show top 3 runners-up for reference
                    for i, candidate in enumerate(suitable_candidates[1:4], 2):
                        other_pair = f"{candidate.asset}/{candidate.pair.quote}"
                        if other_pair not in current_pairs:
                            self._logger.debug(
                                f"    {i}. {other_pair} (score: {candidate.evaluation_score:.2f})"
                            )
                
            except Exception as e:
                self._logger.error(f"Failed to save configuration: {e}")
                return []
            
            return [pair_symbol]
            
        except Exception as e:
            self._logger.error(f"Failed to add candidate to configuration: {e}")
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
            
            # Validate required fields
            if not current_price or current_price.value <= 0:
                return None
            
            if not volume_24h or volume_24h.value <= 0:
                return None
            
            # Convert volume to USD
            # Volume from Kraken is baseVolume (in base currency), so multiply by price to get USD
            volume_usd = float(volume_24h.value) * float(current_price.value)
            
            # Evaluate suitability
            suitability_reasons = []
            disqualification_reasons = []
            score = 0.0
            
            # Check 1: Volume requirement with graded scoring (higher volume = better for Turtle Trading)
            # Volume is critical for reliable breakouts and reduced slippage
            if volume_usd >= self.MIN_24H_VOLUME_USD:
                # Graded scoring: Higher volume gets higher score
                if volume_usd >= 50_000_000:  # $50M+ = excellent liquidity
                    suitability_reasons.append(f"Excellent volume: ${volume_usd:,.0f}")
                    score += 0.35  # Higher score for excellent volume
                elif volume_usd >= 10_000_000:  # $10M-$50M = very good
                    suitability_reasons.append(f"Very good volume: ${volume_usd:,.0f}")
                    score += 0.30
                elif volume_usd >= 5_000_000:  # $5M-$10M = good
                    suitability_reasons.append(f"Good volume: ${volume_usd:,.0f}")
                    score += 0.25
                else:  # $1M-$5M = minimum acceptable
                    suitability_reasons.append(f"Volume: ${volume_usd:,.0f}")
                    score += 0.20  # Lower score for minimum volume
            else:
                disqualification_reasons.append(
                    f"Insufficient volume: ${volume_usd:,.0f} < ${self.MIN_24H_VOLUME_USD:,.0f}"
                )
            
            # Check 2: Price range (affordable position sizing)
            price_value = float(current_price.value)
            price_decimal = Decimal(str(price_value))
            
            if self.MIN_PRICE <= price_decimal <= self.MAX_PRICE:
                suitability_reasons.append(f"Price: ${price_value:.4f}")
                score += 0.2
            else:
                disqualification_reasons.append(
                    f"Price out of range: ${price_value:.4f} "
                    f"(must be ${self.MIN_PRICE}-${self.MAX_PRICE})"
                )
            
            # Check 3: Liquidity (spread as proxy for market depth)
            if market_data.ask and market_data.bid and current_price.value > 0:
                ask_value = float(market_data.ask.value)
                bid_value = float(market_data.bid.value)
                spread = ask_value - bid_value
                spread_pct = (spread / price_value) * 100
                
                # Tight spread indicates good liquidity (better for trading)
                # Very tight spread (<0.01%) is excellent liquidity
                if spread_pct < 0.01:
                    suitability_reasons.append(f"Excellent liquidity: {spread_pct:.4f}% spread")
                    score += 0.25  # Higher score for excellent liquidity
                elif 0.01 <= spread_pct <= 0.5:
                    suitability_reasons.append(f"Good liquidity: {spread_pct:.3f}% spread")
                    score += 0.2
                elif 0.5 < spread_pct <= 1.0:
                    # Moderate spread - acceptable but not ideal
                    suitability_reasons.append(f"Moderate liquidity: {spread_pct:.2f}% spread")
                    score += 0.1
                else:
                    # Wide spread indicates poor liquidity
                    disqualification_reasons.append(f"Poor liquidity: {spread_pct:.2f}% spread")
            
            # Check 4: Market cap rank (if available)
            # We already filtered to top 100, so assume all are ranked
            score += 0.1  # Base score for being in top 100
            
            # Check 5: Volatility (24h high/low range - critical for Turtle Trading breakouts)
            # Stricter threshold: Minimum 2% required for meaningful breakouts
            if market_data.high_24h and market_data.low_24h:
                high = float(market_data.high_24h.value)
                low = float(market_data.low_24h.value)
                
                if low > 0:
                    price_range_pct = ((high - low) / low) * 100
                    
                    # Good volatility: 2% - 15% daily range (enough for breakouts, not too volatile)
                    if 2.0 <= price_range_pct <= 15.0:
                        suitability_reasons.append(f"Ideal volatility: {price_range_pct:.1f}% daily range")
                        score += 0.2
                    elif price_range_pct > 15.0:
                        # Too volatile - high risk
                        disqualification_reasons.append(f"Too volatile: {price_range_pct:.1f}% daily range")
                    else:
                        # Insufficient volatility (<2%) - disqualify for Turtle Trading
                        # Breakouts require minimum volatility to be meaningful
                        disqualification_reasons.append(
                            f"Insufficient volatility: {price_range_pct:.1f}% daily range "
                            f"(minimum {self.MIN_VOLATILITY_PCT}% required for meaningful breakouts)"
                        )
                else:
                    # Invalid low price
                    disqualification_reasons.append("Invalid price data (low_24h <= 0)")
            else:
                # Missing volatility data - can't evaluate properly
                disqualification_reasons.append("Missing 24h high/low data")
            
            # Check 6: Historical data availability (critical for System 2 - 55-day channels)
            # System 2 requires 55 days of historical data for meaningful Donchian channels
            historical_data_available = await self._check_historical_data_availability(
                pair, self.MIN_HISTORICAL_DAYS
            )
            if historical_data_available:
                suitability_reasons.append(
                    f"Historical data: {self.MIN_HISTORICAL_DAYS}+ days available for System 2"
                )
                score += 0.15  # Important for Turtle Trading System 2
            else:
                disqualification_reasons.append(
                    f"Insufficient historical data: Need {self.MIN_HISTORICAL_DAYS}+ days "
                    f"for System 2 Donchian channels (55-day entry, 20-day exit)"
                )
            
            # Check 7: Channel width evaluation (proxy for meaningful breakouts)
            # Calculate approximate channel width using available historical data
            channel_width_score = await self._evaluate_channel_width(pair, current_price.value)
            if channel_width_score is not None:
                # Add channel width score (even if 0.0 for consistency)
                score += channel_width_score
                if channel_width_score >= 0.15:
                    suitability_reasons.append("Good channel width for meaningful breakouts")
                elif channel_width_score >= 0.05:
                    suitability_reasons.append("Adequate channel width")
                # If channel width is too narrow (<0.05), we don't add a reason but don't disqualify
                # (historical data might be limited during discovery)
            # If we can't calculate channel width, we skip this check (not disqualifying)
            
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
    
    async def _check_historical_data_availability(
        self,
        pair: TradingPair,
        min_days: int
    ) -> bool:
        """Check if sufficient historical data is available for Turtle Trading System 2.
        
        System 2 requires 55 days of data for meaningful Donchian channels.
        We check both 4h and 1d timeframes to ensure at least one has sufficient data.
        
        Args:
            pair: Trading pair to check
            min_days: Minimum days of historical data required
            
        Returns:
            True if sufficient historical data is available, False otherwise
        """
        if not self._market_data_repo:
            # Can't check without repository - assume available (will fail later if not)
            return True
        
        try:
            # Check 1d timeframe first (most reliable for 55-day requirement)
            # System 2 needs 55 candles for 1d timeframe
            ohlcv_1d = await self._market_data_repo.get_recent_ohlcv(
                pair,
                timeframe='1d',
                limit=min_days + 10  # Fetch extra for safety
            )
            
            if ohlcv_1d and len(ohlcv_1d) >= min_days:
                return True
            
            # Check 4h timeframe as fallback
            # System 2 needs 330 candles for 4h timeframe (55 days * 6 candles per day)
            required_4h_candles = min_days * 6
            ohlcv_4h = await self._market_data_repo.get_recent_ohlcv(
                pair,
                timeframe='4h',
                limit=required_4h_candles + 20  # Fetch extra for safety
            )
            
            if ohlcv_4h and len(ohlcv_4h) >= required_4h_candles:
                return True
            
            # If we don't have data in repository, try fetching from exchange
            # This is a lightweight check - we just verify data exists, don't calculate channels
            if self._exchange_service and hasattr(self._exchange_service, '_exchange'):
                try:
                    ccxt_exchange = self._exchange_service._exchange
                    if ccxt_exchange:
                        symbol = f"{pair.base}/{pair.quote}"
                        # Try fetching 1d data (faster than 4h)
                        raw_ohlcv = await ccxt_exchange.fetch_ohlcv(
                            symbol,
                            '1d',
                            limit=min_days + 10
                        )
                        if raw_ohlcv and len(raw_ohlcv) >= min_days:
                            return True
                except Exception:
                    # If exchange fetch fails, we can't verify - assume available
                    # (will fail during actual trading if not available)
                    pass
            
            return False
            
        except Exception as e:
            self._logger.debug(f"Error checking historical data for {pair}: {e}")
            # If check fails, assume available (will fail later if not)
            return True
    
    async def _evaluate_channel_width(
        self,
        pair: TradingPair,
        current_price: float
    ) -> Optional[float]:
        """Evaluate Donchian channel width as proxy for meaningful breakouts.
        
        Calculates approximate channel width using available historical data.
        Wider channels indicate better volatility for Turtle Trading breakouts.
        
        Args:
            pair: Trading pair to evaluate
            current_price: Current market price
            
        Returns:
            Score (0.0-0.2) if channel width can be calculated, None otherwise
        """
        if not self._market_data_repo or current_price <= 0:
            return None
        
        try:
            # Try to get historical data for channel width calculation
            # Use 1d timeframe for simplicity (20-day period = 20 candles)
            ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                pair,
                timeframe='1d',
                limit=25  # Need 20+ for meaningful channel
            )
            
            if not ohlcv_data or len(ohlcv_data) < 20:
                # Try 4h timeframe as fallback
                ohlcv_data = await self._market_data_repo.get_recent_ohlcv(
                    pair,
                    timeframe='4h',
                    limit=120  # 20 days * 6 candles per day
                )
            
            if not ohlcv_data or len(ohlcv_data) < 20:
                # Insufficient data for channel calculation
                return None
            
            # Calculate simple Donchian channel width
            # Upper channel = highest high over last 20 periods
            # Lower channel = lowest low over last 20 periods
            highs = []
            lows = []
            
            for candle in ohlcv_data[-20:]:
                high_val = candle.get('high')
                low_val = candle.get('low')
                
                if high_val is not None:
                    try:
                        high_float = float(high_val)
                        if high_float > 0:
                            highs.append(high_float)
                    except (ValueError, TypeError):
                        continue
                
                if low_val is not None:
                    try:
                        low_float = float(low_val)
                        if low_float > 0:
                            lows.append(low_float)
                    except (ValueError, TypeError):
                        continue
            
            if not highs or not lows:
                return None
            
            upper_channel = max(highs)
            lower_channel = min(lows)
            
            if lower_channel <= 0 or upper_channel <= lower_channel:
                return None
            
            # Calculate channel width as percentage of price
            channel_width = upper_channel - lower_channel
            channel_width_pct = (channel_width / lower_channel) * 100
            
            # Score based on channel width
            # Wider channels = better for meaningful breakouts
            if channel_width_pct >= self.MIN_CHANNEL_WIDTH_PCT * 3:  # 6%+ = excellent
                return 0.20
            elif channel_width_pct >= self.MIN_CHANNEL_WIDTH_PCT * 2:  # 4-6% = very good
                return 0.15
            elif channel_width_pct >= self.MIN_CHANNEL_WIDTH_PCT:  # 2-4% = good
                return 0.10
            elif channel_width_pct >= self.MIN_CHANNEL_WIDTH_PCT * 0.5:  # 1-2% = adequate
                return 0.05
            else:
                # Too narrow (<1%) - not ideal but don't disqualify
                return 0.0
                
        except Exception as e:
            self._logger.debug(f"Error evaluating channel width for {pair}: {e}")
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

