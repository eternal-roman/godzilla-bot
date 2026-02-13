"""AI Decision Engine using xAI Grok for trading decisions.

This is the brain of GodzillaBot. It takes technical analysis data, portfolio
state, and market context, then asks Grok to make an informed trading decision.

Returns structured decisions: BUY/SELL/HOLD with confidence, reasoning,
suggested position size, stop loss, and take profit levels.
"""

import json
import logging
import os
import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional
from decimal import Decimal
from datetime import datetime

from openai import AsyncOpenAI

from godzillabot.config import AIConfig
from godzillabot.constants import Colors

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
    """Context provided to the AI for decision-making."""
    pair: str
    current_price: float
    indicators: Dict[str, Any]
    portfolio_value_usd: float
    cash_available_usd: float
    current_position_size: float  # quantity held, 0 if none
    current_position_entry: float  # entry price, 0 if none
    current_pnl_pct: float  # unrealized P&L %, 0 if no position
    fee_break_even_pct: float  # minimum move needed to cover round-trip fees
    recent_trades: List[Dict[str, Any]] = field(default_factory=list)


class AIDecisionEngine:
    """Uses xAI Grok to make intelligent trading decisions."""

    SYSTEM_PROMPT = """You are a professional cryptocurrency trading analyst. You analyze technical indicators, market conditions, and portfolio context to make precise trading decisions.

RULES:
1. You MUST respond with valid JSON only - no markdown, no explanation outside JSON.
2. Be conservative - only recommend BUY when multiple indicators align.
3. Always account for trading fees. The fee_break_even_pct tells you the minimum price move needed just to cover round-trip fees. Don't buy if expected move is smaller.
4. Never risk more than the suggested position sizing allows.
5. If already holding a position, only recommend SELL if exit signals are clear. Don't churn.
6. Confidence must honestly reflect your certainty. 0.5 = coin flip, 0.8+ = strong conviction.
7. For stop_loss_pct, use ATR-based levels. Typical crypto: 3-8% from entry.
8. For take_profit_pct, target at least 2:1 reward-to-risk ratio vs stop loss.

RESPONSE FORMAT (JSON only):
{
    "action": "BUY" | "SELL" | "HOLD",
    "confidence": 0.0-1.0,
    "reasoning": "brief explanation of why",
    "suggested_size_pct": 0.0-1.0,
    "stop_loss_pct": 0.01-0.20,
    "take_profit_pct": 0.02-0.50,
    "urgency": "low" | "normal" | "high",
    "risk_score": 0.0-1.0
}"""

    def __init__(self, config: AIConfig):
        self._config = config
        self._enabled = config.enabled
        api_key = os.getenv(config.api_key_env, '')

        if not api_key:
            logger.warning(f"AI API key not found in env var {config.api_key_env}")
            self._enabled = False

        self._client = AsyncOpenAI(
            api_key=api_key or 'not-set',
            base_url=config.base_url,
        ) if api_key else None
        self._model = config.model
        self._timeout = config.request_timeout
        self._temperature = config.temperature

    def _build_prompt(self, context: MarketContext) -> str:
        """Build the analysis prompt from market context."""
        # Format indicators for readability
        ind_lines = []
        indicators = context.indicators
        if 'rsi' in indicators:
            rsi = indicators['rsi']
            ind_lines.append(f"  RSI({rsi.details.get('period', 14)}): {rsi.value} [{rsi.signal}]"
                           f"{' OVERBOUGHT' if rsi.details.get('overbought') else ''}"
                           f"{' OVERSOLD' if rsi.details.get('oversold') else ''}")
        if 'macd' in indicators:
            macd = indicators['macd']
            ind_lines.append(f"  MACD: {macd.details.get('macd', 0):.6f} "
                           f"Signal: {macd.details.get('signal_line', 0):.6f} "
                           f"Hist: {macd.details.get('histogram', 0):.6f} [{macd.signal}]"
                           f"{' CROSSOVER' if macd.details.get('crossover') else ''}")
        if 'atr' in indicators:
            atr_val = indicators['atr']
            atr_pct = (atr_val / context.current_price * 100) if context.current_price > 0 else 0
            ind_lines.append(f"  ATR: ${atr_val:.4f} ({atr_pct:.2f}% of price)")
        if 'donchian_20' in indicators:
            dc = indicators['donchian_20']
            ind_lines.append(f"  Donchian(20): Upper={dc['upper']:.4f} Middle={dc['middle']:.4f} Lower={dc['lower']:.4f}")
        if 'donchian_55' in indicators:
            dc = indicators['donchian_55']
            ind_lines.append(f"  Donchian(55): Upper={dc['upper']:.4f} Middle={dc['middle']:.4f} Lower={dc['lower']:.4f}")

        indicator_text = "\n".join(ind_lines) if ind_lines else "  No indicators available"

        # Position status
        if context.current_position_size > 0:
            pos_text = (f"  Holding {context.current_position_size} units @ ${context.current_position_entry:.4f}\n"
                       f"  Unrealized P&L: {context.current_pnl_pct:+.2f}%")
        else:
            pos_text = "  No current position"

        prompt = f"""TRADING PAIR: {context.pair}
CURRENT PRICE: ${context.current_price:.8f}

TECHNICAL INDICATORS:
{indicator_text}

PORTFOLIO:
  Total Value: ${context.portfolio_value_usd:,.2f}
  Cash Available: ${context.cash_available_usd:,.2f}

POSITION:
{pos_text}

FEES:
  Round-trip break-even: {context.fee_break_even_pct:.3f}%

Analyze the above data and provide your trading decision as JSON."""

        return prompt

    async def analyze(self, context: MarketContext) -> AIDecision:
        """Get AI trading decision for a market context.

        Args:
            context: MarketContext with all relevant data.

        Returns:
            AIDecision with the recommended action.
        """
        if not self._enabled or not self._client:
            return self._safe_hold(context.pair, "AI engine disabled or no API key")

        prompt = self._build_prompt(context)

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

            raw = response.choices[0].message.content.strip()

            # Parse JSON response (handle potential markdown wrapping)
            if raw.startswith('```'):
                raw = raw.split('\n', 1)[1] if '\n' in raw else raw[3:]
                raw = raw.rsplit('```', 1)[0]
            raw = raw.strip()

            data = json.loads(raw)

            decision = AIDecision(
                action=data.get('action', 'HOLD').upper(),
                confidence=max(0.0, min(1.0, float(data.get('confidence', 0.5)))),
                reasoning=data.get('reasoning', 'No reasoning provided'),
                pair=context.pair,
                suggested_size_pct=max(0.0, min(1.0, float(data.get('suggested_size_pct', 0.0)))),
                stop_loss_pct=data.get('stop_loss_pct'),
                take_profit_pct=data.get('take_profit_pct'),
                urgency=data.get('urgency', 'normal'),
                risk_score=max(0.0, min(1.0, float(data.get('risk_score', 0.5)))),
            )

            # Validate action
            if decision.action not in ('BUY', 'SELL', 'HOLD'):
                decision.action = 'HOLD'
                decision.confidence = 0.0
                decision.reasoning = f"Invalid action '{data.get('action')}' returned by AI"

            logger.info(
                f"{Colors.INFO}[AI]{Colors.RESET} "
                f"{context.pair}: {decision.action} "
                f"(confidence={decision.confidence:.0%}, risk={decision.risk_score:.2f})"
            )
            if decision.action != 'HOLD':
                logger.info(
                    f"{Colors.INFO}[AI]{Colors.RESET} "
                    f"Reasoning: {decision.reasoning}"
                )

            return decision

        except json.JSONDecodeError as e:
            logger.error(f"{Colors.ERROR}[AI]{Colors.RESET} Failed to parse response: {e}")
            return self._safe_hold(context.pair, f"JSON parse error: {e}")
        except asyncio.TimeoutError:
            logger.error(f"{Colors.ERROR}[AI]{Colors.RESET} Request timed out")
            return self._safe_hold(context.pair, "AI request timed out")
        except Exception as e:
            logger.error(f"{Colors.ERROR}[AI]{Colors.RESET} Error: {e}")
            return self._safe_hold(context.pair, f"AI error: {e}")

    def _safe_hold(self, pair: str, reason: str) -> AIDecision:
        """Return a safe HOLD decision when AI fails."""
        return AIDecision(
            action='HOLD', confidence=0.0, reasoning=reason,
            pair=pair, suggested_size_pct=0.0,
        )
