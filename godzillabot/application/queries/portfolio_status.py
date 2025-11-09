"""Portfolio status query and handler."""

from dataclasses import dataclass
from typing import List, Dict, Optional, Callable, Awaitable, Any
from decimal import Decimal

from godzillabot.application.queries.base import Query, QueryHandler
from godzillabot.core.value_objects import Money, Percentage, Price, Quantity
from godzillabot.core.repositories import PositionRepository, MarketDataRepository
from godzillabot.core.entities import Position
from godzillabot.core.services.cost_basis_calculator import CostBasisCalculator
from godzillabot.core.services.portfolio_calculator import PortfolioValueCalculator, PortfolioValue
from godzillabot.core.utils.asset_utils import parse_asset_name, get_base_asset
from godzillabot.infrastructure.logging import StructuredLogger


@dataclass
class PositionInfo:
    """Position information with accurate cost basis."""
    asset: str
    quantity: Quantity
    entry_price: Price  # Fee-inclusive cost basis
    current_price: Price
    current_value: Money
    cost_basis: Money  # Total actual amount invested (fee-inclusive)
    unrealized_pnl: Money
    unrealized_pnl_percentage: Percentage
    is_profitable: bool
    confidence_score: float
    cost_basis_method: str


@dataclass
class PortfolioSummary:
    """Portfolio summary with accurate calculations."""
    total_value: Money
    cash_balance: Money
    invested_value: Money  # Total actual amount invested
    total_unrealized_pnl: Money
    total_unrealized_pnl_percentage: Percentage
    positions: List[PositionInfo]
    holdings_breakdown: Dict[str, float]
    accuracy_score: float
    calculation_warnings: List[str]
    
    def format_for_display(self) -> str:
        """Format portfolio for console display - EXACT user preferred format."""
        lines = []
        
        # Header - EXACT format
        total_value = self.total_value.amount
        cash = self.cash_balance.amount
        lines.append(f"PORTFOLIO VALUE: ${total_value:,.2f} (${cash:,.2f} cash)")
        
        if self.positions:
            lines.append("")
            lines.append("HOLDINGS BREAKDOWN:")
            
            for pos in self.positions:
                # Main position line - EXACT user format
                lines.append(
                    f"└─ {pos.asset}: {pos.quantity.value:.6f} "
                    f"(${pos.current_value.amount:,.4f} USD @ ${pos.current_price.value:.4f})"
                )
                
                # Cost basis line - CRITICAL: Uses actual invested amount (fee-inclusive)
                lines.append(
                    f"  └─ Cost Basis: ${pos.entry_price.value:.4f} | "
                    f"Total Invested: ${pos.cost_basis.amount:.2f}"
                )
                
                # P&L line with accurate calculation and status
                pnl_sign = "+" if pos.unrealized_pnl.amount >= 0 else ""
                status = "📈 PROFITABLE" if pos.is_profitable else "⚠️ BELOW COST BASIS"
                
                lines.append(
                    f"  └─ Current Value: ${pos.current_value.amount:.2f} | "
                    f"P&L: {pnl_sign}{pos.unrealized_pnl_percentage.value:.1f}% "
                    f"(${pnl_sign}{pos.unrealized_pnl.amount:.2f}) {status}"
                )
        
        # Total unrealized P&L - EXACT user format
        lines.append("")
        total_pnl = self.total_unrealized_pnl.amount
        pnl_sign = "+" if total_pnl >= 0 else ""
        status = "📈 PROFITABLE" if total_pnl >= 0 else "⚠️ AT LOSS"
        
        lines.append(f"UNREALIZED P&L: ${pnl_sign}{total_pnl:.2f} {status}")
        
        return "\n".join(lines)


@dataclass
class PortfolioQuery(Query):
    """Query to get portfolio status."""
    include_closed_positions: bool = False
    base_currency: str = "USD"
    require_trade_history: bool = True  # Whether to fetch trade history for accuracy


