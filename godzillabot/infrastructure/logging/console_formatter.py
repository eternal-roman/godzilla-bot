"""Console formatter for clean, minimal output."""

import logging
from datetime import datetime
from typing import Dict, Any

from godzillabot.shared.constants import Colors, LogLevels, DisplaySymbols


class ConsoleFormatter(logging.Formatter):
    """Formatter for clean console output matching original bot style."""
    
    # Level to format mapping
    LEVEL_FORMATS = {
        'DEBUG': (Colors.DIM, '[Debug]'),
        'INFO': (Colors.INFO, '[Info]'),
        'SUCCESS': (Colors.SUCCESS, '[Success]'),
        'WARNING': (Colors.WARNING, '[Warning]'),
        'ERROR': (Colors.ERROR, '[Error]'),
        'CRITICAL': (Colors.ERROR + Colors.BOLD, '[CRITICAL]'),
        'SYSTEM': (Colors.SYSTEM, '[System]'),
    }
    
    def __init__(self, show_time: bool = False, show_name: bool = False):
        """Initialize formatter.
        
        Args:
            show_time: Whether to show timestamps
            show_name: Whether to show logger names
        """
        super().__init__()
        self.show_time = show_time
        self.show_name = show_name
        
        # Add custom log levels
        logging.addLevelName(LogLevels.SUCCESS, "SUCCESS")
        logging.addLevelName(LogLevels.SYSTEM, "SYSTEM")
    
    def format(self, record: logging.LogRecord) -> str:
        """Format log record for console output.
        
        Args:
            record: Log record to format
            
        Returns:
            Formatted message string
        """
        # Get level-specific formatting
        color, prefix = self.LEVEL_FORMATS.get(
            record.levelname,
            (Colors.RESET, f'[{record.levelname}]')
        )
        
        # Build message parts
        parts = []
        
        # Optional timestamp
        if self.show_time:
            timestamp = datetime.fromtimestamp(record.created).strftime('%H:%M:%S')
            parts.append(f"{Colors.DIM}{timestamp}{Colors.RESET}")
        
        # Optional logger name
        if self.show_name:
            parts.append(f"{Colors.DIM}{record.name}{Colors.RESET}")
        
        # Level indicator with color
        parts.append(f"{color}{prefix}{Colors.RESET}")
        
        # Message
        message = record.getMessage()
        
        # Handle special formatting for clean output
        if self._is_separator_line(message):
            # Don't add prefix for separator lines
            return message
        elif self._is_portfolio_display(message):
            # Portfolio displays get special formatting
            return self._format_portfolio_display(message)
        else:
            # Regular message
            parts.append(message)
        
        # Join parts with space
        formatted = ' '.join(parts)
        
        # Add exception info if present
        if record.exc_info:
            formatted += '\n' + self.formatException(record.exc_info)
        
        return formatted
    
    def _is_separator_line(self, message: str) -> bool:
        """Check if message is a separator line."""
        return (
            message.strip() == DisplaySymbols.SEPARATOR * 50 or
            message.strip().startswith('=' * 20) or
            message.strip().startswith('-' * 20)
        )
    
    def _is_portfolio_display(self, message: str) -> bool:
        """Check if message is a portfolio display."""
        return any(marker in message for marker in [
            'CURRENT PORTFOLIO:',
            'MARKET STATUS:',
            'RECENT TRADES:',
            'HOLDINGS BREAKDOWN:'
        ])
    
    def _format_portfolio_display(self, message: str) -> str:
        """Format portfolio display messages."""
        # Portfolio displays should be shown as-is for clean formatting
        # Just ensure color codes are preserved
        lines = message.split('\n')
        formatted_lines = []
        
        for line in lines:
            # Highlight profit/loss indicators
            if '✓' in line and 'PROFIT' in line:
                line = line.replace('✓', f"{Colors.SUCCESS}✓")
                line = line.replace('PROFITABLE', f"PROFITABLE{Colors.RESET}")
            elif '⚠️' in line or 'LOSS' in line or 'BELOW COST' in line:
                line = line.replace('⚠️', f"{Colors.WARNING}⚠️")
                if 'BELOW COST BASIS' in line:
                    line = line.replace('BELOW COST BASIS', f"BELOW COST BASIS{Colors.RESET}")
                elif 'AT LOSS' in line:
                    line = line.replace('AT LOSS', f"AT LOSS{Colors.RESET}")
            
            # Highlight percentage changes
            if '+' in line and '%' in line:
                # Positive percentage
                import re
                line = re.sub(
                    r'(\+[\d.]+%)',
                    f"{Colors.SUCCESS}\\1{Colors.RESET}",
                    line
                )
            elif '-' in line and '%' in line and 'P&L:' in line:
                # Negative percentage in P&L
                import re
                line = re.sub(
                    r'(-[\d.]+%)',
                    f"{Colors.ERROR}\\1{Colors.RESET}",
                    line
                )
            
            formatted_lines.append(line)
        
        return '\n'.join(formatted_lines)