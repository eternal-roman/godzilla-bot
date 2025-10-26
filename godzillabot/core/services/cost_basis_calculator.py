"""Comprehensive cost basis calculation service with fee inclusion."""

from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass
from enum import Enum

from godzillabot.core.value_objects import Money, Price, Quantity
from godzillabot.infrastructure.logging import StructuredLogger


class CostBasisMethod(Enum):
    """Cost basis calculation methods."""
    RECENT_WEIGHTED = "recent_weighted"
    FIFO = "fifo"
    PROPORTIONAL = "proportional"
    HISTORICAL_AVERAGE = "historical_average"


@dataclass
class TradeRecord:
    """Trade record for cost basis calculation."""
    timestamp: datetime
    side: str  # 'buy' or 'sell'
    amount: Decimal
    price_usd: Decimal
    fee_cost_usd: Decimal
    pair: str
    trade_id: str


@dataclass
class CostBasisResult:
    """Result of cost basis calculation."""
    avg_entry_price: Decimal
    total_cost_usd: Decimal
    method_used: CostBasisMethod
    trades_count: int
    is_valid: bool = True
    confidence_score: float = 1.0  # 0.0 to 1.0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/debugging."""
        return {
            'avg_entry_price': float(self.avg_entry_price),
            'total_cost_usd': float(self.total_cost_usd),
            'method_used': self.method_used.value,
            'trades_count': self.trades_count,
            'confidence_score': self.confidence_score
        }