class PortfolioHandler(QueryHandler[PortfolioQuery, PortfolioSummary]):
    """Unified portfolio handler with exchange balance integration."""
    
    def __init__(
        self,
        position_repo: PositionRepository,
        market_data_repo: MarketDataRepository,
        cost_basis_calculator: CostBasisCalculator,
        get_balance_fn: Optional[Callable[[], Awaitable[Dict[str, float]]]] = None,
        get_trade_history_fn: Optional[Callable[[str], Awaitable[List[Dict[str, Any]]]]] = None,
        get_btc_usd_rate_fn: Optional[Callable[[], Awaitable[Decimal]]] = None,
        logger: Optional[StructuredLogger] = None,
        asset_discovery_service: Optional[Any] = None,
        exchange_service: Optional[Any] = None,
        settings: Optional[Any] = None,
        config_file: str = "config.json"
    ):
        """Initialize handler.
        
        Args:
            position_repo: Position repository
            market_data_repo: Market data repository  
            cost_basis_calculator: Cost basis calculator service
            get_balance_fn: Function to get exchange balance
            get_trade_history_fn: Function to get trade history by asset
            get_btc_usd_rate_fn: Function to get current BTC/USD rate
            logger: Optional logger
            asset_discovery_service: Optional asset discovery service
            exchange_service: Optional exchange service for fetching missing market data
        """
        self._position_repo = position_repo
        self._market_data_repo = market_data_repo
        self._cost_basis_calculator = cost_basis_calculator
        self._get_balance_fn = get_balance_fn
        self._get_trade_history_fn = get_trade_history_fn
        self._get_btc_usd_rate_fn = get_btc_usd_rate_fn
        self._logger = logger or StructuredLogger(__name__)
        self._asset_discovery_service = asset_discovery_service
        self._exchange_service = exchange_service
        self._settings = settings
        self._config_file = config_file
        
        # Debug logging for asset discovery service injection
        if self._asset_discovery_service:
            self._logger.debug("Asset discovery service successfully injected into portfolio handler")
        else:
            self._logger.warning("Asset discovery service is None - asset discovery will not be available")
        
        
        # Initialize portfolio calculator
        self._portfolio_calculator = PortfolioValueCalculator(
            cost_basis_calculator=cost_basis_calculator,
            get_trade_history_fn=get_trade_history_fn,
            get_kraken_cost_basis_fn=self._create_kraken_cost_basis_fn(exchange_service),
            logger=logger
        )
    
    def _get_supported_trading_pairs(self) -> List[str]:
        """Get list of supported trading pairs from configuration."""
        # Use injected settings if available
        if self._settings:
            return self._settings.trading.pairs
        
        # Fallback to loading from config file
        try:
            from godzillabot.shared.config import ConfigLoader
            config_loader = ConfigLoader()
            settings = config_loader.load_from_file(self._config_file)
            return settings.trading.pairs
        except Exception as e:
            # Fallback to default pairs if config unavailable
            return ["ADA/USD"]
    
    def _parse_asset_name(self, asset: str) -> tuple[str, str]:
        """Parse asset name into base asset and suffix.
        
        DEPRECATED: Use godzillabot.core.utils.asset_utils.parse_asset_name instead.
        Kept for backward compatibility.
        
        Args:
            asset: Asset name (may include suffix like .STAKED, .F, etc.)
            
        Returns:
            Tuple of (base_asset, suffix)
        """
        return parse_asset_name(asset)
    
    async def _handle_unsupported_asset(
        self, 
        asset: str, 
        balance: float, 
        base_currency: str
    ) -> bool:
        """Handle unsupported asset by checking if it's in configured trading pairs.
        
        DISABLED: Asset discovery is disabled. Only configured trading pairs are allowed.
        This prevents wasting API calls on assets we won't trade.
        
        Returns:
            bool: False (asset discovery disabled)
        """
        # Get configured trading pairs
        configured_pairs = self._get_supported_trading_pairs()
        base_asset = get_base_asset(asset)
        
        # Check if base asset matches any configured pair
        asset_in_config = any(
            pair.startswith(f"{base_asset}/") for pair in configured_pairs
        )
        
        if not asset_in_config:
            self._logger.debug(
                f"Skipping asset discovery for {asset} - not in configured trading pairs "
                f"(configured: {', '.join(configured_pairs)})"
            )
            return False
        
        # For configured assets, still skip discovery to prevent adding to config
        # They will be handled by portfolio status if they exist in positions
        self._logger.debug(
            f"Asset {asset} is in configured pairs but discovery disabled. "
            f"Will use existing market data if available."
        )
        return False
    
    async def handle(self, query: PortfolioQuery) -> PortfolioSummary:
        """Handle portfolio status query with accurate calculations."""
        try:
            # Get open positions from database
            database_positions = await self._position_repo.find_open_positions()
            
            # Get all exchange balances (including non-cash holdings)
            all_balances = await self._get_all_balances()
            
            # Get cash balance (USD/USDT only)
            cash_balance = await self._get_cash_balance(query.base_currency)
            
            # Create virtual positions for exchange holdings not in database
            virtual_positions = await self._create_virtual_positions_from_balances(
                all_balances, database_positions, query.base_currency
            )
            
            # Combine database positions with virtual positions
            all_positions = database_positions + virtual_positions
            
            # Get current market prices for all positions
            market_prices = await self._get_market_prices(all_positions, query.base_currency)
            
            # Get BTC/USD rate for cross-currency conversion  
            btc_usd_rate = None
            if self._get_btc_usd_rate_fn:
                try:
                    btc_usd_rate = await self._get_btc_usd_rate_fn()
                except Exception as e:
                    self._logger.warning(f"Failed to get BTC/USD rate: {e}")
            
            # Calculate accurate portfolio value
            portfolio_value = await self._portfolio_calculator.calculate_portfolio_value(
                positions=all_positions,
                market_prices=market_prices,
                cash_balance=Money(cash_balance, query.base_currency),
                btc_usd_rate=btc_usd_rate
            )
            
            # Convert to position info format
            positions_with_cost_basis = []
            for detail in portfolio_value.position_details:
                pos_info = PositionInfo(
                    asset=detail.asset,
                    quantity=Quantity(detail.amount),
                    entry_price=detail.cost_basis,
                    current_price=detail.current_price,
                    current_value=detail.current_value,
                    cost_basis=detail.total_invested,
                    unrealized_pnl=detail.pnl_usd,
                    unrealized_pnl_percentage=Percentage(float(detail.pnl_percentage), allow_extended_range=True),
                    is_profitable=detail.pnl_usd.amount >= 0,
                    confidence_score=detail.confidence_score,
                    cost_basis_method=detail.cost_basis_method
                )
                positions_with_cost_basis.append(pos_info)
            
            # Calculate holdings breakdown
            holdings_breakdown = {}
            if portfolio_value.total_value.amount > 0:
                for pos in positions_with_cost_basis:
                    holdings_breakdown[pos.asset] = (
                        float(pos.current_value.amount) / float(portfolio_value.total_value.amount) * 100
                    )
                holdings_breakdown[query.base_currency] = (
                    cash_balance / float(portfolio_value.total_value.amount) * 100
                )
            
            # Validate calculations and generate warnings
            validation_results = self._portfolio_calculator.validate_portfolio_calculations(portfolio_value)
            warnings = validation_results.get('accuracy_issues', [])
            
            # Add accuracy warning if overall score is low
            if portfolio_value.accuracy_score < 0.7:
                warnings.append(
                    f"Portfolio accuracy is {portfolio_value.accuracy_score:.1%}. "
                    f"Consider improving trade history data for better accuracy."
                )
            
            portfolio_summary = PortfolioSummary(
                total_value=portfolio_value.total_value,
                cash_balance=portfolio_value.cash_balance,
                invested_value=portfolio_value.invested_value,
                total_unrealized_pnl=portfolio_value.total_unrealized_pnl,
                total_unrealized_pnl_percentage=portfolio_value.total_unrealized_pnl_percentage,
                positions=positions_with_cost_basis,
                holdings_breakdown=holdings_breakdown,
                accuracy_score=portfolio_value.accuracy_score,
                calculation_warnings=warnings
            )
            
            # Portfolio calculation complete - summary moved to structured logs
            
            return portfolio_summary
            
        except Exception as e:
            self._logger.error(f"Failed to calculate portfolio status: {e}")
            raise
    
    async def _get_cash_balance(self, currency: str) -> float:
        """Get cash balance from exchange (including stablecoins as cash)."""
        if not self._get_balance_fn:
            raise ValueError("No balance function configured")
        
        try:
            balances = await self._get_balance_fn()
            
            # For USD, include USD, USDT, and other USD-equivalent stablecoins
            if currency == 'USD':
                cash_balance = 0.0
                cash_currencies = ['USD', 'USDT', 'USDC']  # USD equivalents
                
                for cash_currency in cash_currencies:
                    cash_balance += balances.get(cash_currency, 0.0)
                
                # Cash balance retrieved - detailed info moved to structured logs
                return cash_balance
            else:
                return balances.get(currency, 0.0)
                
        except Exception as e:
            self._logger.error(f"Failed to get cash balance for {currency}: {e}")
            raise
    
    async def _get_market_prices(
        self,
        positions: List[Position],
        base_currency: str
    ) -> Dict[str, Price]:
        """Get current market prices for all positions.
        
        Only fetches market data for configured trading pairs.
        Skips other assets to conserve API calls.
        """
        market_prices = {}
        
        # Get configured trading pairs
        configured_pairs = self._get_supported_trading_pairs()
        
        from godzillabot.core.value_objects import TradingPair
        
        for position in positions:
            if position.is_closed:
                continue
            
            # Skip assets not in configured trading pairs to conserve API calls
            base_asset = get_base_asset(position.asset)
            base_pair = f"{base_asset}/{base_currency}"
            
            # Check if this asset's pair is configured
            if base_pair not in configured_pairs:
                self._logger.debug(
                    f"Skipping market data fetch for {position.asset} - not in configured trading pairs "
                    f"(configured: {', '.join(configured_pairs)})"
                )
                continue
            
            try:
                pair = TradingPair(position.asset, base_currency)
                pair_symbol = f"{position.asset}/{base_currency}"
                
                # Try repository first
                market_data = await self._market_data_repo.get_latest(pair)
                
                # If not in repository, try fetching from exchange (only for allowed pairs)
                if not market_data and self._exchange_service:
                    try:
                        self._logger.info(f"Market data not in repository for {position.asset}, fetching from exchange...")
                        market_data = await self._exchange_service.get_market_data(pair)
                        
                        # Save to repository for future use
                        if market_data:
                            await self._market_data_repo.save(market_data)
                            self._logger.info(f"Fetched and saved market data for {position.asset}")
                    except Exception as fetch_error:
                        self._logger.warning(
                            f"Could not fetch market data for {position.asset} from exchange: {fetch_error}"
                        )
                
                if market_data and market_data.last:
                    market_prices[position.asset] = market_data.last
                else:
                    self._logger.warning(
                        f"No market data available for {position.asset}. "
                        f"Skipping this position in portfolio calculation."
                    )
                    # Continue with other positions - don't fail entire calculation
                    
            except Exception as e:
                self._logger.warning(
                    f"Failed to get market price for {position.asset}: {e}. "
                    f"Skipping this position."
                )
                # Continue with other positions - don't fail entire calculation
                continue
        
        return market_prices
    
    async def _get_all_balances(self) -> Dict[str, float]:
        """Get all exchange balances including non-cash holdings."""
        if not self._get_balance_fn:
            raise ValueError("No balance function configured")
        
        try:
            return await self._get_balance_fn()
        except Exception as e:
            self._logger.error(f"Failed to get all balances: {e}")
            raise
    
    async def _create_virtual_positions_from_balances(
        self, 
        all_balances: Dict[str, float], 
        existing_positions: List[Position],
        base_currency: str
    ) -> List[Position]:
        """Create virtual positions for exchange holdings not tracked in database.
        
        CRITICAL: Virtual positions use current market price as entry price, which
        results in 0% P&L and low-confidence cost basis. These must be replaced with
        actual positions from trade history import for accurate tracking.
        """
        from godzillabot.core.entities import Position
        from godzillabot.core.value_objects import Quantity, Price
        from datetime import datetime
        import uuid
        
        virtual_positions = []
        
        # Get existing position assets to avoid duplicates
        existing_assets = {pos.asset for pos in existing_positions}
        
        # Cash currencies that shouldn't be treated as positions
        cash_currencies = {'USD', 'USDT', 'USDC', 'EUR', 'GBP'}
        
        for asset, balance in all_balances.items():
            # Skip if balance is zero or very small
            if balance <= 0.001:
                continue
            
            # Skip cash currencies
            if asset in cash_currencies:
                continue
                
            # Check if already tracked as a position (handle staked assets)
            base_asset = get_base_asset(asset)  # Extract base asset (removes .STAKED, .F, etc.)
            if base_asset in existing_assets:
                # For staked assets, update the existing position with the exchange balance
                existing_position = next((pos for pos in existing_positions if pos.asset == base_asset), None)
                if existing_position and asset.endswith('.STAKED'):
                    balance_diff = abs(balance - float(existing_position.quantity.value))
                    
                    # If there's a significant difference, update the position with exchange balance
                    if balance_diff > max(balance * 0.001, 1.0):
                        self._logger.info(
                            f"Updating {base_asset} position with staked balance: "
                            f"Database={existing_position.quantity.value:.6f}, "
                            f"Exchange (staked)={balance:.6f}"
                        )
                        # Update the existing position quantity with the exchange balance
                        from godzillabot.core.value_objects import Quantity
                        existing_position.quantity = Quantity(Decimal(str(balance)))
                    continue
                else:
                    # Regular non-staked asset, only skip if balances match closely
                    if existing_position:
                        balance_diff = abs(balance - float(existing_position.quantity.value))
                        if balance_diff < max(balance * 0.001, 1.0):
                            continue
            
            # Create virtual position for this holding
            # Use current market price as entry price (since we don't have trade history)
            try:
                from godzillabot.core.value_objects import TradingPair
                
                # For staked assets, use the base asset for market data
                trading_asset = base_asset
                
                # Check if this asset is supported for trading (has configured pairs)
                supported_pairs = self._get_supported_trading_pairs()
                pair_symbol = f"{trading_asset}/{base_currency}"
                
                # CRITICAL: Only create virtual positions for assets in supported trading pairs
                # This prevents monitoring positions for assets we don't trade (SOL, TRX, etc.)
                if pair_symbol not in supported_pairs:
                    # Skip this asset - it's not in our trading pairs configuration
                    # Don't create virtual positions for assets we don't trade
                    self._logger.debug(
                        f"Skipping virtual position for {trading_asset}: "
                        f"not in supported trading pairs ({pair_symbol})"
                    )
                    continue
                
                pair = TradingPair(trading_asset, base_currency)
                market_data = await self._market_data_repo.get_latest(pair)
                
                if market_data:
                    entry_price = market_data.last
                else:
                    self._logger.warning(f"No market data for {trading_asset}, skipping virtual position")
                    continue
                
                # Create position with base asset (not display name) for market data compatibility
                is_staked = asset.endswith('.STAKED')
                display_name = f"{base_asset} (Staked)" if is_staked else asset
                    
                virtual_position = Position(
                    asset=base_asset,  # Use base asset for market data lookup
                    quantity=Quantity(balance),
                    entry_price=entry_price,
                    is_closed=False
                )
                
                virtual_positions.append(virtual_position)
                # Virtual position created - detailed info moved to structured logs
                
            except Exception as e:
                self._logger.warning(f"Failed to create virtual position for {asset}: {e}")
                continue
        
        # Log summary of unsupported assets
        unsupported_assets = []
        for asset, balance in all_balances.items():
            if balance > 0 and asset not in ['USD', 'USDT']:
                base_asset = get_base_asset(asset)
                pair_symbol = f"{base_asset}/{base_currency}"
                supported_pairs = self._get_supported_trading_pairs()
                if pair_symbol not in supported_pairs:
                    unsupported_assets.append(f"{asset} ({balance:.6f})")
        
        # Unsupported assets detected - detailed info moved to structured logs
        
        return virtual_positions
    
    def _create_kraken_cost_basis_fn(self, exchange_service: Optional[Any]):
        """Create a function to fetch cost basis from Kraken API.
        
        Returns None if exchange service doesn't support Kraken cost basis fetch.
        """
        if not exchange_service:
            return None
        
        if not hasattr(exchange_service, 'get_cost_basis_from_kraken'):
            return None
        
        async def get_kraken_cost_basis(asset: str, quote_currency: str = 'USD', current_holding: Optional[Any] = None):
            """Fetch cost basis directly from Kraken API."""
            try:
                return await exchange_service.get_cost_basis_from_kraken(
                    asset=asset,
                    quote_currency=quote_currency,
                    current_holding=current_holding
                )
            except Exception as e:
                self._logger.warning(f"Failed to fetch Kraken cost basis for {asset}: {e}")
                return None
        
        return get_kraken_cost_basis
