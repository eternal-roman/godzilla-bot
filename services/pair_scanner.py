"""Dynamic pair scanner: discovers and ranks crypto pairs by opportunity quality.

Instead of a fixed watchlist, this scanner dynamically discovers ALL available
USD trading pairs from the exchange, filters out garbage (stablecoins, wrapped
tokens, low-liquidity micro-caps), evaluates each viable pair with quick
technical indicators, and returns the top N ranked by opportunity score.

Pairs are discovered fresh each scan cycle -- if Kraken adds a new token
tomorrow, the scanner will find it automatically.

Performance: uses a single bulk fetch_tickers() call for pre-filtering,
then fetches OHLCV only for the top candidates by volume/spread.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

from exchange.kraken_adapter import KrakenExchangeAdapter
from core.value_objects import TradingPair
from services.technical_analysis import (
    compute_rsi, compute_macd, compute_atr, compute_volume_analysis,
)
from constants import Colors

logger = logging.getLogger(__name__)


# Tokens to always skip -- stablecoins, wrapped assets, leveraged tokens,
# and tokens with known liquidity or structural problems.
EXCLUDED_BASES = {
    # Stablecoins (trading stablecoin/USD is pointless)
    'USDT', 'USDC', 'DAI', 'BUSD', 'TUSD', 'USDP', 'GUSD', 'FRAX',
    'PYUSD', 'EURT', 'UST',
    # Wrapped / pegged assets (mirror the underlying, no independent signal)
    'WBTC', 'WETH', 'STETH', 'CBETH', 'RETH', 'MSOL', 'JITOSOR',
    # Leveraged / index tokens
    'ETHW',
}

# Quote currencies we trade against (extend if needed)
VALID_QUOTES = {'USD'}

# Maximum number of pairs to evaluate with full OHLCV analysis
MAX_OHLCV_CANDIDATES = 30


@dataclass
class PairOpportunity:
    """Scored opportunity for a trading pair."""
    pair: str
    score: float           # 0-100 overall opportunity score
    signal: str            # 'bullish', 'bearish', 'neutral'
    current_price: float
    spread_pct: float
    volume_usd_24h: float  # estimated 24h volume in USD
    volume_ratio: float    # current volume vs average
    atr_pct: float         # ATR as % of price (volatility)
    rsi: Optional[float] = None
    macd_signal: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


class PairScanner:
    """Discovers and ranks crypto pairs from the exchange dynamically."""

    # Quality thresholds
    MAX_SPREAD_PCT = 0.5          # reject pairs with spread > 0.5%
    MIN_ATR_PCT = 0.3             # need at least 0.3% ATR for profitable moves
    MIN_VOLUME_USD_24H = 100_000  # minimum $100k daily volume
    MIN_SCORE = 40                # minimum viability score

    def __init__(
        self,
        exchange: KrakenExchangeAdapter,
        top_n: int = 5,
        min_volume_usd: float = 100_000,
        param_store: Any = None,
    ):
        self._exchange = exchange
        self._top_n = top_n
        self._min_volume_usd = min_volume_usd
        # Optional ParameterStore so the scanner respects learning-tuned
        # indicator parameters (RSI period, MACD periods, etc.).
        self._param_store = param_store

        # Cache discovered pairs (refreshed each scan)
        self._discovered_pairs: List[str] = []

        # Ticker cache: populated by _pre_filter_by_volume(), consumed by
        # _evaluate_pair() to avoid redundant per-pair ticker API calls.
        self._ticker_cache: Dict[str, Dict[str, Any]] = {}

    async def discover_pairs(self) -> List[str]:
        """Discover all viable USD trading pairs from the exchange.

        Queries the exchange's loaded markets, filters for USD quote pairs,
        removes stablecoins/wrapped tokens, and returns the candidate list.

        Returns:
            List of pair symbols (e.g., ['BTC/USD', 'ETH/USD', ...]).
        """
        try:
            try:
                markets = self._exchange.get_markets()
            except Exception:
                logger.warning(
                    f"{Colors.WARNING}[Scanner]{Colors.RESET} "
                    f"Could not load exchange markets"
                )
                return self._discovered_pairs
            if not markets:
                logger.warning(
                    f"{Colors.WARNING}[Scanner]{Colors.RESET} "
                    f"Exchange markets not loaded"
                )
                return self._discovered_pairs

            viable = []
            for symbol, market in markets.items():
                # Must be a spot market
                if market.get('type') != 'spot':
                    continue
                # Must be active
                if not market.get('active', True):
                    continue

                quote = market.get('quote', '')
                base = market.get('base', '')

                # Must trade against USD
                if quote not in VALID_QUOTES:
                    continue
                # Skip excluded bases
                if base in EXCLUDED_BASES:
                    continue
                # Skip if base looks like a stablecoin variant we missed
                if 'USD' in base:
                    continue

                # Use the unified symbol format
                unified = f"{base}/{quote}"
                viable.append(unified)

            self._discovered_pairs = sorted(viable)

            logger.info(
                f"{Colors.INFO}[Scanner]{Colors.RESET} "
                f"Discovered {len(viable)} USD trading pairs from exchange"
            )
            return self._discovered_pairs

        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[Scanner]{Colors.RESET} "
                f"Pair discovery failed: {e}"
            )
            return self._discovered_pairs

    async def scan(
        self,
        excluded_pairs: Optional[List[str]] = None,
    ) -> List[PairOpportunity]:
        """Discover pairs, evaluate them, and return top opportunities.

        Args:
            excluded_pairs: Pairs to skip (already holding, etc.).

        Returns:
            List of PairOpportunity sorted by score descending, top N only.
        """
        # Step 1: Discover available pairs from the exchange
        all_pairs = await self.discover_pairs()
        excluded = set(excluded_pairs or [])
        candidates = [p for p in all_pairs if p not in excluded]

        if not candidates:
            return []

        logger.info(
            f"{Colors.INFO}[Scanner]{Colors.RESET} "
            f"Evaluating {len(candidates)} candidate pairs..."
        )

        # Step 2: Bulk fetch all tickers in ONE API call (fast)
        pre_filtered = await self._pre_filter_by_volume(candidates)

        if not pre_filtered:
            logger.info(
                f"{Colors.INFO}[Scanner]{Colors.RESET} "
                f"No pairs passed volume pre-filter"
            )
            return []

        # Cap OHLCV evaluations to prevent rate limit exhaustion
        ohlcv_candidates = pre_filtered[:MAX_OHLCV_CANDIDATES]
        logger.info(
            f"{Colors.INFO}[Scanner]{Colors.RESET} "
            f"{len(pre_filtered)} pairs passed volume pre-filter, "
            f"running TA on top {len(ohlcv_candidates)}..."
        )

        # Step 3: Full evaluation with OHLCV + indicators on top candidates
        opportunities = []
        batch_size = 5  # OHLCV is a public endpoint with lenient rate limits
        for i in range(0, len(ohlcv_candidates), batch_size):
            batch = ohlcv_candidates[i:i + batch_size]
            tasks = [self._evaluate_pair(pair) for pair in batch]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for pair, result in zip(batch, results):
                if isinstance(result, Exception):
                    logger.debug(f"Scanner: skip {pair}: {result}", exc_info=result)
                elif result is not None:
                    opportunities.append(result)

            # Rate limit courtesy -- Kraken allows ~1 call/3s
            if i + batch_size < len(ohlcv_candidates):
                await asyncio.sleep(3.0)

        # Step 4: Apply quality filters
        filtered = [
            opp for opp in opportunities
            if opp.spread_pct <= self.MAX_SPREAD_PCT
            and opp.atr_pct >= self.MIN_ATR_PCT
            and opp.score >= self.MIN_SCORE
        ]

        # Sort by score descending
        filtered.sort(key=lambda x: x.score, reverse=True)
        top = filtered[:self._top_n]

        if top:
            logger.info(
                f"\n{Colors.INFO}[Scanner]{Colors.RESET} "
                f"Scanned {len(candidates)} pairs -> "
                f"{len(pre_filtered)} viable -> "
                f"{len(filtered)} passed TA filters -> top {len(top)}:"
            )
            for opp in top:
                logger.info(
                    f" {Colors.SUBTREE}{opp.pair}: score={opp.score:.0f}/100 "
                    f"[{opp.signal.upper()}] "
                    f"@ ${opp.current_price:,.4f} "
                    f"spread={opp.spread_pct:.3f}% "
                    f"vol=${opp.volume_usd_24h:,.0f} "
                    f"atr={opp.atr_pct:.2f}%"
                )
        else:
            logger.info(
                f"{Colors.INFO}[Scanner]{Colors.RESET} "
                f"Scanned {len(candidates)} pairs -> "
                f"{len(pre_filtered)} viable -> "
                f"no strong opportunities this cycle"
            )

        return top

    async def _pre_filter_by_volume(
        self, candidates: List[str],
    ) -> List[str]:
        """Quick pre-filter using bulk ticker fetch (single API call).

        Fetches all tickers at once, then filters for minimum volume,
        reasonable spread, and valid price data. Returns candidates sorted
        by 24h USD volume descending.
        """
        try:
            # Single bulk API call -- returns all tickers at once
            all_tickers = await self._exchange.fetch_tickers()

            if not all_tickers:
                logger.warning(
                    f"{Colors.WARNING}[Scanner]{Colors.RESET} "
                    f"Bulk ticker fetch returned empty"
                )
                return []

            # Cache all tickers so _evaluate_pair() can reuse them
            # instead of making redundant per-pair get_market_data() calls.
            self._ticker_cache = dict(all_tickers)

            candidate_set = set(candidates)
            scored = []

            for symbol, ticker in all_tickers.items():
                if symbol not in candidate_set:
                    continue

                try:
                    bid = ticker.get('bid')
                    ask = ticker.get('ask')
                    last = ticker.get('last')
                    base_volume = ticker.get('baseVolume') or ticker.get('volume') or 0

                    # Skip pairs with missing/zero prices
                    if not last or last <= 0:
                        continue
                    if not bid or bid <= 0 or not ask or ask <= 0:
                        continue

                    # Estimate 24h USD volume
                    vol_usd = float(base_volume) * float(last)

                    # Check minimum volume
                    if vol_usd < self._min_volume_usd:
                        continue

                    # Check spread isn't absurd
                    spread = (float(ask) - float(bid)) / float(last) * 100
                    if spread > 1.0:
                        continue

                    scored.append((symbol, vol_usd))
                except (TypeError, ValueError, ZeroDivisionError):
                    continue

            # Sort by volume descending (highest liquidity first)
            scored.sort(key=lambda x: x[1], reverse=True)
            return [s[0] for s in scored]

        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[Scanner]{Colors.RESET} "
                f"Pre-filter failed: {e}"
            )
            return []

    async def _evaluate_pair(self, pair: str) -> Optional[PairOpportunity]:
        """Evaluate a single pair with technical indicators.

        Uses cached ticker data from _pre_filter_by_volume() to avoid
        redundant per-pair API calls. Only fetches OHLCV (one call per pair).

        Args:
            pair: Trading pair symbol (e.g., 'ADA/USD').

        Returns:
            PairOpportunity or None if data unavailable.
        """
        try:
            # Use cached ticker data from bulk fetch (populated by
            # _pre_filter_by_volume). Falls back to per-pair API call
            # only on cache miss, which should not happen in normal flow.
            cached_ticker = self._ticker_cache.get(pair)
            if cached_ticker:
                current_price = float(cached_ticker.get('last', 0))
                bid = float(cached_ticker.get('bid', 0))
                ask = float(cached_ticker.get('ask', 0))
                base_volume = float(
                    cached_ticker.get('baseVolume')
                    or cached_ticker.get('volume')
                    or 0
                )
            else:
                # Cache miss fallback -- should rarely happen
                trading_pair = TradingPair.from_symbol(pair)
                market_data = await self._exchange.get_market_data(trading_pair)
                current_price = float(market_data.last.value)
                bid = float(market_data.bid.value)
                ask = float(market_data.ask.value)
                base_volume = float(market_data.volume.value)

            if current_price <= 0:
                return None

            spread_pct = ((ask - bid) / current_price * 100)
            volume_usd_24h = base_volume * current_price

            # Fetch OHLCV for quick indicators
            ohlcv = await self._exchange.fetch_ohlcv(pair, '4h', limit=60)
            if not ohlcv or len(ohlcv) < 30:
                return None

            closes = [c[4] for c in ohlcv]
            highs = [c[2] for c in ohlcv]
            lows = [c[3] for c in ohlcv]
            volumes = [c[5] for c in ohlcv]

            # Compute quick indicators. Pull learning-tuned periods from
            # the ParameterStore so the scanner agrees with the main
            # analysis path on indicator configuration.
            if self._param_store is not None:
                try:
                    rsi_period = int(self._param_store.get_float('technical.rsi.period', 14))
                    macd_fast = int(self._param_store.get_float('technical.macd.fast', 12))
                    macd_slow = int(self._param_store.get_float('technical.macd.slow', 26))
                    macd_sig_period = int(
                        self._param_store.get_float('technical.macd.signal_period', 9)
                    )
                    atr_period = int(self._param_store.get_float('technical.atr.period', 14))
                except Exception:
                    rsi_period, macd_fast, macd_slow, macd_sig_period, atr_period = (
                        14, 12, 26, 9, 14,
                    )
            else:
                rsi_period, macd_fast, macd_slow, macd_sig_period, atr_period = (
                    14, 12, 26, 9, 14,
                )
            rsi_result = compute_rsi(closes, period=rsi_period)
            macd_result = compute_macd(
                closes, fast=macd_fast, slow=macd_slow, signal_period=macd_sig_period,
            )
            atr_result = compute_atr(highs, lows, closes, period=atr_period)
            vol_result = compute_volume_analysis(volumes)

            rsi_val = rsi_result.value if rsi_result else 50.0
            rsi_signal = rsi_result.signal if rsi_result else 'neutral'
            macd_signal = macd_result.signal if macd_result else 'neutral'
            atr_val = atr_result.value if atr_result else 0
            atr_pct = (atr_val / current_price * 100) if atr_val and current_price > 0 else 0
            vol_ratio = vol_result.details.get('volume_ratio', 1.0) if vol_result else 1.0

            # ----------------------------------------------------------
            # Scoring system (0-100)
            # ----------------------------------------------------------
            score = 50.0  # base score

            # Signal alignment bonus (+/- 20). This is a long-only bot, so
            # bearish alignment is NOT an opportunity -- we cannot exploit
            # it. Score rewards bullish conditions and penalises bearish
            # ones, with neutral as the baseline.
            signals = [rsi_signal, macd_signal]
            bullish = sum(1 for s in signals if s == 'bullish')
            bearish = sum(1 for s in signals if s == 'bearish')
            neutral = len(signals) - bullish - bearish
            if bullish == 2:
                score += 20  # strong bullish alignment
            elif bullish == 1 and bearish == 0:
                score += 10  # partial bullish (one bullish, one neutral)
            elif bullish == 1 and bearish == 1:
                score -= 5   # mixed signals
            elif bearish == 1 and neutral == 1:
                score -= 5   # partial bearish
            elif bearish == 2:
                score -= 15  # strong bearish -- NOT an opportunity for longs

            # Volume confirmation (+/- 15)
            if vol_ratio >= 2.0:
                score += 15  # volume surge -- something is happening
            elif vol_ratio >= 1.3:
                score += 10  # above average
            elif vol_ratio >= 1.0:
                score += 5
            elif vol_ratio < 0.5:
                score -= 10  # dead volume

            # RSI extremes bonus
            if rsi_val <= 30:
                score += 12  # oversold -- high-probability buy zone
            elif rsi_val >= 70:
                score += 5   # overbought -- potential sell
            elif 45 <= rsi_val <= 55:
                score -= 3   # no momentum

            # MACD crossover bonus -- only BULLISH histogram crossovers
            # earn the bonus. compute_macd flags *both* directions as
            # ``crossover=True``; a bearish cross is not an opportunity
            # for a long-only scanner.
            if macd_result and macd_result.details.get('crossover'):
                if macd_signal == 'bullish':
                    score += 12
                elif macd_signal == 'bearish':
                    score -= 8

            # Spread penalty
            if spread_pct > 0.3:
                score -= 8
            elif spread_pct > 0.15:
                score -= 4

            # Volatility: need enough for profit but not crazy
            if 1.0 <= atr_pct <= 5.0:
                score += 5   # sweet spot for swing trading
            elif atr_pct > 8.0:
                score -= 8   # too volatile / risky
            elif atr_pct < 0.3:
                score -= 8   # too tight for profit after fees

            # Liquidity bonus (higher volume = more trustworthy)
            if volume_usd_24h >= 10_000_000:
                score += 5   # highly liquid
            elif volume_usd_24h >= 1_000_000:
                score += 2

            # Clamp to 0-100
            score = max(0.0, min(100.0, score))

            # Determine overall signal from indicators
            if bullish > bearish:
                overall_signal = 'bullish'
            elif bearish > bullish:
                overall_signal = 'bearish'
            else:
                overall_signal = 'neutral'

            return PairOpportunity(
                pair=pair,
                score=round(score, 1),
                signal=overall_signal,
                current_price=current_price,
                spread_pct=round(spread_pct, 4),
                volume_usd_24h=round(volume_usd_24h, 2),
                volume_ratio=round(vol_ratio, 2),
                atr_pct=round(atr_pct, 2),
                rsi=round(rsi_val, 2) if rsi_result else None,
                macd_signal=macd_signal,
                details={
                    'rsi': rsi_val,
                    'macd_crossover': macd_result.details.get('crossover') if macd_result else False,
                    'volume_surge': vol_ratio >= 2.0,
                },
            )

        except Exception as e:
            logger.debug(f"Scanner error for {pair}: {e}")
            return None
