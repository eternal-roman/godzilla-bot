"""Exchange adapters for trading."""

from .kraken_adapter import KrakenExchangeAdapter, KrakenAssetMapper
from .paper_trading_adapter import PaperTradingAdapter

__all__ = [
    'KrakenExchangeAdapter',
    'KrakenAssetMapper',
    'PaperTradingAdapter'
]