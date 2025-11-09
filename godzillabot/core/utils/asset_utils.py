"""Asset name parsing utilities."""

from typing import Tuple


def parse_asset_name(asset: str) -> Tuple[str, str]:
    """Parse asset name into base asset and suffix.
    
    Examples:
        'ADA.STAKED' -> ('ADA', 'STAKED')
        'BTC' -> ('BTC', '')
        'ETH.F' -> ('ETH', 'F')
    
    Args:
        asset: Asset name (may include suffix like .STAKED, .F, etc.)
        
    Returns:
        Tuple of (base_asset, suffix)
    """
    parts = asset.split('.')
    return parts[0], parts[1] if len(parts) > 1 else ''


def get_base_asset(asset: str) -> str:
    """Get base asset name (removes suffixes like .STAKED, .F).
    
    Args:
        asset: Asset name (may include suffix)
        
    Returns:
        Base asset name without suffix
    """
    return parse_asset_name(asset)[0]

