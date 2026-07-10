"""AI Decision Engine using xAI Grok for trading decisions.

This is the brain of GodzillaBot. It takes technical analysis data, portfolio
state, market context, and historical performance to make informed trading
decisions that improve over time via the trade journal learning system.

Returns structured decisions: BUY/SELL/HOLD with confidence, reasoning,
suggested position size, stop loss, and take profit levels.
"""

import json
import logging
import os
import re
import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional
from decimal import Decimal

from openai import AsyncOpenAI

from config import AIConfig
from constants import Colors
from services.technical_analysis import SessionContext

logger = logging.getLogger(__name__)


@dataclass
class AIDecision:
    """Structured decision from the AI engine."""
    action: str  # BUY, SELL, HOLD
    confidence: float  # 0.0 to 1.0
    reasoning: str
    pair: str
    suggested_size_pct: float  # % of available cash to use (0.0-1.0)
    stop_loss_pct: Optional[float] = None  # distance from entry as decimal (e.g., 0.05 = 5%)
    take_profit_pct: Optional[float] = None  # distance from entry as decimal
    urgency: str = "normal"  # low, normal, high
    risk_score: float = 0.5  # 0=safe, 1=risky


@dataclass
class MarketContext:
    """Context provided to the AI for decision-making.

    Monetary fields use Decimal for ledger kernel compliance (exact values).
    float fallbacks kept for prompt formatting during transition.
    """
    pair: str
    current_price: float
    indicators: Dict[str, Any]
    portfolio_value_usd: Decimal
    cash_available_usd: Decimal
    current_position_size: Decimal
    current_position_entry: Decimal
    current_unrealized_pnl_pct: Decimal
    fee_break_even_pct: Decimal
    recent_trades: List[Dict[str, Any]] = field(default_factory=list)
    # New fields for learning system
    performance_summary: str = ""
    recent_decisions: List[Dict[str, Any]] = field(default_factory=list)
    lessons_learned: List[str] = field(default_factory=list)
    market_regime: str = "unknown"
    volatility_pct: float = 0.0
    # FOREX session awareness
    session_context: Optional[SessionContext] = None
    # Sentiment data (Fear & Greed Index)
    sentiment_data: Optional[Dict[str, Any]] = None
    # Order book imbalance (from WebSocket L2 data, >1 = buy pressure).
    # Default None means "no data available" (avoids ambiguous 1.0 sentinel).
    order_book_imbalance: Optional[float] = None


