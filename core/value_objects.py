"""Core value objects for the trading domain."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Union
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
        decimal_value = Decimal(str(value))
        if decimal_value < 0:
            raise InvalidValueError("Price cannot be negative")
        object.__setattr__(self, 'value', decimal_value)

    def __str__(self) -> str:
        return str(self.value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))

    def __repr__(self) -> str:
        return f"Price('{self.value}')"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Price):
            return NotImplemented
        return self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)

    def __lt__(self, other: 'Price') -> bool:
        return self.value < other.value

    def __le__(self, other: 'Price') -> bool:
        return self.value <= other.value

    def __gt__(self, other: 'Price') -> bool:
        return self.value > other.value

    def __ge__(self, other: 'Price') -> bool:
        return self.value >= other.value

    def __add__(self, other: 'Price') -> 'Price':
        return Price(self.value + other.value)

    def __sub__(self, other: 'Price') -> Decimal:
        """Returns a ``Decimal`` delta, NOT a ``Price``.

        Subtraction is asymmetric with the other arithmetic operators on
        purpose: a price delta can be negative, but ``Price`` enforces a
        non-negative invariant, so returning ``Price`` here would raise on
        any delta where ``self < other``. Callers must treat the result
        as a scalar; wrap in ``Price()`` only after verifying non-negative.
        """
        return self.value - other.value

    def __mul__(self, other: Union[int, float, Decimal]) -> 'Price':
        return Price(self.value * Decimal(str(other)))

    __rmul__ = __mul__

    def __truediv__(self, other: Union[int, float, Decimal]) -> 'Price':
        return Price(self.value / Decimal(str(other)))


@dataclass(frozen=True)
class Quantity:
    """Represents a quantity/amount."""

    value: Decimal

    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        decimal_value = Decimal(str(value))
        if decimal_value < 0:
            raise InvalidValueError("Quantity cannot be negative")
        object.__setattr__(self, 'value', decimal_value)

    def is_zero(self) -> bool:
        return self.value == 0

    def __str__(self) -> str:
        quantized = self.value.quantize(Decimal('0.00000001'), rounding=ROUND_HALF_UP)
        return str(quantized).rstrip('0').rstrip('.')

    def __repr__(self) -> str:
        return f"Quantity('{self.value}')"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Quantity):
            return NotImplemented
        return self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)

    def __lt__(self, other: 'Quantity') -> bool:
        return self.value < other.value

    def __le__(self, other: 'Quantity') -> bool:
        return self.value <= other.value

    def __gt__(self, other: 'Quantity') -> bool:
        return self.value > other.value

    def __ge__(self, other: 'Quantity') -> bool:
        return self.value >= other.value

    def __add__(self, other: 'Quantity') -> 'Quantity':
        return Quantity(self.value + other.value)

    def __sub__(self, other: 'Quantity') -> Decimal:
        """Returns Decimal (not Quantity) for delta arithmetic, symmetric with Price.__sub__."""
        return self.value - other.value

    def __mul__(self, other: Union[int, float, Decimal]) -> 'Quantity':
        return Quantity(self.value * Decimal(str(other)))

    __rmul__ = __mul__

    def __truediv__(self, other: Union[int, float, Decimal]) -> 'Quantity':
        return Quantity(self.value / Decimal(str(other)))



@dataclass(frozen=True)
class Money:
    """Represents a monetary amount with currency.

    Aligned with ledger kernel standards:
    - Prefer Money.from_ for construction (rejects non-integer floats).
    - Amount may be negative for PnL/valuations (signed value); for journal lines use positive + side.
    - Exact Decimal arithmetic.
    """

    amount: Decimal
    currency: str

    def __init__(self, amount: Union[str, int, float, Decimal], currency: str) -> None:
        if isinstance(amount, float) and not amount.is_integer():
            raise InvalidValueError(
                "Non-integer float forbidden for Money construction (IEEE754 precision trap). "
                "Use str, int, or Decimal. See ledger kernel: Money.from_"
            )
        decimal_amount = Decimal(str(amount))
        object.__setattr__(self, 'amount', decimal_amount)
        object.__setattr__(self, 'currency', currency.upper())

    @classmethod
    def from_(cls, value: Union[str, int, Decimal], currency: str) -> "Money":
        """Strict construction matching ledger kernel Money.from_ .
        Rejects raw non-integer floats explicitly.
        """
        if isinstance(value, float):
            if not value.is_integer():
                raise InvalidValueError("Non-integer float forbidden; pass str(e.g. '123.45') or Decimal")
            value = int(value)
        return cls(value, currency)

    def __str__(self) -> str:
        quantized = self.amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        formatted = f"{quantized:,}"
        if self.currency == "USD":
            return f"${formatted}"
        return f"{formatted} {self.currency}"

    def __repr__(self) -> str:
        return f"Money('{self.amount}', '{self.currency}')"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return self.amount == other.amount and self.currency == other.currency

    def __hash__(self) -> int:
        return hash((self.amount, self.currency))

    def __add__(self, other: 'Money') -> 'Money':
        if self.currency != other.currency:
            raise InvalidValueError(f"Currency mismatch: {self.currency} != {other.currency}")
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: 'Money') -> 'Money':
        if self.currency != other.currency:
            raise InvalidValueError(f"Currency mismatch: {self.currency} != {other.currency}")
        return Money(self.amount - other.amount, self.currency)


@dataclass(frozen=True)
class TradingPair:
    """Represents a trading pair (e.g., BTC/USD)."""

    base: str
    quote: str

    def __init__(self, base: str, quote: str) -> None:
        object.__setattr__(self, 'base', base.upper())
        object.__setattr__(self, 'quote', quote.upper())

    @classmethod
    def from_symbol(cls, symbol: str) -> 'TradingPair':
        # Each side must contain at least one letter -- all-digit tickers are
        # not valid market symbols.
        match = re.match(
            r'^([A-Z0-9]*[A-Z][A-Z0-9]*)/([A-Z0-9]*[A-Z][A-Z0-9]*)$',
            symbol.upper(),
        )
        if not match:
            raise InvalidValueError(f"Invalid trading pair symbol: {symbol}")
        return cls(match.group(1), match.group(2))

    @property
    def symbol(self) -> str:
        return f"{self.base}/{self.quote}"

    def __str__(self) -> str:
        return self.symbol

    def __repr__(self) -> str:
        return f"TradingPair('{self.base}', '{self.quote}')"

    def __hash__(self) -> int:
        return hash((self.base, self.quote))


@dataclass(frozen=True)
class Percentage:
    """Represents a percentage value.

    ``allow_extended_range`` is a construction-time flag, not a value-object
    field: it affects the validity band but not identity. Two ``Percentage``
    instances with the same numeric value compare equal regardless of which
    construction flag was used.
    """

    value: Decimal

    def __init__(self, value: Union[str, int, float, Decimal], allow_extended_range: bool = False) -> None:
        decimal_value = Decimal(str(value))
        if not allow_extended_range and not (0 <= decimal_value <= 100):
            raise InvalidValueError("Percentage must be between 0 and 100")
        elif allow_extended_range and (decimal_value < -1000 or decimal_value > 10000):
            raise InvalidValueError("Percentage must be between -1000% and +10000%")
        object.__setattr__(self, 'value', decimal_value)

    @classmethod
    def from_decimal(cls, decimal: Union[float, Decimal]) -> 'Percentage':
        """Convert a fractional decimal to a Percentage.

        The input is expected in fractional form, e.g. 0.05 becomes 5%.
        """
        return cls(Decimal(str(decimal)) * 100)

    def to_decimal(self) -> Decimal:
        return self.value / 100

    def __str__(self) -> str:
        return f"{self.value}%"

    def __repr__(self) -> str:
        return f"Percentage({self.value})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Percentage):
            return NotImplemented
        return self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)


@dataclass(frozen=True)
class TradeId:
    """Represents a unique trade identifier."""

    value: str

    def __init__(self, value: str) -> None:
        if not value or not isinstance(value, str) or len(value.strip()) == 0:
            raise InvalidValueError("Invalid trade ID: value cannot be empty")
        cleaned_value = value.strip()
        if len(cleaned_value) < 3 or len(cleaned_value) > 100:
            raise InvalidValueError(f"Invalid trade ID format: {value}")
        object.__setattr__(self, 'value', cleaned_value)

    @classmethod
    def generate(cls) -> 'TradeId':
        return cls(str(uuid.uuid4()))

    def __str__(self) -> str:
        return self.value

    def __repr__(self) -> str:
        return f"TradeId('{self.value}')"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, TradeId):
            return NotImplemented
        return self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)


@dataclass(frozen=True)
class ConfidenceScore:
    """Represents an AI confidence score (0.0 to 1.0)."""

    value: Decimal

    def __init__(self, value: Union[str, int, float, Decimal]) -> None:
        decimal_value = Decimal(str(value))
        if not (Decimal('0') <= decimal_value <= Decimal('1')):
            raise InvalidValueError("Confidence score must be between 0.0 and 1.0")
        object.__setattr__(self, 'value', decimal_value)

    @classmethod
    def from_percentage(cls, percentage: Union[float, int, Decimal]) -> 'ConfidenceScore':
        return cls(Decimal(str(percentage)) / 100)

    def to_percentage(self) -> Decimal:
        return self.value * 100

    def __str__(self) -> str:
        return f"{str(self.to_percentage().quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))}%"

    def __repr__(self) -> str:
        return f"ConfidenceScore({self.value})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ConfidenceScore):
            return NotImplemented
        return self.value == other.value

    def __hash__(self) -> int:
        return hash(self.value)

    def __lt__(self, other: 'ConfidenceScore') -> bool:
        return self.value < other.value

    def __le__(self, other: 'ConfidenceScore') -> bool:
        return self.value <= other.value

    def __gt__(self, other: 'ConfidenceScore') -> bool:
        return self.value > other.value

    def __ge__(self, other: 'ConfidenceScore') -> bool:
        return self.value >= other.value
