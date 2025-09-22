"""Core value objects for the trading domain."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Union, Self
import uuid
import re


class InvalidValueError(ValueError):
    """Raised when a value object receives invalid data."""
    pass


@dataclass(frozen=True)
class Price:
    """Represents a price value."""
    
    value: Decimal
    
    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        """Initialize a Price.
        
        Args:
            value: The price value
            
        Raises:
            InvalidValueError: If the price is negative
        """
        decimal_value = Decimal(str(value))
        if decimal_value < 0:
            raise InvalidValueError("Price cannot be negative")
        object.__setattr__(self, 'value', decimal_value)
    
    def __str__(self) -> str:
        """Return string representation with 2 decimal places."""
        return str(self.value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"Price('{self.value}')"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, Price):
            return NotImplemented
        return self.value == other.value
    
    def __lt__(self, other: 'Price') -> bool:
        """Less than comparison."""
        return self.value < other.value
    
    def __le__(self, other: 'Price') -> bool:
        """Less than or equal comparison."""
        return self.value <= other.value
    
    def __gt__(self, other: 'Price') -> bool:
        """Greater than comparison."""
        return self.value > other.value
    
    def __ge__(self, other: 'Price') -> bool:
        """Greater than or equal comparison."""
        return self.value >= other.value
    
    def __add__(self, other: 'Price') -> 'Price':
        """Add two prices."""
        return Price(self.value + other.value)
    
    def __sub__(self, other: 'Price') -> 'Price':
        """Subtract two prices."""
        return Price(self.value - other.value)
    
    def __mul__(self, other: Union[int, float, Decimal]) -> 'Price':
        """Multiply price by a scalar."""
        return Price(self.value * Decimal(str(other)))
    
    def __truediv__(self, other: Union[int, float, Decimal]) -> 'Price':
        """Divide price by a scalar."""
        return Price(self.value / Decimal(str(other)))


@dataclass(frozen=True)
class Quantity:
    """Represents a quantity/amount."""
    
    value: Decimal
    
    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        """Initialize a Quantity.
        
        Args:
            value: The quantity value
            
        Raises:
            InvalidValueError: If the quantity is negative
        """
        decimal_value = Decimal(str(value))
        if decimal_value < 0:
            raise InvalidValueError("Quantity cannot be negative")
        object.__setattr__(self, 'value', decimal_value)
    
    def is_zero(self) -> bool:
        """Check if quantity is zero."""
        return self.value == 0
    
    def __str__(self) -> str:
        """Return string representation."""
        # Use 8 decimal places for crypto quantities, removing trailing zeros
        quantized = self.value.quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP)
        return str(quantized).rstrip('0').rstrip('.')
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"Quantity('{self.value}')"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, Quantity):
            return NotImplemented
        return self.value == other.value
    
    def __lt__(self, other: 'Quantity') -> bool:
        """Less than comparison."""
        return self.value < other.value
    
    def __le__(self, other: 'Quantity') -> bool:
        """Less than or equal comparison."""
        return self.value <= other.value
    
    def __gt__(self, other: 'Quantity') -> bool:
        """Greater than comparison."""
        return self.value > other.value
    
    def __ge__(self, other: 'Quantity') -> bool:
        """Greater than or equal comparison."""
        return self.value >= other.value
    
    def __add__(self, other: 'Quantity') -> 'Quantity':
        """Add two quantities."""
        return Quantity(self.value + other.value)
    
    def __sub__(self, other: 'Quantity') -> 'Quantity':
        """Subtract two quantities."""
        return Quantity(self.value - other.value)
    
    def __mul__(self, other: Union[int, float, Decimal]) -> 'Quantity':
        """Multiply quantity by a scalar."""
        return Quantity(self.value * Decimal(str(other)))
    
    def __truediv__(self, other: Union[int, float, Decimal]) -> 'Quantity':
        """Divide quantity by a scalar."""
        return Quantity(self.value / Decimal(str(other)))


@dataclass(frozen=True)
class Volume:
    """Represents a trading volume."""
    
    value: Decimal
    
    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        """Initialize a Volume.
        
        Args:
            value: The volume value
            
        Raises:
            InvalidValueError: If the volume is negative
        """
        decimal_value = Decimal(str(value))
        if decimal_value < 0:
            raise InvalidValueError("Volume cannot be negative")
        object.__setattr__(self, 'value', decimal_value)
    
    def __str__(self) -> str:
        """Return string representation."""
        return str(self.value.quantize(Decimal('0.000000001'), rounding=ROUND_HALF_UP))
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"Volume('{self.value}')"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, Volume):
            return NotImplemented
        return self.value == other.value


@dataclass(frozen=True)
class Money:
    """Represents a monetary amount with currency."""
    
    amount: Decimal
    currency: str
    
    def __init__(self, amount: Union[str, int, float, Decimal], currency: str) -> None:
        """Initialize Money.
        
        Args:
            amount: The monetary amount (can be negative for losses)
            currency: The currency code (e.g., 'USD')
        """
        decimal_amount = Decimal(str(amount))
        object.__setattr__(self, 'amount', decimal_amount)
        object.__setattr__(self, 'currency', currency.upper())
    
    def __str__(self) -> str:
        """Return formatted string representation."""
        formatted = f"{self.amount:,.2f}"
        if self.currency == "USD":
            return f"${formatted}"
        return f"{formatted} {self.currency}"
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"Money('{self.amount}', '{self.currency}')"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, Money):
            return NotImplemented
        return self.amount == other.amount and self.currency == other.currency
    
    def __add__(self, other: 'Money') -> 'Money':
        """Add two monetary amounts."""
        if self.currency != other.currency:
            raise InvalidValueError(f"Currency mismatch: {self.currency} != {other.currency}")
        return Money(self.amount + other.amount, self.currency)
    
    def __sub__(self, other: 'Money') -> 'Money':
        """Subtract two monetary amounts."""
        if self.currency != other.currency:
            raise InvalidValueError(f"Currency mismatch: {self.currency} != {other.currency}")
        return Money(self.amount - other.amount, self.currency)


@dataclass(frozen=True)
class TradingPair:
    """Represents a trading pair (e.g., BTC/USD)."""
    
    base: str
    quote: str
    
    def __init__(self, base: str, quote: str) -> None:
        """Initialize a trading pair.
        
        Args:
            base: The base currency (e.g., 'BTC')
            quote: The quote currency (e.g., 'USD')
        """
        object.__setattr__(self, 'base', base.upper())
        object.__setattr__(self, 'quote', quote.upper())
    
    @classmethod
    def from_symbol(cls, symbol: str) -> 'TradingPair':
        """Create from a symbol string.
        
        Args:
            symbol: Trading pair symbol (e.g., 'BTC/USD')
            
        Returns:
            TradingPair instance
            
        Raises:
            InvalidValueError: If symbol format is invalid
        """
        match = re.match(r'^([A-Z]+)/([A-Z]+)$', symbol.upper())
        if not match:
            raise InvalidValueError(f"Invalid trading pair symbol: {symbol}")
        return cls(match.group(1), match.group(2))
    
    @classmethod
    def from_string(cls, symbol: str) -> 'TradingPair':
        """Alias for from_symbol for backward compatibility."""
        return cls.from_symbol(symbol)
    
    @property
    def symbol(self) -> str:
        """Get the symbol representation."""
        return f"{self.base}/{self.quote}"
    
    def __str__(self) -> str:
        """Return string representation."""
        return self.symbol
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"TradingPair('{self.base}', '{self.quote}')"


@dataclass(frozen=True)
class Percentage:
    """Represents a percentage value."""
    
    value: Decimal
    
    def __init__(self, value: Union[str, int, float, Decimal], allow_extended_range: bool = False) -> None:
        """Initialize a Percentage.
        
        Args:
            value: The percentage value
            allow_extended_range: If True, allows negative and >100% values (for P&L calculations)
            
        Raises:
            InvalidValueError: If value is invalid for the chosen range
        """
        decimal_value = Decimal(str(value))
        
        if not allow_extended_range and not (0 <= decimal_value <= 100):
            raise InvalidValueError("Percentage must be between 0 and 100")
        elif allow_extended_range and (decimal_value < -1000 or decimal_value > 10000):
            # Set reasonable bounds for P&L percentages (-1000% to +10000%)
            raise InvalidValueError("Percentage must be between -1000% and +10000%")
            
        object.__setattr__(self, 'value', decimal_value)
    
    @classmethod
    def from_decimal(cls, decimal: Union[float, Decimal]) -> 'Percentage':
        """Create from decimal representation (e.g., 0.505 -> 50.5%)."""
        return cls(Decimal(str(decimal)) * 100)
    
    def to_decimal(self) -> Decimal:
        """Convert to decimal representation (e.g., 50.5% -> 0.505)."""
        return self.value / 100
    
    def __str__(self) -> str:
        """Return string representation."""
        return f"{self.value}%"
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"Percentage({self.value})"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, Percentage):
            return NotImplemented
        return self.value == other.value
    
    def __add__(self, other: 'Percentage') -> 'Percentage':
        """Add two percentages."""
        return Percentage(self.value + other.value)
    
    def __sub__(self, other: 'Percentage') -> 'Percentage':
        """Subtract two percentages."""
        return Percentage(self.value - other.value)


@dataclass(frozen=True)
class TradeId:
    """Represents a unique trade identifier."""
    
    value: str
    
    def __init__(self, value: str) -> None:
        """Initialize a TradeId.
        
        Args:
            value: The trade ID string (UUID or exchange-specific format)
            
        Raises:
            InvalidValueError: If the value is empty or invalid
        """
        if not value or not isinstance(value, str) or len(value.strip()) == 0:
            raise InvalidValueError(f"Invalid trade ID: value cannot be empty")
        
        # Allow UUID format or exchange-specific formats (like Kraken's format)
        cleaned_value = value.strip()
        
        # Validate it's a reasonable trade ID format
        if len(cleaned_value) < 3 or len(cleaned_value) > 100:
            raise InvalidValueError(f"Invalid trade ID format: {value}")
        
        object.__setattr__(self, 'value', cleaned_value)
    
    @classmethod
    def generate(cls) -> 'TradeId':
        """Generate a new unique trade ID."""
        return cls(str(uuid.uuid4()))
    
    def __str__(self) -> str:
        """Return string representation."""
        return self.value
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"TradeId('{self.value}')"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, TradeId):
            return NotImplemented
        return self.value == other.value


@dataclass(frozen=True)
class ConfidenceScore:
    """Represents an AI confidence score (0.0 to 1.0)."""
    
    value: Decimal
    
    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        """Initialize a ConfidenceScore.
        
        Args:
            value: The confidence value (0.0 to 1.0)
            
        Raises:
            InvalidValueError: If value is not between 0.0 and 1.0
        """
        decimal_value = Decimal(str(value))
        if not (Decimal('0') <= decimal_value <= Decimal('1')):
            raise InvalidValueError("Confidence score must be between 0.0 and 1.0")
        object.__setattr__(self, 'value', decimal_value)
    
    @classmethod
    def from_percentage(cls, percentage: Union[float, int, Decimal]) -> 'ConfidenceScore':
        """Create from percentage (e.g., 75% -> 0.75)."""
        return cls(Decimal(str(percentage)) / 100)
    
    def to_percentage(self) -> Decimal:
        """Convert to percentage (e.g., 0.75 -> 75)."""
        return self.value * 100
    
    def __str__(self) -> str:
        """Return string representation as percentage."""
        return f"{self.to_percentage():.1f}%"
    
    def __repr__(self) -> str:
        """Return detailed representation."""
        return f"ConfidenceScore({self.value})"
    
    def __eq__(self, other: object) -> bool:
        """Check equality."""
        if not isinstance(other, ConfidenceScore):
            return NotImplemented
        return self.value == other.value
    
    def __lt__(self, other: 'ConfidenceScore') -> bool:
        """Less than comparison."""
        return self.value < other.value
    
    def __le__(self, other: 'ConfidenceScore') -> bool:
        """Less than or equal comparison."""
        return self.value <= other.value
    
    def __gt__(self, other: 'ConfidenceScore') -> bool:
        """Greater than comparison."""
        return self.value > other.value
    
    def __ge__(self, other: 'ConfidenceScore') -> bool:
        """Greater than or equal comparison."""
        return self.value >= other.value