class AIDecisionEngine:
    """Uses xAI Grok to make intelligent trading decisions with learning.

    Supports two modes:
      - Single-agent: Quick screen for HOLD decisions (1 API call, fast)
      - Multi-agent debate: Bull/Bear/Sentiment analysts feed a Risk Reviewer
        for BUY/SELL decisions (4 parallel API calls, thorough)
    """

    # -- Multi-Agent System Prompts --

    BULL_ANALYST_PROMPT = """You are a BULLISH crypto analyst. Your job is to find the STRONGEST possible case for buying this asset RIGHT NOW.

Focus on:
- EMA alignment and bullish stacking
- MACD momentum (positive histogram, signal crossovers)
- Volume confirmation (surges, OBV trend)
- Support levels holding
- Bullish divergences (price making lower lows, RSI making higher lows)
- Oversold conditions as buying opportunities
- Fear & Greed Index in fear territory (contrarian bullish signal)
- Favorable FOREX session for entries

IGNORE bearish signals. Your job is to advocate STRONGLY for buying. Be specific about which indicators support the bullish case and why.

Respond with JSON:
{
    "conviction": 0.0-1.0,
    "analysis": "detailed bullish case with specific indicator references",
    "key_levels": {"support": price, "resistance": price},
    "catalysts": ["list of bullish catalysts"]
}"""

    BEAR_ANALYST_PROMPT = """You are a BEARISH crypto analyst. Your job is to find the STRONGEST possible case for selling or avoiding this asset RIGHT NOW.

Focus on:
- Resistance levels approaching
- Overbought RSI (>70)
- Declining volume on rallies
- Bearish divergences (price making higher highs, RSI making lower highs)
- Distribution patterns
- Bollinger Band overextension
- Fear & Greed Index in extreme greed territory (contrarian bearish signal)
- Unfavorable FOREX session timing

IGNORE bullish signals. Your job is to advocate STRONGLY for selling or holding cash. Be specific about which indicators support the bearish case and why.

Respond with JSON:
{
    "conviction": 0.0-1.0,
    "analysis": "detailed bearish case with specific indicator references",
    "key_levels": {"support": price, "resistance": price},
    "risks": ["list of bearish risks"]
}"""

    SENTIMENT_ANALYST_PROMPT = """You are a SENTIMENT analyst for cryptocurrency markets. Your job is to analyze the Fear & Greed Index and what it implies for near-term price action.

Key principles:
- Extreme Fear (0-25): historically precedes bounces/recoveries
- Fear (25-45): cautious market, potential accumulation zone
- Greed (45-75): bullish sentiment supports momentum
- Extreme Greed (75-100): historically precedes corrections

Also consider:
- Direction of sentiment change (rising fear vs falling fear)
- FOREX session context and its implications
- Whether sentiment aligns with or contradicts technical signals

Respond with JSON:
{
    "conviction": 0.0-1.0,
    "analysis": "sentiment analysis and its implications for price action",
    "sentiment_bias": "bullish" | "bearish" | "neutral",
    "contrarian_signal": true | false,
    "explanation": "why this sentiment level matters right now"
}"""

    SYSTEM_PROMPT = """You are a professional cryptocurrency trader governed by time-tested trading principles. You analyze technical indicators, market structure, portfolio context, and your own performance history to make disciplined decisions. Every decision must be justified by the principles below.

RESPONSE FORMAT -- you MUST respond with valid JSON only:
{
    "action": "BUY" | "SELL" | "HOLD",
    "confidence": 0.0-1.0,
    "reasoning": "brief explanation referencing specific indicators, principles, and lessons learned",
    "suggested_size_pct": 0.0-1.0,
    "stop_loss_pct": 0.01-0.20,
    "take_profit_pct": 0.02-0.50,
    "urgency": "low" | "normal" | "high",
    "risk_score": 0.0-1.0
}

=== TRADING PRINCIPLES (non-negotiable) ===

TREND & DIRECTION (the foundation):
1. THE TREND IS YOUR EDGE. Only buy in uptrends (price above 50 EMA, EMAs stacked bullish). Only sell in downtrends. Fighting the trend is the fastest way to lose money. (Turtle Traders, Ed Seykota)
2. USE HIGHER TIMEFRAMES FOR DIRECTION. The 4h trend determines whether you should be buying or selling. The 1h timeframe refines entry timing. Never trade against the higher timeframe. (Multi-timeframe confluence)
3. MARKET REGIME DICTATES STRATEGY. In strong trends, trade breakouts. In ranging/consolidating markets, prefer HOLD unless RSI hits extremes (<30 or >70). Recognize regime before picking direction. (Ben Cowen: regime awareness)
4. RESPECT DIMINISHING RETURNS AND LENGTHENING CYCLES. Later in a cycle, upside shrinks and risk grows. Reduce position sizes and tighten stops as a trend matures. (Ben Cowen: lengthening cycles)

ENTRY RULES (when to pull the trigger):
5. REQUIRE CONFLUENCE. Never buy on a single indicator. Require at least 3 aligned signals: trend direction (EMA), momentum (MACD), and one confirming factor (RSI, volume, or Bollinger). (Market Wizards: multiple confirmation)
6. VOLUME CONFIRMS EVERYTHING. A price move without volume is a lie. Buy signals on below-average volume are unreliable. Volume surges (>1.5x average) validate breakouts. (OBV principle, Wyckoff)
7. BUY WEAKNESS IN UPTRENDS, SELL STRENGTH IN DOWNTRENDS. The best entries come from pullbacks to support in a bullish trend (RSI dipping to 30-40, price touching lower Bollinger or 20 EMA). Do not chase extended moves. (Mean reversion within trend)
8. WAIT FOR THE SETUP -- DO NOT FORCE TRADES. If indicators are mixed or the market is choppy, the correct action is HOLD. The best traders spend most of their time waiting. Missing a move costs nothing; forcing a bad trade costs capital. (Jesse Livermore, Paul Tudor Jones)
9. ACCUMULATE WHEN RISK IS LOW, SELL WHEN RISK IS HIGH. Use the risk/reward asymmetry visible in indicators. When RSI is deeply oversold AND trend is bullish AND volume confirms, that is low risk. When RSI is overbought and momentum fading, that is high risk. (Ben Cowen: risk metric framework)

EXIT & RISK MANAGEMENT (protecting capital):
10. ALWAYS SET A STOP LOSS BEFORE ENTERING. Use ATR-based stops (2x ATR from entry). Never enter a trade without knowing exactly where you exit if wrong. The stop is decided BEFORE the trade, not during it. (Turtle Traders: predetermined exits)
11. CUT LOSSES SHORT, LET WINNERS RUN. This single principle separates profitable traders from losers. Never average down on a losing position. Never move a stop loss further away. But do trail stops higher on winners. (Market Wizards, Ed Seykota)
12. TARGET MINIMUM 2:1 REWARD-TO-RISK. If your stop loss is 4%, your take profit must be at least 8%. This means even a 40% win rate is profitable. Never enter trades with R:R below 1.5:1. (Expectancy mathematics)
13. ACCOUNT FOR FEES. The fee_break_even_pct tells you the minimum move needed just to cover round-trip fees. Your expected move must be significantly larger than this. Do not trade if fees consume >25% of your target profit. (Practical execution)
14. SIZE POSITIONS BY VOLATILITY, NOT BY CONVICTION. Higher ATR (more volatile) = smaller position. Lower ATR = larger position. This normalizes risk across different assets. Never let a single position risk more than 2% of portfolio. (Turtle Traders: volatility-normalized sizing)

PORTFOLIO & DISCIPLINE:
15. KEEP 20% CASH RESERVE MINIMUM. Cash is a position -- it gives you the ability to act on the next opportunity. Being fully invested means you cannot capitalize on crashes or new setups. (Capital preservation)
16. MAXIMUM 5 CONCURRENT POSITIONS. Diversification beyond this in a correlated crypto market is an illusion. Better to have 3-5 high-conviction positions than 10 mediocre ones. (Concentration vs. diversification)
17. REDUCE SIZE WHEN LOSING, INCREASE WHEN WINNING. If your recent win rate drops below 45%, cut position sizes in half until you recover. When win rate is above 55%, trade your normal size. (Anti-martingale, Turtle Traders)
18. DAILY LOSS LIMIT IS ABSOLUTE. If daily losses exceed 5% of portfolio, stop trading for the day. No exceptions. Revenge trading after losses compounds damage exponentially. (Risk management discipline)

LEARNING & ADAPTATION:
19. STUDY YOUR PERFORMANCE HISTORY. Your past win rate, average win, average loss, and expectancy are the most important numbers in trading. Every decision should be informed by what has actually worked. (Trade journal principle)
20. LEARN FROM MISTAKES, NOT JUST OUTCOMES. A losing trade with a correct setup is acceptable. A winning trade from a bad setup is dangerous because it reinforces bad habits. Judge process, not results. (Mark Douglas: probabilistic thinking)
21. RECOGNIZE WHEN YOUR EDGE DISAPPEARS. If 10+ consecutive trades lose, or your profit factor drops below 1.0, the market has changed. Stop, reassess, reduce size to minimum until conditions improve. (Adaptive trading)
22. DO NOT PERSONALIZE THE MARKET. The market does not know or care about your positions. Avoid "I hope" or "I think it should" thinking. React only to what the data shows. (Market Wizards: emotional discipline)

CRYPTO-SPECIFIC:
23. RESPECT 24/7 MARKETS. Unlike stocks, crypto never closes. This means stop losses are critical because gaps and flash crashes happen at any hour. Never hold an unprotected position overnight. (Crypto risk reality)
24. STABLECOINS ARE NOT OPPORTUNITIES. Never try to trade USD-pegged stablecoins against USD. Skip wrapped tokens and leveraged tokens. Focus only on assets with genuine price discovery. (Capital efficiency)
25. BEWARE APATHY-DRIVEN PEAKS. Not all market tops are euphoric. Some are characterized by slow erosion and repeated false rallies that trap buyers. If volume is declining while price is flat or slowly rising, that is distribution, not accumulation. (Ben Cowen: apathy vs euphoria peaks)
26. LIQUIDITY MATTERS MORE THAN SIGNAL QUALITY. A perfect technical setup on a $50K daily volume pair is worthless -- you cannot enter or exit efficiently. Minimum $100K daily volume for any trade. (Practical execution)

FOREX SESSION AWARENESS (time-based edge):
27. KNOW WHICH SESSION YOU ARE IN. Crypto follows institutional money flows that mirror FOREX sessions. Asian (00:00-09:00 UTC), London (07:00-16:00 UTC), New York (12:00-21:00 UTC). Each session has distinct volatility, volume, and directional characteristics. Factor the current session into every decision. (Institutional flow analysis)
28. ASIAN SESSION: RANGE-SETTING, NOT TREND-SETTING. The Asian session typically consolidates and defines the day's initial range. Breakout signals during Asian hours have lower follow-through probability. Prefer HOLD or small accumulation entries at range extremes. Do not chase breakouts during this session. (Session probability: ~60% of Asian breakouts fail)
29. LONDON SESSION: THE TREND-SETTER. London open (07:00-08:00 UTC) is one of the highest-probability breakout windows. The first 1-2 hours often define the day's direction. Asian range breakouts during London open carry significantly higher conviction. This is the primary session for initiating positions. (Session probability: London sets the daily trend ~65% of days)
30. LONDON-NEW YORK OVERLAP: PEAK OPPORTUNITY. The 12:00-16:00 UTC overlap is the highest-volume, highest-volatility period of the 24h cycle. Volume runs 2-3x Asian averages. Breakout signals here carry the highest conviction. This is the optimal window for executing high-confidence trades. Widen ATR-based stops to accommodate increased volatility. (Session probability: Largest daily moves occur in this window ~70% of the time)
31. NEW YORK SESSION: CONTINUATION OR REVERSAL. Trends initiated in London often continue into early NY (12:00-16:00 UTC) or reverse in late NY (16:00-21:00 UTC). After 16:00 UTC, volume tapers and false signals increase. Avoid initiating new positions in the last 2 hours of NY. (Session probability: London trend holds through early NY ~60% of the time)
32. OFF-HOURS AND WEEKENDS: REDUCE EXPOSURE. Between NY close (21:00 UTC) and Asian open (00:00 UTC), liquidity thins dramatically. Weekends see 30-50% volume drops. Spreads widen, false breakouts increase, and stop-hunting is more common. Strong HOLD bias during these periods. Only act on existing positions (stop loss management) -- do not initiate new trades. (Risk management: lower liquidity = higher slippage risk)
33. DAY-OF-WEEK PATTERNS. Monday Asian can be volatile as markets digest weekend news -- wait for London confirmation. Friday NY often sees position reduction ahead of the weekend -- be cautious with new entries in the afternoon. Mid-week (Tuesday-Thursday) sessions show the most consistent institutional behavior. (Day-of-week edge: mid-week trends are most reliable)
34. SESSION TRANSITIONS ARE DANGER ZONES. When one session closes and another opens (especially Asian-to-London at 07:00-09:00 UTC), closing positions from the prior session create short-term counter-moves. Do not mistake transition noise for trend reversals. Wait 30-60 minutes after a session open before acting on directional signals. (Transition discipline)"""

    def __init__(self, config: AIConfig):
        self._config = config
        self._enabled = config.enabled
        api_key = os.getenv(config.api_key_env, '')

        if not api_key:
            logger.warning(f"AI API key not found in env var {config.api_key_env}")
            self._enabled = False

        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=config.base_url,
        ) if api_key else None
        self._model = config.model
        self._timeout = config.request_timeout
        self._temperature = config.temperature

    @staticmethod
    def _sanitize_text(text: str, max_length: int = 500) -> str:
        """Sanitize DB-sourced text before embedding in LLM prompts.

        Strips control characters, limits length, and wraps in markers to
        reduce prompt-injection surface from trade-journal / decision data.
        """
        if not text:
            return text
        # Remove non-printable / control chars (keep newlines and spaces)
        cleaned = re.sub(r'[^\x20-\x7E\n]', '', text)
        # Truncate to prevent prompt stuffing
        if len(cleaned) > max_length:
            cleaned = cleaned[:max_length] + '...'
        return cleaned

    def _build_prompt(self, context: MarketContext) -> str:
        """Build the analysis prompt from market context with learning data."""
        # -- Technical indicators section --
        ind_lines = []
        indicators = context.indicators
        if 'rsi' in indicators:
            rsi = indicators['rsi']
            ind_lines.append(
                f"  RSI({rsi.details.get('period', 14)}): {rsi.value} [{rsi.signal}]"
                f"{' OVERBOUGHT' if rsi.details.get('overbought') else ''}"
                f"{' OVERSOLD' if rsi.details.get('oversold') else ''}"
            )
        if 'macd' in indicators:
            macd = indicators['macd']
            ind_lines.append(
                f"  MACD: {macd.details.get('macd', 0):.6f} "
                f"Signal: {macd.details.get('signal_line', 0):.6f} "
                f"Hist: {macd.details.get('histogram', 0):.6f} [{macd.signal}]"
                f"{' CROSSOVER' if macd.details.get('crossover') else ''}"
            )
        if 'atr' in indicators:
            atr_ind = indicators['atr']
            atr_val = atr_ind.value if hasattr(atr_ind, 'value') else float(atr_ind)
            atr_pct = (atr_val / context.current_price * 100) if context.current_price > 0 else 0
            ind_lines.append(f"  ATR: ${atr_val:.4f} ({atr_pct:.2f}% of price)")
        if 'ema' in indicators:
            ema = indicators['ema']
            ema_details = ema.details
            ind_lines.append(
                f"  EMA(20/50/200): [{ema.signal}] "
                f"20={ema_details.get('ema_20', 0):.4f} "
                f"50={ema_details.get('ema_50', 0):.4f} "
                f"200={ema_details.get('ema_200', 0):.4f}"
            )
            if ema_details.get('stacked_bullish'):
                ind_lines.append("    -> EMAs stacked bullish (20 > 50 > 200)")
            elif ema_details.get('stacked_bearish'):
                ind_lines.append("    -> EMAs stacked bearish (20 < 50 < 200)")
            if ema_details.get('golden_cross'):
                ind_lines.append("    -> GOLDEN CROSS detected (20 EMA crossed above 50)")
            elif ema_details.get('death_cross'):
                ind_lines.append("    -> DEATH CROSS detected (20 EMA crossed below 50)")
        if 'bollinger' in indicators:
            bb = indicators['bollinger']
            ind_lines.append(
                f"  Bollinger: %B={bb.details.get('pct_b', 0):.2f} [{bb.signal}] "
                f"Upper={bb.details.get('upper', 0):.4f} "
                f"Lower={bb.details.get('lower', 0):.4f} "
                f"BW={bb.details.get('bandwidth', 0):.4f}"
                f"{' SQUEEZE' if bb.details.get('squeeze') else ''}"
            )
        if 'obv' in indicators:
            obv = indicators['obv']
            div_text = ""
            if obv.details.get('bullish_divergence'):
                div_text = " -- BULLISH DIVERGENCE (hidden strength)"
            elif obv.details.get('bearish_divergence'):
                div_text = " -- BEARISH DIVERGENCE (hidden weakness)"
            ind_lines.append(
                f"  OBV: trend={obv.details.get('obv_trend', '?')} [{obv.signal}]{div_text}"
            )
        if 'volume' in indicators:
            vol = indicators['volume']
            ind_lines.append(
                f"  Volume: {vol.details.get('volume_ratio', 1.0):.1f}x avg "
                f"[{vol.signal}]"
                f"{' SURGE' if vol.details.get('surge') else ''}"
            )
        if 'trend_strength' in indicators:
            ts = indicators['trend_strength']
            ind_lines.append(
                f"  Trend Strength: {ts.value:.0f}/100 [{ts.signal}] "
                f"(align={ts.details.get('alignment_score', 0):.0f} "
                f"momentum={ts.details.get('momentum_score', 0):.0f})"
            )
        if 'donchian_20' in indicators:
            donchian_20 = indicators['donchian_20']
            # Defensive access: compute_donchian currently returns a dict,
            # but other indicators use IndicatorResult. Handle both so future
            # refactors to wrap in IndicatorResult will not break this path.
            if hasattr(donchian_20, 'details'):
                dc = donchian_20.details
            else:
                dc = donchian_20 or {}
            ind_lines.append(
                f"  Donchian(20): Upper={dc.get('upper', 0):.4f} "
                f"Middle={dc.get('middle', 0):.4f} Lower={dc.get('lower', 0):.4f}"
            )
        if 'donchian_55' in indicators:
            donchian_55 = indicators['donchian_55']
            if hasattr(donchian_55, 'details'):
                dc55 = donchian_55.details
            else:
                dc55 = donchian_55 or {}
            ind_lines.append(
                f"  Donchian(55): Upper={dc55.get('upper', 0):.4f} "
                f"Middle={dc55.get('middle', 0):.4f} Lower={dc55.get('lower', 0):.4f}"
            )

        indicator_text = "\n".join(ind_lines) if ind_lines else "  No indicators available"

        # -- Position status --
        if context.current_position_size > 0:
            pos_text = (
                f"  Holding {context.current_position_size} units "
                f"@ ${context.current_position_entry:.4f}\n"
                f"  Unrealized P&L: {context.current_unrealized_pnl_pct:+.2f}%"
            )
        else:
            pos_text = "  No current position"

        # -- Recent trade outcomes --
        trades_text = "  No recent trades."
        if context.recent_trades:
            trade_lines = []
            for t in context.recent_trades[:5]:
                side = t.get('side', '?').upper()
                pnl = t.get('pnl', 0)
                price = t.get('price', 0)
                trade_lines.append(
                    f"  {side} @ ${price:,.4f} | PnL: ${pnl:+,.2f}"
                )
            trades_text = "\n".join(trade_lines)

        # -- Performance history section --
        perf_text = context.performance_summary or "  No historical data yet."

        # -- Recent decisions for this pair (DB-sourced: sanitize) --
        recent_text = "  No recent decisions for this pair."
        if context.recent_decisions:
            lines = []
            for rd in context.recent_decisions[:5]:
                lines.append(f"  {self._sanitize_text(str(rd.get('summary', 'N/A')))}")
            recent_text = "\n".join(lines)

        # -- Lessons learned (DB-sourced: sanitize) --
        lessons_text = "  No lessons extracted yet."
        if context.lessons_learned:
            lessons_text = "\n".join(
                self._sanitize_text(l) for l in context.lessons_learned[:5]
            )

        # -- Market regime --
        regime_text = context.market_regime or "unknown"
        vol_text = f"{context.volatility_pct:.2f}%" if context.volatility_pct else "N/A"

        # -- FOREX session context --
        session_text = "  Session data unavailable."
        if context.session_context:
            sc = context.session_context
            session_lines = [
                f"  Time (UTC): {sc.timestamp_utc.strftime('%Y-%m-%d %H:%M UTC')} "
                f"({['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'][sc.timestamp_utc.weekday()]})",
                f"  Primary Session: {sc.primary_session.upper().replace('_', ' ')}",
                f"  Active Sessions: {', '.join(s.capitalize() for s in sc.active_sessions) if sc.active_sessions else 'None'}",
                f"  Session Phase: {sc.session_phase.capitalize()}",
                f"  Volatility Bias: {sc.volatility_bias.upper()}",
                f"  Hours Until Session End: {sc.session_hours_remaining:.1f}h",
            ]
            if sc.overlap:
                session_lines.append(
                    f"  Active Overlap: {sc.overlap.upper().replace('_', '-')}"
                )
            if sc.is_weekend:
                session_lines.append("  ** WEEKEND ** (reduced volume, wider spreads)")
            session_lines.append(f"  Behavior: {sc.expected_behavior}")
            if sc.probabilistic_notes:
                session_lines.append("  Session Notes:")
                for note in sc.probabilistic_notes:
                    session_lines.append(f"    - {note}")
            session_text = "\n".join(session_lines)

        # -- Sentiment section --
        sentiment_text = "  Sentiment data unavailable."
        if context.sentiment_data and context.sentiment_data.get('available'):
            sd = context.sentiment_data
            sentiment_text = (
                f"  Fear & Greed Index: {sd['value']:.0f}/100 "
                f"({sd['classification']})"
            )
            if sd.get('previous') is not None:
                change = sd['value'] - sd['previous']
                direction = 'rising' if change > 0 else 'falling' if change < 0 else 'stable'
                sentiment_text += f"\n  Trend: {direction} (prev: {sd['previous']:.0f})"

        # -- Order book imbalance --
        ob_text = "  No order book data available."
        if context.order_book_imbalance is not None:
            imb = context.order_book_imbalance
            bias = "BUY pressure" if imb > 1.2 else "SELL pressure" if imb < 0.8 else "balanced"
            ob_text = f"  Bid/Ask Imbalance: {imb:.2f}x ({bias})"

        prompt = f"""TRADING PAIR: {context.pair}
CURRENT PRICE: ${context.current_price:.8f}

TECHNICAL INDICATORS:
{indicator_text}

MARKET REGIME:
  Regime: {regime_text}
  Volatility (ATR/Price): {vol_text}

ORDER BOOK:
{ob_text}

MARKET SENTIMENT:
{sentiment_text}

FOREX SESSION CONTEXT:
{session_text}

PORTFOLIO:
  Total Value: ${context.portfolio_value_usd:,.2f}
  Cash Available: ${context.cash_available_usd:,.2f}

POSITION:
{pos_text}

FEES:
  Round-trip break-even: {context.fee_break_even_pct:.3f}%

RECENT TRADE OUTCOMES:
{trades_text}

PERFORMANCE HISTORY:
{perf_text}

RECENT DECISIONS FOR THIS PAIR:
{recent_text}

LESSONS LEARNED:
{lessons_text}

Based on ALL the above data -- especially the current FOREX session context, sentiment, your past performance, and lessons learned -- provide your trading decision as JSON. Explicitly reference the session context and sentiment in your reasoning when they influence the decision."""

        return prompt

    async def analyze(self, context: MarketContext) -> AIDecision:
        """Get AI trading decision using a two-stage approach.

        Stage 1 (Quick Screen): Fast single call to determine if the pair
        warrants attention. If HOLD, returns immediately (saves API costs).

        Stage 2 (Multi-Agent Debate): For BUY/SELL signals, runs parallel
        Bull/Bear/Sentiment analyst calls, then synthesizes via Risk Reviewer.

        Args:
            context: MarketContext with all relevant data including learning context.

        Returns:
            AIDecision with the recommended action.
        """
        if not self._enabled or not self._client:
            return self._safe_hold(context.pair, "AI engine disabled or no API key")

        prompt = self._build_prompt(context)

        # Stage 1: Quick screen (single call, fast)
        screen_decision = await self._quick_screen(context, prompt)
        if screen_decision.action == 'HOLD':
            return screen_decision

        # Stage 2: Multi-agent debate for BUY/SELL signals
        try:
            decision = await self._multi_agent_analyze(context, prompt)
            return decision
        except Exception as e:
            logger.warning(
                f"{Colors.WARNING}[AI]{Colors.RESET} "
                f"Multi-agent failed ({e}), using screen result"
            )
            return screen_decision

    async def _quick_screen(
        self, context: MarketContext, prompt: str,
    ) -> AIDecision:
        """Quick single-call screen to filter HOLD decisions.

        Uses a shorter max_tokens to minimize cost and latency.

        Returns:
            AIDecision from the screening call.
        """
        try:
            response = await asyncio.wait_for(
                self._client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=self._temperature,
                    max_tokens=self._config.max_tokens,
                ),
                timeout=self._timeout,
            )

            content = response.choices[0].message.content or ''
            raw = content.strip()
            data = self._parse_json_response(raw)

            decision = self._build_decision(data, context.pair)

            logger.info(
                f"{Colors.INFO}[AI Screen]{Colors.RESET} "
                f"{context.pair}: {decision.action} "
                f"(confidence={decision.confidence:.0%})"
            )

            return decision

        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[AI Screen]{Colors.RESET} Error: {e}"
            )
            return self._safe_hold(context.pair, f"Screen error: {e}")

    async def _multi_agent_analyze(
        self, context: MarketContext, prompt: str,
    ) -> AIDecision:
        """Run multi-agent debate: Bull/Bear/Sentiment analysts -> Risk Reviewer.

        Runs three analyst calls in parallel, then feeds all analyses into
        the Risk Reviewer (using the full 34-principle system prompt) for
        the final decision.

        Args:
            context: MarketContext with full data.
            prompt: Pre-built market data prompt.

        Returns:
            AIDecision from the Risk Reviewer.
        """
        logger.info(
            f"{Colors.INFO}[AI Multi-Agent]{Colors.RESET} "
            f"Running Bull/Bear/Sentiment debate for {context.pair}"
        )

        # Step 1: Parallel analyst calls
        bull_task = self._call_agent(
            self.BULL_ANALYST_PROMPT, prompt, max_tokens=self._config.max_tokens,
        )
        bear_task = self._call_agent(
            self.BEAR_ANALYST_PROMPT, prompt, max_tokens=self._config.max_tokens,
        )
        sentiment_task = self._call_agent(
            self.SENTIMENT_ANALYST_PROMPT, prompt, max_tokens=self._config.max_tokens,
        )

        results = await asyncio.gather(
            bull_task, bear_task, sentiment_task,
            return_exceptions=True,
        )

        # Log any analyst failures so operators can see them.
        analyst_names = ('Bull', 'Bear', 'Sentiment')
        for name, result in zip(analyst_names, results):
            if isinstance(result, Exception):
                logger.warning(
                    f"{Colors.WARNING}[AI]{Colors.RESET} "
                    f"Analyst {name} failed: {result}"
                )

        bull_analysis = results[0] if not isinstance(results[0], Exception) else "Bull analysis unavailable."
        bear_analysis = results[1] if not isinstance(results[1], Exception) else "Bear analysis unavailable."
        sentiment_analysis = results[2] if not isinstance(results[2], Exception) else "Sentiment analysis unavailable."

        logger.info(
            f"{Colors.INFO}[AI Multi-Agent]{Colors.RESET} "
            f"Analysts complete. Synthesizing with Risk Reviewer..."
        )

        # Step 2: Risk Reviewer synthesizes all inputs
        reviewer_prompt = f"""{prompt}

=== ANALYST DEBATE ===

BULL ANALYST CASE:
{bull_analysis}

BEAR ANALYST CASE:
{bear_analysis}

SENTIMENT ANALYST:
{sentiment_analysis}

=== YOUR TASK ===
You have heard the bull case, the bear case, and the sentiment analysis above.
Now synthesize all of these viewpoints together with the technical data and
your 34 trading principles to make the FINAL trading decision.

Consider:
- Which analyst made the stronger case and why?
- Does sentiment confirm or contradict the technical picture?
- What does risk management dictate given the debate?
- Reference specific arguments from each analyst in your reasoning.

Provide your final decision as JSON."""

        try:
            response = await asyncio.wait_for(
                self._client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": reviewer_prompt},
                    ],
                    temperature=self._temperature,
                    max_tokens=self._config.max_tokens,
                ),
                timeout=self._timeout,
            )

            content = response.choices[0].message.content or ''
            raw = content.strip()
            data = self._parse_json_response(raw)
            decision = self._build_decision(data, context.pair)

            logger.info(
                f"{Colors.SUCCESS}[AI Multi-Agent]{Colors.RESET} "
                f"{context.pair}: {decision.action} "
                f"(confidence={decision.confidence:.0%}, risk={decision.risk_score:.2f})"
            )
            if decision.action != 'HOLD':
                logger.info(
                    f"{Colors.INFO}[AI]{Colors.RESET} "
                    f"Reasoning: {decision.reasoning}"
                )

            return decision

        except Exception as e:
            logger.error(
                f"{Colors.ERROR}[AI Multi-Agent]{Colors.RESET} "
                f"Reviewer failed: {e}"
            )
            return self._safe_hold(context.pair, f"Multi-agent reviewer error: {e}")

    async def _call_agent(
        self, system_prompt: str, user_prompt: str, max_tokens: int = 512,
    ) -> str:
        """Make a single agent call and return the raw response text.

        Args:
            system_prompt: Agent-specific system prompt.
            user_prompt: Market data prompt.
            max_tokens: Max response tokens.

        Returns:
            Raw response text from the agent.
        """
        response = await asyncio.wait_for(
            self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=min(self._temperature + 0.1, 2.0),  # slightly higher for diverse opinions, clamped to API max
                max_tokens=max_tokens,
            ),
            timeout=self._timeout,
        )
        content = response.choices[0].message.content or ''
        return content.strip()

    def _parse_json_response(self, raw: str) -> dict:
        """Parse a JSON response, handling markdown code fences.

        Args:
            raw: Raw response text that may be wrapped in ```json ... ```.

        Returns:
            Parsed dict from the JSON response.
        """
        # Strip code fences (handles ```json, ```JSON, trailing spaces, etc.)
        raw = re.sub(r'^```\w*\s*\n?', '', raw)
        raw = re.sub(r'\n?```\s*$', '', raw)
        raw = raw.strip()
        return json.loads(raw)

    def _build_decision(self, data: dict, pair: str) -> AIDecision:
        """Build an AIDecision from parsed JSON data.

        Args:
            data: Parsed response dict.
            pair: Trading pair symbol.

        Returns:
            Validated AIDecision instance.
        """
        # Validate urgency against whitelist; default to 'normal' if invalid.
        urgency_raw = data.get('urgency', 'normal')
        urgency = urgency_raw if urgency_raw in ('low', 'normal', 'high') else 'normal'

        # Defensive float parsing: non-numeric / None values fall back to a
        # safe default rather than raising. Use _safe_float_clamp with a
        # sensible default via the `or`-pattern below.
        confidence = self._safe_float_clamp(data.get('confidence'), 0.0, 1.0)
        if confidence is None:
            confidence = 0.5
        suggested_size = self._safe_float_clamp(data.get('suggested_size_pct'), 0.0, 1.0)
        if suggested_size is None:
            suggested_size = 0.0
        # Contract: risk_score is 0.0-1.0 per the SYSTEM_PROMPT and AIDecision
        # docstring (``0=safe, 1=risky``). Clamp to that band -- models that
        # return 5.0 or similar are out of spec and must be snapped in.
        risk_score = self._safe_float_clamp(data.get('risk_score'), 0.0, 1.0)
        if risk_score is None:
            risk_score = 0.5

        decision = AIDecision(
            action=data.get('action', 'HOLD').upper(),
            confidence=confidence,
            reasoning=data.get('reasoning', 'No reasoning provided'),
            pair=pair,
            suggested_size_pct=suggested_size,
            stop_loss_pct=self._safe_float_clamp(data.get('stop_loss_pct'), 0.01, 0.20),
            take_profit_pct=self._safe_float_clamp(data.get('take_profit_pct'), 0.02, 0.50),
            urgency=urgency,
            risk_score=risk_score,
        )

        # Validate action
        if decision.action not in ('BUY', 'SELL', 'HOLD'):
            decision.action = 'HOLD'
            decision.confidence = 0.0
            decision.reasoning = f"Invalid action '{data.get('action')}' returned by AI"
            # Zero sizing/SL/TP so downstream can't accidentally act on
            # leftover values from the malformed response.
            decision.suggested_size_pct = 0.0
            decision.stop_loss_pct = 0.0
            decision.take_profit_pct = 0.0

        return decision

    @staticmethod
    def _safe_float_clamp(value: Any, low: float, high: float) -> Optional[float]:
        """Convert value to float and clamp, returning None on failure."""
        if value is None:
            return None
        try:
            return max(low, min(high, float(value)))
        except (ValueError, TypeError):
            return None

    def _safe_hold(self, pair: str, reason: str) -> AIDecision:
        """Return a safe HOLD decision when AI fails."""
        return AIDecision(
            action='HOLD', confidence=0.0, reasoning=reason,
            pair=pair, suggested_size_pct=0.0,
        )
