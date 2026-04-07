"""Application-wide constants."""

from typing import Dict

# ---------------------------------------------------------------------------
# USD-equivalent currency handling
# ---------------------------------------------------------------------------
# All quote currencies treated as 1:1 USD for cost basis, portfolio cash,
# and trade history import.  Add new stablecoins here — every consumer
# imports from this single source of truth.
USD_EQUIVALENTS = frozenset({'USD', 'USDC', 'USDT'})

# Broader set including non-Kraken stablecoins (used for implicit-quote
# trade generation in FIFO cost basis).
USD_STABLECOINS = frozenset({'USDC', 'USDT', 'DAI'})

# Suffixes for filtering trade symbols (e.g., '/USD', '/USDC', '/USDT').
# Ordered longest-first so endswith matching is unambiguous.
USD_QUOTE_SUFFIXES = ('/USDT', '/USDC', '/USD')

# Quote currencies for pair normalization (URL parsing).
# Ordered longest-first to prevent partial matches (USDC before USD).
QUOTE_CURRENCIES = ('USDC', 'USDT', 'USD', 'EUR', 'GBP', 'BTC', 'ETH')


def get_cash_balance(balances: Dict[str, float]) -> float:
    """Sum all USD-equivalent balances."""
    return sum(balances.get(c, 0.0) for c in USD_EQUIVALENTS)


def is_cash_asset(asset: str) -> bool:
    """Check if asset is USD or a USD-equivalent stablecoin."""
    return asset in USD_EQUIVALENTS


class Colors:
    """ANSI color codes for console output."""
    RESET = "\033[0m"
    BOLD = "\033[1m"

    # Status colors
    SUCCESS = "\033[92m"  # Green
    ERROR = "\033[91m"    # Red
    WARNING = "\033[93m"  # Yellow
    INFO = "\033[96m"     # Cyan
    SYSTEM = "\033[95m"   # Magenta

    # Content colors
    PRICE = "\033[97m"    # White
    PROFIT = "\033[92m"   # Green
    LOSS = "\033[91m"     # Red
    NEUTRAL = "\033[90m"  # Gray
    HEADER = "\033[94m"   # Blue

    # Box drawing
    LINE = "="
    SUBLINE = "-"
    TREE = "|-- "
    SUBTREE = " |-- "
