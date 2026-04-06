"""Application-wide constants."""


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
