"""Kraken exchange adapter implementation using CCXT."""

import asyncio
import warnings
import time
import threading
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from contextlib import asynccontextmanager

import ccxt.async_support as ccxt

from core.value_objects import TradingPair, Price, Quantity
from core.entities import MarketData

logger = logging.getLogger(__name__)


class KrakenAssetMapper:
    """Maps Kraken asset naming conventions."""

    KRAKEN_TO_STANDARD = {
        'XXBT': 'BTC', 'XBT': 'BTC',
        'XETH': 'ETH', 'XADA': 'ADA',
        'ZUSD': 'USD', 'ZEUR': 'EUR',
    }

    STANDARD_TO_KRAKEN = {v: k for k, v in KRAKEN_TO_STANDARD.items()}

    @classmethod
    def to_kraken(cls, asset: str) -> str:
        if asset == 'BTC':
            return 'XBT'
        return cls.STANDARD_TO_KRAKEN.get(asset, asset)

    @classmethod
    def from_kraken(cls, asset: str) -> str:
        base_asset = asset.split('.')[0]
        return cls.KRAKEN_TO_STANDARD.get(base_asset, base_asset)

    @classmethod
    def parse_balance_asset(cls, asset: str) -> tuple:
        parts = asset.split('.')
        base = cls.from_kraken(parts[0])
        suffix = parts[1] if len(parts) > 1 else ''
        return base, suffix