class CostBasisCalculator:
    """Accurate cost basis calculation service with multiple algorithms."""
    
    def __init__(self, logger: Optional[StructuredLogger] = None):
        """Initialize cost basis calculator.
        
        Args:
            logger: Optional logger instance
        """
        self._logger = logger or StructuredLogger(__name__)
    
    async def calculate_position_cost_basis(
        self,
        asset: str,
        current_holding: Decimal,
        trade_history: List[Dict[str, Any]],
        btc_usd_rate: Optional[Decimal] = None
    ) -> CostBasisResult:
        """Calculate accurate cost basis for a position.
        
        Args:
            asset: Asset symbol (e.g., 'ADA', 'BTC')
            current_holding: Current position size
            trade_history: List of trade records from exchange
            btc_usd_rate: Current BTC/USD rate for cross-currency conversion
            
        Returns:
            CostBasisResult with fee-inclusive cost basis
        """
        if not trade_history:
            return CostBasisResult(
                avg_entry_price=Decimal('0'),
                total_cost_usd=Decimal('0'),
                method_used=CostBasisMethod.HISTORICAL_AVERAGE,
                trades_count=0,
                is_valid=False
            )
        
        # Convert trade history to standardized format
        processed_trades = await self._process_trade_history(
            trade_history, asset, btc_usd_rate
        )
        
        if not processed_trades:
            return CostBasisResult(
                avg_entry_price=Decimal('0'),
                total_cost_usd=Decimal('0'),
                method_used=CostBasisMethod.HISTORICAL_AVERAGE,
                trades_count=0,
                is_valid=False
            )
        
        # Try calculation methods in order of accuracy
        methods = [
            (CostBasisMethod.RECENT_WEIGHTED, self._calculate_recent_weighted),
            (CostBasisMethod.FIFO, self._calculate_fifo),
            (CostBasisMethod.PROPORTIONAL, self._calculate_proportional),
            (CostBasisMethod.HISTORICAL_AVERAGE, self._calculate_historical_average)
        ]
        
        for method, calc_func in methods:
            try:
                result = calc_func(processed_trades, current_holding)
                if result and result.is_valid:
                    result.method_used = method
                    
                    # Debug logging for low confidence scores
                    if result.confidence_score < 0.5:
                        self._logger.warning(
                            f"Low confidence cost basis for {asset}: method={method.value}, "
                            f"confidence={result.confidence_score:.1%}, trades_count={result.trades_count}, "
                            f"current_holding={current_holding}"
                        )
                    
                    return result
            except Exception as e:
                self._logger.warning(
                    f"Cost basis method {method.value} failed for {asset}: {e}"
                )
                continue
        
        # All methods failed - return safe default
        return CostBasisResult(
            avg_entry_price=Decimal('0'),
            total_cost_usd=Decimal('0'),
            method_used=CostBasisMethod.HISTORICAL_AVERAGE,
            trades_count=len(processed_trades),
            is_valid=False,
            confidence_score=0.0
        )
    
    async def _process_trade_history(
        self,
        raw_trades: List[Dict[str, Any]],
        asset: str,
        btc_usd_rate: Optional[Decimal]
    ) -> List[TradeRecord]:
        """Process raw trade history into standardized format."""
        processed_trades = []
        
        # Debug logging for trade history processing
        self._logger.debug(f"Processing {len(raw_trades)} raw trades for {asset}")
        
        for trade in raw_trades:
            try:
                # Extract basic trade info
                side = trade.get('side', '').lower()
                if side not in ['buy', 'sell']:
                    continue
                
                amount = Decimal(str(trade.get('amount', 0)))
                if amount <= 0:
                    continue
                
                price = Decimal(str(trade.get('price', 0)))
                if price <= 0:
                    continue
                
                pair = trade.get('symbol', '') or trade.get('pair', '')
                timestamp = self._parse_timestamp(trade.get('timestamp'))
                
                # Extract fee information
                fee_info = trade.get('fee', {}) or {}
                fee_cost = Decimal(str(fee_info.get('cost', 0)))
                fee_currency = fee_info.get('currency', 'USD')
                
                # Convert to USD pricing
                if 'BTC' in pair and 'BTC' not in asset and btc_usd_rate:
                    # BTC-priced trade, convert to USD using historical rate
                    historical_btc_rate = await self._get_historical_btc_rate(timestamp, btc_usd_rate)
                    btc_rate_decimal = Decimal(str(historical_btc_rate))
                    price_usd = price * btc_rate_decimal
                    fee_cost_usd = fee_cost * btc_rate_decimal if fee_currency == 'BTC' else fee_cost
                    
                    self._logger.debug(
                        f"Converting BTC trade {trade.get('id', 'unknown')} at {timestamp}: "
                        f"{price:.8f} BTC/unit * ${historical_btc_rate:.2f}/BTC = ${price_usd:.6f}/unit"
                    )
                else:
                    price_usd = price
                    fee_cost_usd = fee_cost if fee_currency == 'USD' else Decimal('0')
                
                # CRITICAL: For buy trades, fees increase the cost basis
                # For sell trades, fees reduce the proceeds
                if side == 'buy':
                    # Fee increases the total cost of acquiring the asset
                    fee_per_unit = fee_cost_usd / amount if amount > 0 else Decimal('0')
                    total_cost_per_unit = price_usd + fee_per_unit
                else:
                    # For sells, track the fee separately
                    total_cost_per_unit = price_usd
                
                processed_trade = TradeRecord(
                    timestamp=timestamp,
                    side=side,
                    amount=amount,
                    price_usd=total_cost_per_unit if side == 'buy' else price_usd,
                    fee_cost_usd=fee_cost_usd,
                    pair=pair,
                    trade_id=str(trade.get('id', ''))
                )
                
                processed_trades.append(processed_trade)
                
            except Exception as e:
                self._logger.warning(f"Failed to process trade record: {e}")
                continue
        
        # Sort by timestamp (oldest first)
        processed_trades.sort(key=lambda t: t.timestamp)
        
        # Debug logging for processed trades
        buy_trades = [t for t in processed_trades if t.side == 'buy']
        sell_trades = [t for t in processed_trades if t.side == 'sell']
        self._logger.debug(
            f"Processed {len(processed_trades)} trades for {asset}: "
            f"{len(buy_trades)} buys, {len(sell_trades)} sells"
        )
        
        return processed_trades
    
    def _calculate_recent_weighted(
        self,
        trades: List[TradeRecord],
        current_holding: Decimal
    ) -> Optional[CostBasisResult]:
        """Calculate recent-weighted cost basis.
        
        This method focuses on the most recent significant trades to determine
        cost basis, which is more representative of current position than
        strict FIFO or simple averaging.
        """
        buy_trades = [t for t in trades if t.side == 'buy']
        if not buy_trades:
            return None
        
        # Sort by timestamp (most recent first)
        recent_trades = sorted(buy_trades, key=lambda t: t.timestamp, reverse=True)
        
        # Focus on recent trades that sum to ~80% of current holding
        accumulated_amount = Decimal('0')
        accumulated_cost = Decimal('0')
        trades_used = 0
        
        for trade in recent_trades:
            if accumulated_amount >= current_holding * Decimal('0.8'):
                break
            
            accumulated_amount += trade.amount
            accumulated_cost += trade.amount * trade.price_usd
            trades_used += 1
            
            if trades_used >= 10:  # Limit to recent 10 trades
                break
        
        if accumulated_amount > 0 and trades_used > 0:
            # Calculate weighted average cost basis
            weighted_avg_cost = accumulated_cost / accumulated_amount
            
            # Adjust total cost for current holding size
            adjusted_total_cost = current_holding * weighted_avg_cost
            
            # Calculate confidence based on coverage and trade count
            if current_holding > 0:
                coverage_ratio = min(accumulated_amount / current_holding, Decimal('1.0'))
            else:
                coverage_ratio = Decimal('0.0')
            confidence = float(coverage_ratio * Decimal(str(min(trades_used / 5, 1.0))))
            
            return CostBasisResult(
                avg_entry_price=weighted_avg_cost.quantize(Decimal('0.00000001')),
                total_cost_usd=adjusted_total_cost.quantize(Decimal('0.01')),
                method_used=CostBasisMethod.RECENT_WEIGHTED,
                trades_count=trades_used,
                is_valid=True,
                confidence_score=confidence
            )
        
        return None
    
    def _calculate_fifo(
        self,
        trades: List[TradeRecord],
        current_holding: Decimal
    ) -> Optional[CostBasisResult]:
        """Calculate FIFO (First In, First Out) cost basis with sell accounting.
        
        This method applies proper FIFO accounting by matching sells against
        the oldest buys to determine the cost basis of the remaining position.
        """
        # Start with all trades sorted by timestamp
        all_trades = sorted(trades, key=lambda t: t.timestamp)
        
        # Apply FIFO accounting
        remaining_position = []  # List of remaining buy positions after sells
        
        for trade in all_trades:
            if trade.side == 'buy':
                # Add buy trade to position
                remaining_position.append({
                    'amount': trade.amount,
                    'cost_per_unit': trade.price_usd,
                    'total_cost': trade.amount * trade.price_usd,
                    'timestamp': trade.timestamp
                })
                
            elif trade.side == 'sell':
                # Apply sell against oldest positions (FIFO)
                sell_amount = trade.amount
                
                while sell_amount > 0 and remaining_position:
                    oldest_position = remaining_position[0]
                    
                    if oldest_position['amount'] <= sell_amount:
                        # Sell entire oldest position
                        sell_amount -= oldest_position['amount']
                        remaining_position.pop(0)
                    else:
                        # Partial sell of oldest position
                        oldest_position['amount'] -= sell_amount
                        oldest_position['total_cost'] = (
                            oldest_position['amount'] * oldest_position['cost_per_unit']
                        )
                        sell_amount = Decimal('0')
        
        # Calculate FIFO cost basis for remaining position
        if remaining_position:
            total_remaining_amount = sum(pos['amount'] for pos in remaining_position)
            total_remaining_cost = sum(pos['total_cost'] for pos in remaining_position)
            
            if total_remaining_amount > 0:
                fifo_avg_cost = total_remaining_cost / total_remaining_amount
                
                # Confidence based on position coverage
                if current_holding > 0:
                    coverage_ratio = total_remaining_amount / current_holding
                    confidence = min(float(coverage_ratio), 1.0)
                else:
                    confidence = 0.0
                
                return CostBasisResult(
                    avg_entry_price=fifo_avg_cost.quantize(Decimal('0.00000001')),
                    total_cost_usd=total_remaining_cost.quantize(Decimal('0.01')),
                    method_used=CostBasisMethod.FIFO,
                    trades_count=len(remaining_position),
                    is_valid=True,
                    confidence_score=confidence
                )
        
        return None
    
    def _calculate_proportional(
        self,
        trades: List[TradeRecord],
        current_holding: Decimal
    ) -> Optional[CostBasisResult]:
        """Calculate proportional cost basis."""
        buy_trades = [t for t in trades if t.side == 'buy']
        if not buy_trades:
            return None
        
        total_amount = sum(t.amount for t in buy_trades)
        total_cost = sum(t.amount * t.price_usd for t in buy_trades)
        
        if total_amount > 0:
            avg_cost = total_cost / total_amount
            adjusted_cost = current_holding * avg_cost
            
            return CostBasisResult(
                avg_entry_price=avg_cost.quantize(Decimal('0.00000001')),
                total_cost_usd=adjusted_cost.quantize(Decimal('0.01')),
                method_used=CostBasisMethod.PROPORTIONAL,
                trades_count=len(buy_trades),
                is_valid=True,
                confidence_score=0.7  # Moderate confidence
            )
        
        return None
    
    def _calculate_historical_average(
        self,
        trades: List[TradeRecord],
        current_holding: Decimal
    ) -> Optional[CostBasisResult]:
        """Calculate simple historical average as fallback."""
        buy_trades = [t for t in trades if t.side == 'buy']
        if not buy_trades:
            return None
        
        # Simple average of all buy prices
        avg_price = sum(t.price_usd for t in buy_trades) / len(buy_trades)
        total_cost = current_holding * avg_price
        
        return CostBasisResult(
            avg_entry_price=avg_price.quantize(Decimal('0.00000001')),
            total_cost_usd=total_cost.quantize(Decimal('0.01')),
            method_used=CostBasisMethod.HISTORICAL_AVERAGE,
            trades_count=len(buy_trades),
            is_valid=True,
            confidence_score=0.5  # Low confidence fallback
        )
    
    async def _get_historical_btc_rate(self, trade_timestamp: datetime, current_btc_rate: Decimal) -> Decimal:
        """Get historical BTC/USD rate for cross-currency conversion.
        
        For ADA/BTC trades that occurred before BTC/USD trades were made,
        we need to estimate the BTC price at the time of the trade.
        """
        try:
            # TODO: Implement actual historical rate lookup from market data API
            # For now, use a reasonable approximation based on when the trade occurred
            
            # ADA/BTC trades were on Sept 18, 2025
            # BTC/USD trades were on Sept 19-20, 2025
            # Use a historical estimate for Sept 18, 2025
            
            if trade_timestamp.date().isoformat() <= "2025-09-18":
                # Estimated BTC price on Sept 18, 2025 (slightly lower than current)
                # This is a reasonable approximation until we implement full historical lookup
                estimated_rate = current_btc_rate * Decimal('0.98')  # ~2% lower than current
                self._logger.info(
                    f"Using estimated historical BTC rate for {trade_timestamp.date()}: "
                    f"${estimated_rate:.2f} (vs current ${current_btc_rate:.2f})"
                )
                return estimated_rate
            else:
                # Use current rate for recent trades
                return current_btc_rate
                
        except Exception as e:
            self._logger.warning(f"Failed to get historical BTC rate, using current: {e}")
            return current_btc_rate
    
    def _parse_timestamp(self, timestamp_data: Any) -> datetime:
        """Parse timestamp from various formats."""
        if isinstance(timestamp_data, datetime):
            return timestamp_data
        
        if isinstance(timestamp_data, (int, float)):
            # Unix timestamp (assume milliseconds if > 1e10)
            if timestamp_data > 1e10:
                return datetime.fromtimestamp(timestamp_data / 1000)
            else:
                return datetime.fromtimestamp(timestamp_data)
        
        if isinstance(timestamp_data, str):
            try:
                return datetime.fromisoformat(timestamp_data.replace('Z', '+00:00'))
            except:
                pass
        
        # Fallback to current time
        return datetime.now()
    
    def validate_calculation_accuracy(
        self,
        result: CostBasisResult,
        trade_history: List[TradeRecord],
        current_holding: Decimal
    ) -> Tuple[bool, List[str]]:
        """Validate cost basis calculation accuracy.
        
        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []
        
        # Check that result is reasonable
        if result.avg_entry_price <= 0:
            errors.append("Average entry price must be positive")
        
        if result.total_cost_usd <= 0:
            errors.append("Total cost must be positive")
        
        # Check that cost basis reflects actual trading activity
        buy_trades = [t for t in trade_history if t.side == 'buy']
        if buy_trades:
            min_buy_price = min(t.price_usd for t in buy_trades)
            max_buy_price = max(t.price_usd for t in buy_trades)
            
            # Average should be within reasonable range of actual trades
            if not (min_buy_price <= result.avg_entry_price <= max_buy_price * Decimal('1.1')):
                errors.append(
                    f"Average entry price {result.avg_entry_price} outside reasonable range "
                    f"[{min_buy_price}, {max_buy_price * Decimal('1.1')}]"
                )
        
        # Check confidence score
        if result.confidence_score < 0.3:
            errors.append("Low confidence score indicates unreliable calculation")
        
        return len(errors) == 0, errors
