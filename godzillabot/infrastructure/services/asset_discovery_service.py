"""Asset discovery service for dynamic trading pair management."""

import asyncio
from typing import List, Set, Dict, Any, Optional
from datetime import datetime

from godzillabot.core.value_objects import TradingPair
from godzillabot.core.utils.asset_utils import get_base_asset
from godzillabot.infrastructure.logging import StructuredLogger
from godzillabot.shared.constants import Colors


class AssetDiscoveryService:
    """Service for discovering and managing new assets dynamically."""
    
    def __init__(
        self,
        market_data_repo,
        exchange_service,
        config_loader,
        config_file: str = "config.json",
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize asset discovery service.
        
        Args:
            market_data_repo: Market data repository for fetching prices
            exchange_service: Exchange service for market data
            config_loader: Configuration loader for updating settings
            config_file: Path to configuration file (default: "config.json")
            logger: Optional logger
        """
        self._market_data_repo = market_data_repo
        self._exchange_service = exchange_service
        self._config_loader = config_loader
        self._config_file = config_file
        self._logger = logger or StructuredLogger(__name__)
        
        # Track discovered assets to avoid duplicate processing
        self._discovered_assets: Set[str] = set()
        self._last_discovery_time: Optional[datetime] = None
    
    async def discover_and_add_assets(
        self,
        portfolio_assets: List[str],
        base_currency: str = "USD"
    ) -> List[str]:
        """Discover new assets and add them to trading pairs.
        
        Args:
            portfolio_assets: List of asset names from portfolio
            base_currency: Base currency for trading pairs (default: USD)
            
        Returns:
            List of newly discovered trading pairs
        """
        try:
            # Get current supported pairs
            current_pairs = await self._get_current_trading_pairs()
            current_assets = self._extract_assets_from_pairs(current_pairs)
            
            # Find new assets
            new_assets = []
            for asset in portfolio_assets:
                base_asset = get_base_asset(asset)
                if base_asset not in current_assets and base_asset not in self._discovered_assets:
                    new_assets.append(base_asset)
            
            if not new_assets:
                return []
            
            # Process new assets
            newly_added_pairs = []
            for asset in new_assets:
                try:
                    pair_symbol = f"{asset}/{base_currency}"
                    
                    # Check if pair is tradeable on exchange
                    if await self._is_pair_tradeable(asset, base_currency):
                        # Add to configuration
                        await self._add_trading_pair(pair_symbol)
                        
                        # Fetch initial market data
                        await self._fetch_initial_market_data(asset, base_currency)
                        
                        newly_added_pairs.append(pair_symbol)
                        self._discovered_assets.add(asset)
                        
                        self._logger.info(
                            f"{Colors.SUCCESS}[Asset Discovery]{Colors.RESET} "
                            f"Added new trading pair: {pair_symbol}"
                        )
                    else:
                        self._logger.warning(
                            f"{Colors.WARNING}[Asset Discovery]{Colors.RESET} "
                            f"Asset {asset} not tradeable with {base_currency}, skipping"
                        )
                        
                except Exception as e:
                    self._logger.error(f"Failed to add asset {asset}: {e}")
                    continue
            
            if newly_added_pairs:
                self._last_discovery_time = datetime.now()
                self._logger.info(
                    f"{Colors.INFO}[Asset Discovery]{Colors.RESET} "
                    f"Successfully added {len(newly_added_pairs)} new trading pairs"
                )
            
            return newly_added_pairs
            
        except Exception as e:
            self._logger.error(f"Asset discovery failed: {e}")
            return []
    
    async def _get_current_trading_pairs(self) -> List[str]:
        """Get current trading pairs from configuration."""
        try:
            settings = self._config_loader.load_from_file(self._config_file)
            return settings.trading.pairs
        except Exception as e:
            self._logger.error(f"Failed to load trading pairs from config: {e}")
            raise RuntimeError(f"Cannot discover assets: failed to load trading pairs from config: {e}")
    
    def _extract_assets_from_pairs(self, pairs: List[str]) -> Set[str]:
        """Extract base assets from trading pair symbols."""
        assets = set()
        for pair in pairs:
            try:
                trading_pair = TradingPair.from_symbol(pair)
                assets.add(trading_pair.base)
            except Exception:
                continue
        return assets
    
    async def _is_pair_tradeable(self, asset: str, base_currency: str) -> bool:
        """Check if a trading pair is tradeable on the exchange."""
        try:
            pair = TradingPair(asset, base_currency)
            # Try to fetch market data to verify pair exists
            market_data = await self._exchange_service.get_market_data(pair)
            return market_data is not None
        except Exception:
            return False
    
    async def _add_trading_pair(self, pair_symbol: str) -> None:
        """Add a new trading pair to the configuration."""
        try:
            # Load current configuration
            settings = self._config_loader.load_from_file(self._config_file)
            
            # Add new pair if not already present
            if pair_symbol not in settings.trading.pairs:
                settings.trading.pairs.append(pair_symbol)
                
                # Save updated configuration
                self._config_loader.save_to_file(settings, self._config_file)
                
                self._logger.info(f"Added {pair_symbol} to trading configuration")
            
        except Exception as e:
            self._logger.error(f"Failed to add trading pair {pair_symbol}: {e}")
            raise
    
    async def _fetch_initial_market_data(self, asset: str, base_currency: str) -> None:
        """Fetch initial market data for a new trading pair."""
        try:
            pair = TradingPair(asset, base_currency)
            
            # Log Kraken module messaging for market data fetch
            self._logger.info(
                f"[Kraken] Fetching market data for newly discovered pair: {pair}"
            )
            
            market_data = await self._exchange_service.get_market_data(pair)
            
            if market_data:
                await self._market_data_repo.save(market_data)
                self._logger.info(
                    f"[Kraken] Successfully fetched and stored market data for {pair}. "
                    f"Price: ${market_data.last.value:.4f}"
                )
            else:
                self._logger.warning(
                    f"[Kraken] No market data available for {pair}. "
                    f"Pair may not be actively traded."
                )
                
        except Exception as e:
            self._logger.error(
                f"[Kraken] Failed to fetch market data for {asset}/{base_currency}: {e}"
            )
    
    async def refresh_discovered_assets(self) -> None:
        """Refresh market data for all discovered assets."""
        try:
            current_pairs = await self._get_current_trading_pairs()
            
            for pair_symbol in current_pairs:
                try:
                    pair = TradingPair.from_symbol(pair_symbol)
                    market_data = await self._exchange_service.get_market_data(pair)
                    
                    if market_data:
                        await self._market_data_repo.save(market_data)
                        
                except Exception as e:
                    self._logger.warning(f"Failed to refresh data for {pair_symbol}: {e}")
                    
        except Exception as e:
            self._logger.error(f"Failed to refresh discovered assets: {e}")
    
    def get_discovery_stats(self) -> Dict[str, Any]:
        """Get statistics about asset discovery."""
        return {
            "discovered_assets": list(self._discovered_assets),
            "last_discovery_time": self._last_discovery_time,
            "total_discovered": len(self._discovered_assets)
        }
