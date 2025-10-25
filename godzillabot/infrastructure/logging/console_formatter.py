"""Console formatter with professional trading interface."""

import logging
from datetime import datetime
from typing import Dict, Any
import re

from godzillabot.shared.constants import Colors, LogLevels, DisplaySymbols


class ConsoleFormatter(logging.Formatter):
    """Console formatter with professional trading interface formatting."""
    
    # Level to format mapping with professional colors
    LEVEL_FORMATS = {
        'DEBUG': (Colors.DIM, '[Debug]'),
        'INFO': (Colors.INFO, '[Info]'),
        'SUCCESS': (Colors.SUCCESS, '[Success]'),
        'WARNING': (Colors.WARNING, '[Warning]'),
        'ERROR': (Colors.ERROR, '[Error]'),
        'CRITICAL': (Colors.ERROR + Colors.BOLD, '[CRITICAL]'),
        'SYSTEM': (Colors.SYSTEM, '[System]'),
    }
    
    # Action tag patterns for enhanced formatting
    ACTION_TAG_PATTERNS = {
        r'\[BUY[|\s][^\]]*\]': Colors.SUCCESS,
        r'\[SELL[|\s][^\]]*\]': Colors.ERROR,
        r'\[HOLD[|\s][^\]]*\]': Colors.WARNING,
        r'\[Cycle\s+\d+\]': Colors.SYSTEM,
        r'\[Market Data\]': Colors.INFO,
        r'\[AI Decision\]': Colors.INFO,
        r'\[Analysis\]': Colors.INFO,
        r'\[Workflow\]': Colors.INFO,
        r'\[Portfolio\]': Colors.INFO,
        r'\[Trade Executed\]': Colors.SUCCESS,
        r'\[System\]': Colors.SYSTEM,
        r'\[Error\]': Colors.ERROR,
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
        """Format with professional trading interface.
        
        Args:
            record: Log record to format
            
        Returns:
            Formatted message string with action tags and visual partitioning
        """
        # Get level-specific formatting
        color, prefix = self.LEVEL_FORMATS.get(
            record.levelname,
            (Colors.RESET, f'[{record.levelname}]')
        )
        
        # Message
        message = record.getMessage()
        
        # Handle special formatting patterns for trading interface
        if self._is_separator_line(message):
            # Don't add prefix for separator lines - preserve visual partitioning
            return self._format_separator_line(message)
        elif self._is_portfolio_display(message):
            # Portfolio displays get special formatting
            return self._format_portfolio_display(message)
        elif self._is_visual_partition(message):
            # Blank lines for visual separation
            return ""
        else:
            # Message formatting with action tags
            formatted_message = self._enhance_message_formatting(message)
            
            # Build message parts
            parts = []
            
            # Optional timestamp
            if self.show_time:
                timestamp = datetime.fromtimestamp(record.created).strftime('%H:%M:%S')
                parts.append(f"{Colors.DIM}{timestamp}{Colors.RESET}")
            
            # Optional logger name
            if self.show_name:
                parts.append(f"{Colors.DIM}{record.name}{Colors.RESET}")
            
            # Skip level prefix if message already has action tags
            if not self._has_action_tags(message):
                parts.append(f"{color}{prefix}{Colors.RESET}")
            
            # Formatted message
            parts.append(formatted_message)
            
            # Join parts with appropriate spacing
            if self._has_action_tags(message) or self.show_time or self.show_name:
                formatted = ' '.join(parts)
            else:
                # For clean action tag messages, don't add extra prefixes
                formatted = formatted_message
        
        # Add exception info if present
        if record.exc_info:
            formatted += '\n' + self.formatException(record.exc_info)
        
        return formatted
    
    def _enhance_message_formatting(self, message: str) -> str:
        """Enhance message with professional action tag coloring."""
        enhanced_message = message
        
        # Apply action tag coloring
        for pattern, color in self.ACTION_TAG_PATTERNS.items():
            enhanced_message = re.sub(
                pattern,
                lambda m: f"{color}{m.group(0)}{Colors.RESET}",
                enhanced_message
            )
        
        # Enhance profit/loss indicators
        enhanced_message = self._enhance_pnl_indicators(enhanced_message)
        
        # Enhance percentage changes
        enhanced_message = self._enhance_percentage_changes(enhanced_message)
        
        return enhanced_message
    
    def _enhance_pnl_indicators(self, message: str) -> str:
        """Enhance profit/loss indicators with colors."""
        # Positive P&L
        message = re.sub(
            r'(\+\$[\d,]+\.?\d*)',
            f"{Colors.SUCCESS}\\1{Colors.RESET}",
            message
        )
        
        # Negative P&L
        message = re.sub(
            r'(-\$[\d,]+\.?\d*)',
            f"{Colors.ERROR}\\1{Colors.RESET}",
            message
        )
        
        # Status indicators
        message = re.sub(
            r'(✓\s*PROFITABLE|📈\s*PROFITABLE)',
            f"{Colors.SUCCESS}\\1{Colors.RESET}",
            message
        )
        
        message = re.sub(
            r'(⚠️\s*AT LOSS|⚠️\s*BELOW COST BASIS|📉\s*AT LOSS)',
            f"{Colors.WARNING}\\1{Colors.RESET}",
            message
        )
        
        return message
    
    def _enhance_percentage_changes(self, message: str) -> str:
        """Enhance percentage changes with colors."""
        # Positive percentages
        message = re.sub(
            r'(\+[\d.]+%)',
            f"{Colors.SUCCESS}\\1{Colors.RESET}",
            message
        )
        
        # Negative percentages in P&L context
        message = re.sub(
            r'(P&L:.*?)(-[\d.]+%)',
            f"\\1{Colors.ERROR}\\2{Colors.RESET}",
            message
        )
        
        return message
    
    def _has_action_tags(self, message: str) -> bool:
        """Check if message has action tags."""
        for pattern in self.ACTION_TAG_PATTERNS.keys():
            if re.search(pattern, message):
                return True
        return False
    
    def _is_separator_line(self, message: str) -> bool:
        """Check if message is a separator line."""
        stripped = message.strip()
        return (
            stripped == DisplaySymbols.SEPARATOR * 50 or
            stripped.startswith('=' * 20) or
            stripped.startswith('-' * 20) or
            all(c in '═-_' for c in stripped) and len(stripped) > 10
        )
    
    def _is_portfolio_display(self, message: str) -> bool:
        """Check if message is a portfolio display."""
        return any(marker in message for marker in [
            'CURRENT PORTFOLIO:',
            'PORTFOLIO VALUE:',
            'HOLDINGS BREAKDOWN:',
            'UNREALIZED P&L:',
            'MARKET STATUS:',
            'RECENT TRADES:'
        ])
    
    def _is_visual_partition(self, message: str) -> bool:
        """Check if message is a visual partition (blank line)."""
        return message.strip() == ""
    
    def _format_separator_line(self, message: str) -> str:
        """Format separator lines with consistent styling."""
        stripped = message.strip()
        if '═' in stripped:
            return f"{Colors.INFO}{stripped}{Colors.RESET}"
        elif '=' in stripped:
            return f"{Colors.INFO}{stripped}{Colors.RESET}"
        else:
            return f"{Colors.DIM}{stripped}{Colors.RESET}"
    
    def _format_portfolio_display(self, message: str) -> str:
        """Portfolio display formatting with professional interface."""
        lines = message.split('\n')
        formatted_lines = []
        
        for line in lines:
            # Skip empty lines
            if not line.strip():
                formatted_lines.append("")
                continue
            
            # Header formatting
            if 'PORTFOLIO VALUE:' in line:
                line = f"{Colors.INFO}{line}{Colors.RESET}"
            elif 'HOLDINGS BREAKDOWN:' in line:
                line = f"{Colors.INFO}{line}{Colors.RESET}"
            
            # Position line formatting (bullet points)
            elif line.strip().startswith('•'):
                # Main position lines stay clean
                formatted_lines.append(line)
                continue
            
            # Cost basis lines (└─)
            elif '└─ Cost Basis:' in line:
                formatted_lines.append(line)
                continue
            
            # P&L lines with status indicators
            elif '└─ Current Value:' in line or 'P&L:' in line:
                # P&L formatting
                line = self._enhance_pnl_indicators(line)
                line = self._enhance_percentage_changes(line)
                
            # Total P&L formatting
            elif 'UNREALIZED P&L:' in line:
                line = f"{Colors.INFO}UNREALIZED P&L:{Colors.RESET}" + line.replace('UNREALIZED P&L:', '')
                line = self._enhance_pnl_indicators(line)
                
                # Status formatting
                if '📈 PROFITABLE' in line:
                    line = line.replace('📈 PROFITABLE', f"{Colors.SUCCESS}📈 PROFITABLE{Colors.RESET}")
                elif '⚠️ AT LOSS' in line:
                    line = line.replace('⚠️ AT LOSS', f"{Colors.WARNING}⚠️ AT LOSS{Colors.RESET}")
                elif '📉 AT LOSS' in line:
                    line = line.replace('📉 AT LOSS', f"{Colors.ERROR}📉 AT LOSS{Colors.RESET}")
            
            # Status indicators in position lines
            if '⚠️ BELOW COST BASIS' in line:
                line = line.replace('⚠️ BELOW COST BASIS', f"{Colors.WARNING}⚠️ BELOW COST BASIS{Colors.RESET}")
            elif '📈 PROFITABLE' in line:
                line = line.replace('📈 PROFITABLE', f"{Colors.SUCCESS}📈 PROFITABLE{Colors.RESET}")
            elif '📉 AT LOSS' in line:
                line = line.replace('📉 AT LOSS', f"{Colors.ERROR}📉 AT LOSS{Colors.RESET}")
            
            formatted_lines.append(line)
        
        return '\n'.join(formatted_lines)