"""Command parser for console interface."""

from dataclasses import dataclass
from typing import List, Dict, Any, Optional
import shlex


@dataclass
class Command:
    """Parsed command representation."""
    name: str
    args: List[str]
    kwargs: Dict[str, Any]
    raw: str


class CommandParser:
    """Parse user commands from console input."""
    
    def __init__(self):
        """Initialize command parser."""
        self._command_aliases = {
            'h': 'help',
            '?': 'help',
            'p': 'portfolio',
            'm': 'market',
            't': 'trades',
            'b': 'buy',
            's': 'sell',
            'c': 'close',
            'q': 'quit',
            'x': 'exit'
        }
    
    def parse(self, input_str: str) -> Command:
        """Parse input string into command.
        
        Args:
            input_str: Raw input string from user
            
        Returns:
            Parsed command object
        """
        input_str = input_str.strip()
        
        if not input_str:
            return Command(name='', args=[], kwargs={}, raw=input_str)
        
        try:
            # Split input using shell-like parsing
            parts = shlex.split(input_str)
        except ValueError:
            # Fallback to simple split if shlex fails
            parts = input_str.split()
        
        if not parts:
            return Command(name='', args=[], kwargs={}, raw=input_str)
        
        # Extract command name
        cmd_name = parts[0].lower()
        
        # Apply aliases
        cmd_name = self._command_aliases.get(cmd_name, cmd_name)
        
        # Parse arguments and options
        args = []
        kwargs = {}
        
        i = 1
        while i < len(parts):
            part = parts[i]
            
            # Check for key=value format
            if '=' in part:
                key, value = part.split('=', 1)
                kwargs[key] = self._parse_value(value)
                i += 1
            # Check for --key value format
            elif part.startswith('--'):
                key = part[2:]
                if i + 1 < len(parts) and not parts[i + 1].startswith('-'):
                    kwargs[key] = self._parse_value(parts[i + 1])
                    i += 2
                else:
                    kwargs[key] = True
                    i += 1
            # Check for -k value format
            elif part.startswith('-') and len(part) == 2:
                key = part[1:]
                if i + 1 < len(parts) and not parts[i + 1].startswith('-'):
                    kwargs[key] = self._parse_value(parts[i + 1])
                    i += 2
                else:
                    kwargs[key] = True
                    i += 1
            else:
                args.append(part)
                i += 1
        
        return Command(
            name=cmd_name,
            args=args,
            kwargs=kwargs,
            raw=input_str
        )
    
    def _parse_value(self, value: str) -> Any:
        """Parse string value to appropriate type.
        
        Args:
            value: String value to parse
            
        Returns:
            Parsed value with appropriate type
        """
        # Try to parse as number
        try:
            if '.' in value:
                return float(value)
            else:
                return int(value)
        except ValueError:
            pass
        
        # Check for boolean
        if value.lower() in ('true', 'yes', 'on', '1'):
            return True
        elif value.lower() in ('false', 'no', 'off', '0'):
            return False
        
        # Return as string
        return value
    
    def get_help(self) -> str:
        """Get help text for available commands."""
        help_text = """
Available Commands:
  help, h, ?           Show this help message
  portfolio, p         Display portfolio status
  market, m [pair]     Display market data
  trades, t            Display trade history
  buy <pair> <amount>  Place a buy order
  sell <pair> <amount> Place a sell order
  close <asset>        Close a position
  status               Show bot status
  config               Display current configuration
  start                Start trading
  stop                 Stop trading
  quit, exit, q, x     Exit the application

Command Options:
  --price <value>      Specify limit price
  --type <type>        Order type (market, limit)
  --stop-loss <price>  Set stop loss
  --take-profit <price> Set take profit
  --confidence <value> Minimum confidence threshold

Examples:
  buy BTC/USD 0.1 --price 50000 --stop-loss 48000
  sell ADA/USD 1000 --type market
  market BTC/USD
  portfolio
"""
        return help_text.strip()