class KrakenExchangeAdapter:
    """Adapter for Kraken exchange using CCXT."""

    def __init__(self, api_key: str, api_secret: str, timeout: float = 30.0):
        self._api_key = api_key
        self._api_secret = self._fix_base64_padding(api_secret)
        self._exchange = None
        self._initialized = False
        self._closed = False
        self._timeout = timeout
        # threading.Lock (not asyncio.Lock) is intentional: CCXT calls
        # _generate_nonce synchronously, so we need a sync-compatible lock.
        # The critical section is sub-microsecond so event-loop blocking is negligible.
        self._nonce_lock = threading.Lock()
        self._last_nonce = 0

    def _fix_base64_padding(self, secret: str) -> str:
        import base64
        secret = secret.strip()
        try:
            base64.b64decode(secret, validate=True)
            return secret
        except Exception:
            if len(secret) % 4 != 0:
                secret += "=" * (4 - (len(secret) % 4))
            try:
                base64.b64decode(secret, validate=True)
                return secret
            except Exception:
                logger.error(
                    "API secret is not valid base64. Check your KRAKEN_SECRET_KEY."
                )
                raise ValueError(
                    "Invalid Kraken API secret: not valid base64 encoding"
                )

    def _is_nonce_error(self, e: Exception) -> bool:
        """Detect Kraken 'Invalid nonce' errors via exception type and message."""
        invalid_nonce_cls = getattr(ccxt, 'InvalidNonce', tuple())
        if invalid_nonce_cls and isinstance(e, invalid_nonce_cls):
            return True
        return "Invalid nonce" in str(e)

    def _generate_nonce(self) -> int:
        """Generate a monotonically increasing nonce using nanosecond precision.

        Kraken requires each nonce to be strictly greater than the last one
        the server saw for this API key.  Using nanoseconds ensures our
        nonces exceed any prior client's counter regardless of what precision
        (milliseconds, microseconds, or nanoseconds) it used.
        """
        with self._nonce_lock:
            current_nonce = time.time_ns()
            if current_nonce <= self._last_nonce:
                current_nonce = self._last_nonce + 1
            self._last_nonce = current_nonce
            return current_nonce

    async def initialize(self, require_auth: bool = True) -> None:
        if self._initialized:
            return
        try:
            # Kraken REST rate limits (Pro tier): max counter 20, decays 1/sec.
            # CCXT rateLimit is min ms between requests — 1000ms (1/sec) matches
            # the Pro decay rate. We use 1500ms for safety margin.
            # See: https://docs.kraken.com/api/docs/guides/spot-rest-ratelimits
            self._exchange = ccxt.kraken({
                'apiKey': self._api_key,
                'secret': self._api_secret,
                'enableRateLimit': True,
                'rateLimit': 1500,
                'options': {
                    'adjustForTimeDifference': True,
                    'nonce': self._generate_nonce,
                },
            })
            # Load markets (public endpoint -- always required)
            await asyncio.wait_for(self._exchange.load_markets(), timeout=self._timeout)

            # Verify auth with balance fetch (retry on nonce error)
            if self._api_key and self._api_secret:
                auth_ok = False
                max_attempts = 3
                for attempt in range(max_attempts):
                    try:
                        await asyncio.wait_for(
                            self._exchange.fetch_balance(), timeout=self._timeout,
                        )
                        logger.info("[Exchange] Kraken initialized (authenticated)")
                        auth_ok = True
                        break
                    except Exception as auth_err:
                        if self._is_nonce_error(auth_err) and attempt < max_attempts - 1:
                            logger.warning("[Exchange] Nonce rejected, retrying...")
                            await asyncio.sleep(2 ** attempt)
                            continue
                        if self._is_nonce_error(auth_err):
                            logger.error(
                                "[Exchange] Persistent nonce error. "
                                "Generate a new API key in Kraken settings, or "
                                "increase the nonce window on the existing key: "
                                "Kraken > Settings > API > Edit key > Nonce Window."
                            )
                        if require_auth:
                            raise
                        logger.warning(
                            f"[Exchange] Auth failed ({auth_err}). Public endpoints only."
                        )
                        break

            self._initialized = True
        except Exception as e:
            logger.error(f"[Exchange] Failed to initialize: {e}")
            await self._cleanup()
            raise

    async def _cleanup(self) -> None:
        if self._exchange and not self._closed:
            try:
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", category=ResourceWarning)
                    await self._exchange.close()
            except Exception:
                pass
            finally:
                self._exchange = None
                self._closed = True
                self._initialized = False

    async def close(self) -> None:
        if not self._closed:
            await self._cleanup()
            await asyncio.sleep(0.1)

    def _ensure_initialized(self):
        if not self._initialized or self._closed or not self._exchange:
            raise RuntimeError("Kraken adapter not initialized. Call initialize() first.")

    async def get_balance(self, currency: Optional[str] = None) -> Dict[str, float]:
        """Get account balances."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(2 ** attempt)
                balances = await asyncio.wait_for(
                    self._exchange.fetch_balance(), timeout=self._timeout
                )
                result = {}
                # Kraken suffixes: '' = spot, 'S' = staked, 'M' = margin,
                # 'F' = funding, 'B' = bonus.  We keep each category
                # under a distinct key so balances are never silently merged.
                _SUFFIX_KEY = {
                    '': None,       # spot balance uses bare asset name
                    'S': 'staked',
                    'M': 'margin',
                    'F': 'funding',
                    'B': 'bonus',
                }
                for asset, amount in balances.get('total', {}).items():
                    if isinstance(amount, (int, float)) and amount > 0:
                        # Defensive: CCXT may have already normalized the key,
                        # so only attempt suffix parsing when a '.' is present.
                        if '.' in asset:
                            base, suffix = KrakenAssetMapper.parse_balance_asset(asset)
                        else:
                            base = KrakenAssetMapper.from_kraken(asset)
                            suffix = ''
                        if suffix in _SUFFIX_KEY:
                            suffix_label = _SUFFIX_KEY[suffix]
                            asset_key = f"{base}.{suffix_label}" if suffix_label else base
                            result[asset_key] = result.get(asset_key, 0.0) + float(amount)
                if currency:
                    return {currency: result.get(currency, 0.0)}
                return result
            except Exception as e:
                if self._is_nonce_error(e) and attempt < max_retries - 1:
                    await asyncio.sleep(2 ** (attempt + 1))
                    continue
                raise

    async def get_market_data(self, pair: TradingPair) -> MarketData:
        """Get current market data for a trading pair."""
        self._ensure_initialized()
        symbol = f"{pair.base}/{pair.quote}"
        ticker = await asyncio.wait_for(
            self._exchange.fetch_ticker(symbol), timeout=self._timeout
        )
        if not ticker:
            raise ValueError(f"No ticker data for {symbol}")
        for fld in ('bid', 'ask', 'last'):
            if ticker.get(fld) is None:
                raise ValueError(f"Missing {fld} in ticker for {symbol}")
        ts = datetime.now(timezone.utc)
        if ticker.get('timestamp'):
            try:
                ts = datetime.fromtimestamp(ticker['timestamp'] / 1000, tz=timezone.utc)
            except (TypeError, ValueError):
                pass
        last = float(ticker['last'])
        vol = ticker.get('baseVolume')
        if vol is None:
            vol = ticker.get('volume')
        if vol is None:
            vol = 0
        return MarketData(
            pair=pair, timestamp=ts,
            bid=Price(ticker['bid']), ask=Price(ticker['ask']), last=Price(last),
            volume=Quantity(vol),
            high_24h=Price(ticker.get('high') or last),
            low_24h=Price(ticker.get('low') or last),
            vwap_24h=Price(ticker.get('vwap') or last),
        )

    async def fetch_mid_price(self, symbol: str) -> float:
        """Bid/ask mid from public ticker (reference for slippage checks)."""
        self._ensure_initialized()
        ticker = await asyncio.wait_for(
            self._exchange.fetch_ticker(symbol), timeout=self._timeout,
        )
        bid = ticker.get('bid')
        ask = ticker.get('ask')
        last = ticker.get('last')
        if bid and ask and float(bid) > 0 and float(ask) > 0:
            return (float(bid) + float(ask)) / 2.0
        if last:
            return float(last)
        raise ValueError(f"No usable price in ticker for {symbol}")

    async def execute_slippage_capped_remainder(
        self,
        symbol: str,
        side: str,
        amount: float,
        max_slippage_pct: float,
    ) -> Dict[str, Any]:
        """Market fill, or IOC limit at worst acceptable price when slippage cap set.

        When ``max_slippage_pct`` <= 0, submits a plain market order.
        """
        self._ensure_initialized()
        if amount <= 0:
            raise ValueError(f"Invalid amount: {amount}")
        side_l = side.lower()
        if max_slippage_pct <= 0:
            return await self.create_order(
                symbol=symbol, type='market', side=side_l, amount=amount,
            )
        ref = await self.fetch_mid_price(symbol)
        tol = max_slippage_pct / 100.0
        if side_l == 'buy':
            cap_price = ref * (1.0 + tol)
            try:
                cap_price = float(self._exchange.price_to_precision(symbol, cap_price))
            except Exception as prec_err:
                logger.warning(
                    f"[Order] price_to_precision failed for {symbol}: {prec_err}; using raw value"
                )
            return await self.create_order(
                symbol=symbol, type='limit', side='buy', amount=amount,
                price=cap_price, params={'timeInForce': 'IOC'},
            )
        floor_price = ref * (1.0 - tol)
        try:
            floor_price = float(self._exchange.price_to_precision(symbol, floor_price))
        except Exception as prec_err:
            logger.warning(
                f"[Order] price_to_precision failed for {symbol}: {prec_err}; using raw value"
            )
        return await self.create_order(
            symbol=symbol, type='limit', side='sell', amount=amount,
            price=floor_price, params={'timeInForce': 'IOC'},
        )

    async def fetch_ledgers(
        self,
        ledger_type: Optional[str] = None,
        start: Optional[int] = None,
        end: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Kraken Ledgers (trade/deposit/withdrawal/staking) — Phase 4 recon feed."""
        self._ensure_initialized()
        params: Dict[str, Any] = {}
        if ledger_type:
            params['type'] = ledger_type
        if start is not None:
            params['start'] = str(start)
        if end is not None:
            params['end'] = str(end)
        try:
            raw = await asyncio.wait_for(
                self._exchange.private_post_ledgers(params),
                timeout=self._timeout,
            )
            if isinstance(raw, dict) and 'result' in raw:
                return raw['result'] if isinstance(raw['result'], dict) else {}
            return raw if isinstance(raw, dict) else {}
        except Exception as e:
            logger.warning(f"[Ledgers] fetch failed: {e}")
            return {}

    async def fetch_trade_volume(
        self, pair: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch 30-day volume and fee rates (Kraken TradeVolume).

        Shape matches ``kraken volume -o json`` / private TradeVolume.
        Returns a dict with volume, fees, fees_maker (may be empty on failure).
        """
        self._ensure_initialized()
        params: Dict[str, Any] = {}
        if pair:
            # CCXT/Kraken often want altname; pass through for callers
            params['pair'] = pair
        try:
            raw = await asyncio.wait_for(
                self._exchange.private_post_tradevolume(params),
                timeout=self._timeout,
            )
            # CCXT may wrap under 'result'
            if isinstance(raw, dict) and 'result' in raw:
                return raw['result'] if isinstance(raw['result'], dict) else raw
            return raw if isinstance(raw, dict) else {}
        except AttributeError:
            # Fallback method name variants across CCXT versions
            try:
                raw = await asyncio.wait_for(
                    self._exchange.request('TradeVolume', 'private', 'POST', params),
                    timeout=self._timeout,
                )
                if isinstance(raw, dict) and 'result' in raw:
                    return raw['result'] if isinstance(raw['result'], dict) else raw
                return raw if isinstance(raw, dict) else {}
            except Exception as e:
                logger.warning(f"[Fees] TradeVolume unavailable: {e}")
                return {}
        except Exception as e:
            logger.warning(f"[Fees] TradeVolume fetch failed: {e}")
            return {}

    async def create_order(
        self, symbol: str, type: str, side: str, amount: float,
        price: Optional[float] = None, params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create an order on the exchange with nonce-error retry."""
        self._ensure_initialized()
        kraken_params = params or {}
        # Prefer fee in quote for stable accounting (kraken-cli oflags fciq)
        if 'oflags' not in kraken_params and 'fee_in_quote' not in kraken_params:
            # CCXT Kraken: fciq via params if supported
            existing = kraken_params.get('oflags', '')
            if 'fciq' not in str(existing):
                kraken_params = {**kraken_params, 'oflags': (f"{existing},fciq" if existing else 'fciq')}
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(2 ** attempt)
                order = await asyncio.wait_for(
                    self._exchange.create_order(
                        symbol=symbol, type=type, side=side, amount=amount,
                        price=price, params=kraken_params,
                    ),
                    timeout=self._timeout,
                )
                logger.info(
                    f"[Order] {type} {side} {amount} {symbol} | id={order.get('id')}"
                )
                return order
            except Exception as e:
                if self._is_nonce_error(e) and attempt < max_retries - 1:
                    logger.warning(
                        f"[Order] Nonce error on attempt {attempt + 1}, retrying: {e}"
                    )
                    continue
                raise

    async def create_limit_order(
        self, symbol: str, side: str, amount: float, price: float,
        post_only: bool = True,
    ) -> Dict[str, Any]:
        """Create a limit order with optional post-only flag.

        Post-only (maker) orders are cancelled if they would immediately cross
        the spread, guaranteeing maker fee rates.

        Args:
            symbol: Trading pair (e.g., 'BTC/USD').
            side: 'buy' or 'sell'.
            amount: Order quantity in base currency.
            price: Limit price in quote currency.
            post_only: If True, order is cancelled if it would take liquidity.

        Returns:
            CCXT order dict with id, status, filled, remaining, etc.
        """
        params = {}
        if post_only:
            params['postOnly'] = True
        return await self.create_order(
            symbol=symbol, type='limit', side=side,
            amount=amount, price=price, params=params,
        )

    async def create_limit_order_with_timeout(
        self, symbol: str, side: str, amount: float, price: float,
        timeout_sec: float = 30.0, poll_interval: float = 2.0,
        fallback_to_market: bool = False,
        max_market_slippage_pct: float = 0.0,
    ) -> Dict[str, Any]:
        """Place a limit order and wait for fill, with timeout and fallback.

        Places a post-only limit order and polls for completion. On timeout,
        cancels any unfilled remainder and optionally falls back to a market
        order for the remaining quantity.

        Args:
            symbol: Trading pair.
            side: 'buy' or 'sell'.
            amount: Order quantity in base currency.
            price: Limit price.
            timeout_sec: Max seconds to wait for fill.
            poll_interval: Seconds between status checks.
            fallback_to_market: If True, fill remainder via market order on timeout.

        Returns:
            Dict with combined fill info: 'id', 'filled', 'remaining',
            'average', 'status', 'order_type' ('limit' or 'market_fallback').
        """
        self._ensure_initialized()
        if amount <= 0 or price <= 0:
            raise ValueError(f"Invalid order params: amount={amount}, price={price}")
        order = await self.create_limit_order(symbol, side, amount, price, post_only=True)
        order_id = order.get('id')

        if not order_id:
            # Order was rejected immediately (e.g., post-only crossed spread)
            logger.warning(
                "[Order] Limit order rejected (no id), likely post-only cross"
            )
            if fallback_to_market:
                mo = await self.execute_slippage_capped_remainder(
                    symbol, side, amount, max_market_slippage_pct,
                )
                mo['order_type'] = 'market_fallback'
                return mo
            order['order_type'] = 'limit'
            order['status'] = order.get('status', 'canceled')
            return order

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            await asyncio.sleep(poll_interval)
            try:
                status = await self.fetch_order(order_id, symbol)
                filled = status.get('filled', 0) or 0
                remaining = status.get('remaining')
                if remaining is None:
                    remaining = max(0.0, amount - filled) if filled else amount
                order_status = status.get('status', 'open')

                if order_status == 'closed':
                    # Fully filled
                    status['order_type'] = 'limit'
                    logger.info(
                        f"[Order] Limit filled: {filled} {symbol} @ avg {status.get('average', price)}"
                    )
                    return status

                if order_status == 'canceled':
                    # Cancelled externally or post-only rejection
                    status['order_type'] = 'limit'
                    return status

            except Exception as e:
                logger.debug(f"Order poll error: {e}")

        # Timeout reached -- cancel remaining
        try:
            final_status = await self.fetch_order(order_id, symbol)
            filled = final_status.get('filled', 0) or 0
            remaining = final_status.get('remaining', 0) or 0

            if final_status.get('status') == 'open' and remaining > 0:
                await self.cancel_order(order_id, symbol)
                logger.info(
                    f"[Order] Limit timeout: filled {filled}/{amount}, cancelled remainder"
                )

            # Use CCXT-standard status vocabulary ('closed' when fully filled,
            # 'canceled' otherwise) rather than the non-standard 'partial' so
            # downstream consumers can match on a known set. Partial fills are
            # already visible via ``filled`` / ``remaining``.
            if remaining == 0 and filled > 0:
                result_status = 'closed'
            elif filled > 0:
                result_status = 'canceled'  # partially filled then cancelled
            else:
                result_status = 'canceled'
            result = {
                'id': order_id,
                'filled': filled,
                'remaining': remaining,
                'average': final_status.get('average') or price,
                'status': result_status,
                'partial_fill': filled > 0 and remaining > 0,
                'order_type': 'limit',
                'fee': final_status.get('fee', {}),
            }

            # Fallback: market or IOC limit capped by max_market_slippage_pct
            if fallback_to_market and remaining > 0:
                market_order = await self.execute_slippage_capped_remainder(
                    symbol, side, remaining, max_market_slippage_pct,
                )
                market_filled_raw = market_order.get('filled')
                market_filled = market_filled_raw if market_filled_raw is not None else remaining
                market_avg = market_order.get('average') or market_order.get('price', price)

                # Compute blended average price
                total_filled = filled + market_filled
                if total_filled > 0:
                    blended_avg = (
                        (filled * (final_status.get('average') or price))
                        + (market_filled * market_avg)
                    ) / total_filled
                else:
                    blended_avg = price

                # Sum fees from both limit and market legs, but only when
                # they are denominated in the same currency. If mismatched,
                # fall back to the entry-side (limit) fee alone to avoid
                # adding costs across currencies.
                limit_fee_obj = final_status.get('fee', {}) or {}
                market_fee_obj = market_order.get('fee', {}) or {}
                limit_fee = limit_fee_obj.get('cost', 0) or 0
                market_fee = market_fee_obj.get('cost', 0) or 0
                limit_fee_ccy = limit_fee_obj.get('currency')
                market_fee_ccy = market_fee_obj.get('currency')
                if limit_fee_ccy and market_fee_ccy and limit_fee_ccy != market_fee_ccy:
                    logger.warning(
                        f"[Order] Fee currency mismatch on fallback: "
                        f"limit={limit_fee_ccy} market={market_fee_ccy}; "
                        f"using limit-leg fee only"
                    )
                    total_fee_cost = limit_fee
                    fee_currency = limit_fee_ccy
                else:
                    total_fee_cost = limit_fee + market_fee
                    fee_currency = limit_fee_ccy or market_fee_ccy or ''
                result = {
                    'id': order_id,
                    'filled': total_filled,
                    'remaining': 0,
                    'average': blended_avg,
                    'status': 'closed',
                    'order_type': 'market_fallback',
                    'limit_filled': filled,
                    'market_filled': market_filled,
                    'fee': {'cost': total_fee_cost, 'currency': fee_currency},
                }
                logger.info(
                    f"[Order] Market fallback: {market_filled} {symbol} filled, "
                    f"blended avg ${blended_avg:,.4f}"
                )

            return result

        except Exception as e:
            logger.error(f"[Order] Timeout cleanup error: {e}")
            # Best-effort fetch of last-known fill status so we don't
            # silently discard partial fills that happened before the error.
            last_filled = 0
            last_avg = price
            last_remaining = amount
            last_fee: Dict[str, Any] = {}
            try:
                last = await self.fetch_order(order_id, symbol)
                last_filled = last.get('filled') or 0
                last_remaining = last.get('remaining')
                if last_remaining is None:
                    last_remaining = max(0.0, amount - last_filled)
                last_avg = last.get('average') or price
                last_fee = last.get('fee') or {}
            except Exception:
                pass
            return {
                'id': order_id,
                'filled': last_filled,
                'remaining': last_remaining,
                'average': last_avg,
                'status': 'error',
                'order_type': 'limit',
                'fee': last_fee,
            }

    async def fetch_order(
        self, order_id: str, symbol: str,
    ) -> Dict[str, Any]:
        """Fetch the current status of an order.

        Args:
            order_id: Exchange order ID.
            symbol: Trading pair symbol.

        Returns:
            CCXT order dict with status, filled, remaining, average, etc.
        """
        self._ensure_initialized()
        return await asyncio.wait_for(
            self._exchange.fetch_order(order_id, symbol),
            timeout=self._timeout,
        )

    async def cancel_order(
        self, order_id: str, symbol: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cancel an open order.

        Args:
            order_id: Exchange order ID to cancel.
            symbol: Trading pair symbol (optional for Kraken but recommended).

        Returns:
            CCXT cancellation response.
        """
        self._ensure_initialized()
        result = await asyncio.wait_for(
            self._exchange.cancel_order(order_id, symbol),
            timeout=self._timeout,
        )
        logger.info(
            f"[Order] Cancelled order {order_id}"
        )
        return result

    async def fetch_open_orders(
        self, symbol: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch all open orders, optionally filtered by symbol.

        Args:
            symbol: Trading pair to filter by, or None for all.

        Returns:
            List of CCXT order dicts.
        """
        self._ensure_initialized()
        return await asyncio.wait_for(
            self._exchange.fetch_open_orders(symbol),
            timeout=self._timeout,
        )

    async def cancel_all_orders(
        self, symbol: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Cancel all open orders for a symbol (or all symbols).

        Args:
            symbol: Trading pair, or None for all.

        Returns:
            List of cancellation responses.
        """
        self._ensure_initialized()
        return await asyncio.wait_for(
            self._exchange.cancel_all_orders(symbol),
            timeout=self._timeout,
        )

    async def create_orders_batch(
        self, orders: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Place multiple orders in a single API call (Kraken batch add).

        Uses CCXT's ``create_orders()`` to submit all orders atomically in
        one request, which is dramatically faster than placing them one by one
        when deploying multi-level grid strategies.

        Args:
            orders: List of order dicts, each with keys:
                symbol, type, side, amount, price, params (optional).

        Returns:
            List of CCXT order response dicts.
        """
        self._ensure_initialized()
        order_requests = []
        for o in orders:
            req = {
                'symbol': o['symbol'],
                'type': o.get('type', 'limit'),
                'side': o['side'],
                'amount': o['amount'],
                'price': o.get('price'),
                'params': o.get('params', {}),
            }
            order_requests.append(req)
        results = await asyncio.wait_for(
            self._exchange.create_orders(order_requests),
            timeout=self._timeout * 2,
        )
        logger.info(
            f"[Order] Batch placed {len(results or [])} orders"
        )
        return results or []

    def get_markets(self) -> Dict[str, Any]:
        """Return the exchange's loaded market structures.

        Provides public access so callers (e.g. pair_scanner) don't need to
        reach into the private ``_exchange`` attribute.
        """
        self._ensure_initialized()
        return self._exchange.markets or {}

    async def fetch_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Any]:
        """Fetch tickers for multiple symbols in a single API call.

        Args:
            symbols: Optional list of symbols. If None, fetches all available.

        Returns:
            Dict mapping symbol -> ticker dict (with 'bid', 'ask', 'last',
            'baseVolume', 'quoteVolume', etc.).
        """
        self._ensure_initialized()
        try:
            tickers = await asyncio.wait_for(
                self._exchange.fetch_tickers(symbols),
                timeout=self._timeout * 2,  # allow extra time for bulk fetch
            )
            return tickers or {}
        except Exception as e:
            logger.error(
                f"[Exchange] fetch_tickers failed: {e}"
            )
            return {}

    async def fetch_ohlcv(
        self, symbol: str, timeframe: str = '4h',
        since: Optional[int] = None, limit: Optional[int] = None,
    ) -> List[List[float]]:
        """Fetch OHLCV candlestick data."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(2 ** attempt)
                ohlcv = await asyncio.wait_for(
                    self._exchange.fetch_ohlcv(
                        symbol=symbol, timeframe=timeframe,
                        since=since, limit=limit or 100,
                    ),
                    timeout=self._timeout,
                )
                return ohlcv or []
            except Exception as e:
                if self._is_nonce_error(e) and attempt < max_retries - 1:
                    continue
                raise

    @staticmethod
    def _timeframe_to_ms(timeframe: str) -> int:
        """Return the millisecond duration of a Kraken timeframe code."""
        mapping = {
            '1m': 60_000,
            '5m': 300_000,
            '15m': 900_000,
            '30m': 1_800_000,
            '1h': 3_600_000,
            '4h': 14_400_000,
            '1d': 86_400_000,
            '1w': 604_800_000,
        }
        if timeframe not in mapping:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        return mapping[timeframe]

    async def fetch_ohlcv_paginated(
        self, symbol: str, timeframe: str = '1h',
        total_bars: int = 720,
    ) -> List[List[float]]:
        """Fetch OHLCV with pagination for longer histories.

        Kraken's per-request maximum is ~720 candles. This method paginates
        automatically when more bars are requested. The start timestamp is
        computed BEFORE the first fetch so that walking forward through
        history lands on ``now`` rather than past it.

        Args:
            symbol: Trading pair (e.g., 'BTC/USD').
            timeframe: Candle interval (e.g., '1h', '4h').
            total_bars: Total number of candles to fetch.

        Returns:
            List of OHLCV candle lists, deduplicated and sorted by timestamp.
        """
        self._ensure_initialized()
        all_candles: List[List[float]] = []
        limit = 720  # Kraken max per request

        tf_ms = self._timeframe_to_ms(timeframe)
        now_ms = int(time.time() * 1000)
        # Add a small buffer of extra bars so indicators have warm-up data.
        buffer_bars = max(5, total_bars // 20)
        since = now_ms - (total_bars + buffer_bars) * tf_ms

        while len(all_candles) < (total_bars + buffer_bars):
            batch = await self.fetch_ohlcv(
                symbol, timeframe, since=since, limit=limit,
            )
            if not batch:
                break
            all_candles.extend(batch)
            # Advance to just after the last candle's timestamp
            since = int(batch[-1][0]) + 1
            if len(batch) < limit:
                break
            # Stop once we've walked past 'now'
            if since >= now_ms:
                break
            await asyncio.sleep(1.0)  # rate limit courtesy

        # Deduplicate by timestamp and sort
        seen: set = set()
        unique: List[List[float]] = []
        for c in all_candles:
            ts = c[0]
            if ts not in seen:
                seen.add(ts)
                unique.append(c)
        unique.sort(key=lambda x: x[0])
        # Return the most recent ``total_bars`` candles.
        return unique[-total_bars:]

    async def get_trade_history(
        self, symbol: Optional[str] = None,
        since: Optional[int] = None, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Get historical trades from Kraken."""
        self._ensure_initialized()
        max_retries = 3
        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    await asyncio.sleep(2 ** attempt)
                trades = await asyncio.wait_for(
                    self._exchange.fetch_my_trades(symbol, since, limit),
                    timeout=self._timeout,
                )
                standardized = []
                for t in trades:
                    if '/' in t['symbol']:
                        base, quote = t['symbol'].split('/')
                        base = KrakenAssetMapper.from_kraken(base)
                        quote = KrakenAssetMapper.from_kraken(quote)
                        sym = f"{base}/{quote}"
                    else:
                        sym = t['symbol']
                    standardized.append({
                        'id': t['id'], 'order': t.get('order'), 'symbol': sym,
                        'type': t.get('type'), 'side': t['side'],
                        'amount': t['amount'], 'price': t['price'],
                        'cost': t['cost'], 'fee': t.get('fee', {}),
                        'timestamp': t['timestamp'], 'datetime': t['datetime'],
                    })
                return standardized
            except Exception as e:
                if self._is_nonce_error(e) and attempt < max_retries - 1:
                    continue
                raise

    async def get_trading_fees(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get trading fee structure."""
        self._ensure_initialized()
        if symbol:
            market = self._exchange.market(symbol)
            return {'maker': market['maker'], 'taker': market['taker']}
        return self._exchange.fees.get('trading', {})


@asynccontextmanager
async def managed_kraken_adapter(api_key: str, api_secret: str):
    """Context manager for Kraken adapter with guaranteed cleanup."""
    adapter = KrakenExchangeAdapter(api_key, api_secret)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=ResourceWarning)
            await adapter.initialize()
            yield adapter
    finally:
        try:
            await adapter.close()
            await asyncio.sleep(0.2)
        except Exception:
            pass
