"""Application-wide constants."""


class Colors:
    """ANSI color codes for console output."""
    
    # Color codes matching original bot
    SYSTEM = '\033[38;5;171m'    # Purple (171)
    ERROR = '\033[38;5;196m'     # Red (196)
    WARNING = '\033[38;5;220m'   # Yellow (220)
    SUCCESS = '\033[38;5;34m'    # Green (34)
    INFO = '\033[38;5;39m'       # Blue (39)
    CLEANUP = '\033[38;5;45m'    # Light Blue (45)
    RESET = '\033[0m'            # Reset to default
    
    # Additional colors for formatting
    BOLD = '\033[1m'
    DIM = '\033[2m'
    UNDERLINE = '\033[4m'


class LogLevels:
    """Custom log levels."""
    
    SUCCESS = 25  # Between INFO (20) and WARNING (30)
    SYSTEM = 35   # Between WARNING (30) and ERROR (40)


class DisplaySymbols:
    """Unicode symbols for console display."""
    
    # Status indicators
    CHECK = '✓'
    CROSS = '✗'
    WARNING = '⚠️'
    INFO = 'ℹ️'
    HOURGLASS = '⏳'
    
    # Formatting
    BULLET = '•'
    BRANCH = '└─'
    SEPARATOR = '━'
    
    # Arrows
    UP = '↑'
    DOWN = '↓'
    RIGHT = '→'
    LEFT = '←'