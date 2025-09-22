"""Balance domain entities for unified balance management."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Dict, List, Optional, Any
from uuid import uuid4

from godzillabot.core.value_objects import Money
from godzillabot.core.events import DomainEvent


class TransactionType(Enum):
    """Transaction type enumeration."""
    TRADE_BUY = "trade_buy"
    TRADE_SELL = "trade_sell"
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    FEE = "fee"
    SYNC_CORRECTION = "sync_correction"
    INITIAL_BALANCE = "initial_balance"


@dataclass
class TransactionId:
    """Transaction identifier value object."""
    value: str
    
    @classmethod
    def generate(cls) -> 'TransactionId':
        """Generate a new transaction ID."""
        return cls(str(uuid4()))
    
    def __str__(self) -> str:
        return self.value


@dataclass
class Transaction:
    """Represents a balance transaction."""
    id: TransactionId
    currency: str
    amount: Money  # Positive for credits, negative for debits
    transaction_type: TransactionType
    timestamp: datetime
    reference_id: Optional[str] = None  # Reference to trade, order, etc.
    description: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    @classmethod
    def create_trade_transaction(
        cls,
        currency: str,
        amount: Decimal,
        is_buy: bool,
        trade_id: str,
        fees: Optional[Decimal] = None,
        description: Optional[str] = None
    ) -> List['Transaction']:
        """Create transaction(s) for a trade.
        
        Args:
            currency: Currency code
            amount: Transaction amount
            is_buy: Whether this is a buy transaction
            trade_id: Reference trade ID
            fees: Optional fee amount
            description: Optional description
            
        Returns:
            List of transactions (main transaction + fee if applicable)
        """
        transactions = []
        
        # Main transaction
        # Positive for credits (buying asset), negative for debits (selling asset)
        main_transaction = cls(
            id=TransactionId.generate(),
            currency=currency,
            amount=Money(amount if is_buy else -amount, currency),
            transaction_type=TransactionType.TRADE_BUY if is_buy else TransactionType.TRADE_SELL,
            timestamp=datetime.now(),
            reference_id=trade_id,
            description=description or f"{'Buy' if is_buy else 'Sell'} trade execution",
            metadata={'trade_id': trade_id, 'is_buy': is_buy}
        )
        transactions.append(main_transaction)
        
        # Fee transaction if applicable
        if fees and fees > 0:
            fee_transaction = cls(
                id=TransactionId.generate(),
                currency=currency,
                amount=Money(-fees, currency),  # Fees are always debits
                transaction_type=TransactionType.FEE,
                timestamp=datetime.now(),
                reference_id=trade_id,
                description=f"Trading fee for {trade_id}",
                metadata={'trade_id': trade_id, 'fee_type': 'trading'}
            )
            transactions.append(fee_transaction)
        
        return transactions
    
    @classmethod
    def create_sync_correction(
        cls,
        currency: str,
        amount: Decimal,
        description: str,
        reference_data: Optional[Dict[str, Any]] = None
    ) -> 'Transaction':
        """Create a balance synchronization correction transaction.
        
        Args:
            currency: Currency code
            amount: Correction amount (can be positive or negative)
            description: Description of the correction
            reference_data: Optional reference data
            
        Returns:
            Sync correction transaction
        """
        return cls(
            id=TransactionId.generate(),
            currency=currency,
            amount=Money(amount, currency),
            transaction_type=TransactionType.SYNC_CORRECTION,
            timestamp=datetime.now(),
            description=description,
            metadata=reference_data or {}
        )


@dataclass
class Balance:
    """Represents a currency balance with transaction history."""
    currency: str
    available: Money
    reserved: Money  # Amount reserved in open orders
    total: Money
    last_updated: datetime
    last_sync: Optional[datetime] = None
    
    def __post_init__(self):
        """Validate balance consistency."""
        if self.total.amount != self.available.amount + self.reserved.amount:
            raise ValueError(
                f"Balance inconsistency: total ({self.total.amount}) != "
                f"available ({self.available.amount}) + reserved ({self.reserved.amount})"
            )
    
    @classmethod
    def create_initial(cls, currency: str, amount: Decimal) -> 'Balance':
        """Create initial balance.
        
        Args:
            currency: Currency code
            amount: Initial amount
            
        Returns:
            Initial balance with zero reserves
        """
        money_amount = Money(amount, currency)
        return cls(
            currency=currency,
            available=money_amount,
            reserved=Money(Decimal('0'), currency),
            total=money_amount,
            last_updated=datetime.now()
        )
    
    def apply_transaction(self, transaction: Transaction) -> List[DomainEvent]:
        """Apply a transaction to this balance.
        
        Args:
            transaction: Transaction to apply
            
        Returns:
            List of domain events generated
        """
        if transaction.currency != self.currency:
            raise ValueError(f"Currency mismatch: {transaction.currency} != {self.currency}")
        
        # Update available balance
        old_available = self.available.amount
        new_available = self.available.amount + transaction.amount.amount
        
        if new_available < 0:
            raise ValueError(
                f"Transaction would result in negative balance: "
                f"{old_available} + {transaction.amount.amount} = {new_available}"
            )
        
        self.available = Money(new_available, self.currency)
        self.total = Money(self.available.amount + self.reserved.amount, self.currency)
        self.last_updated = datetime.now()
        
        # Generate balance updated event
        from godzillabot.core.events import BalanceUpdatedEvent
        
        return [BalanceUpdatedEvent(
            currency=self.currency,
            old_balance=Money(old_available, self.currency),
            new_balance=self.available,
            transaction_id=str(transaction.id),
            transaction_type=transaction.transaction_type.value
        )]
    
    def reserve_amount(self, amount: Decimal, reason: str = "") -> bool:
        """Reserve amount for pending orders.
        
        Args:
            amount: Amount to reserve
            reason: Reason for reservation
            
        Returns:
            True if reservation successful
        """
        if amount <= 0:
            return False
        
        if self.available.amount < amount:
            return False
        
        # Move from available to reserved
        self.available = Money(self.available.amount - amount, self.currency)
        self.reserved = Money(self.reserved.amount + amount, self.currency)
        self.last_updated = datetime.now()
        
        return True
    
    def release_reservation(self, amount: Decimal) -> bool:
        """Release reserved amount back to available.
        
        Args:
            amount: Amount to release
            
        Returns:
            True if release successful
        """
        if amount <= 0:
            return False
        
        if self.reserved.amount < amount:
            return False
        
        # Move from reserved to available
        self.reserved = Money(self.reserved.amount - amount, self.currency)
        self.available = Money(self.available.amount + amount, self.currency)
        self.last_updated = datetime.now()
        
        return True
    
    def calculate_drift_percentage(self, exchange_balance: Decimal) -> Decimal:
        """Calculate drift percentage from exchange balance.
        
        Args:
            exchange_balance: Balance reported by exchange
            
        Returns:
            Drift percentage (positive = domain > exchange, negative = domain < exchange)
        """
        if exchange_balance == 0:
            return Decimal('0')
        
        drift = (self.total.amount - exchange_balance) / exchange_balance * 100
        return drift


@dataclass
class TradingLedger:
    """Unified trading ledger for balance and transaction management."""
    balances: Dict[str, Balance] = field(default_factory=dict)
    transactions: List[Transaction] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    last_sync: Optional[datetime] = None
    
    def get_balance(self, currency: str) -> Balance:
        """Get balance for a currency.
        
        Args:
            currency: Currency code
            
        Returns:
            Balance object (creates if doesn't exist)
        """
        if currency not in self.balances:
            self.balances[currency] = Balance.create_initial(currency, Decimal('0'))
        
        return self.balances[currency]
    
    def apply_transaction(self, transaction: Transaction) -> List[DomainEvent]:
        """Apply transaction to ledger.
        
        Args:
            transaction: Transaction to apply
            
        Returns:
            List of domain events
        """
        # Get or create balance
        balance = self.get_balance(transaction.currency)
        
        # Apply transaction
        events = balance.apply_transaction(transaction)
        
        # Store transaction
        self.transactions.append(transaction)
        
        # Generate transaction created event
        from godzillabot.core.events import TransactionCreatedEvent
        
        events.append(TransactionCreatedEvent(
            transaction_id=str(transaction.id),
            currency=transaction.currency,
            amount=transaction.amount,
            transaction_type=transaction.transaction_type.value,
            timestamp=transaction.timestamp
        ))
        
        return events
    
    def initialize_from_exchange(self, exchange_balances: Dict[str, float]) -> List[DomainEvent]:
        """Initialize ledger from exchange balances.
        
        Args:
            exchange_balances: Current exchange balances
            
        Returns:
            List of domain events from initialization
        """
        events = []
        
        for currency, amount in exchange_balances.items():
            if amount > 0:
                # Create initial balance transaction
                initial_transaction = Transaction(
                    id=TransactionId.generate(),
                    currency=currency,
                    amount=Money(Decimal(str(amount)), currency),
                    transaction_type=TransactionType.INITIAL_BALANCE,
                    timestamp=datetime.now(),
                    description=f"Initial {currency} balance from exchange",
                    metadata={'source': 'exchange_sync', 'initial_amount': amount}
                )
                
                # Apply to ledger
                transaction_events = self.apply_transaction(initial_transaction)
                events.extend(transaction_events)
        
        self.last_sync = datetime.now()
        return events
    
    def detect_balance_drift(
        self,
        exchange_balances: Dict[str, float],
        drift_threshold: Decimal = Decimal('0.01')  # 1% threshold
    ) -> Dict[str, Dict[str, Any]]:
        """Detect drift between domain and exchange balances.
        
        Args:
            exchange_balances: Current exchange balances
            drift_threshold: Drift threshold percentage
            
        Returns:
            Dictionary of currency -> drift information
        """
        drift_analysis = {}
        
        # Check all currencies in domain ledger
        for currency, balance in self.balances.items():
            exchange_amount = Decimal(str(exchange_balances.get(currency, 0.0)))
            domain_amount = balance.total.amount
            
            if exchange_amount > 0 or domain_amount > 0:
                drift_pct = balance.calculate_drift_percentage(exchange_amount)
                
                drift_analysis[currency] = {
                    'domain_balance': float(domain_amount),
                    'exchange_balance': float(exchange_amount),
                    'drift_amount': float(domain_amount - exchange_amount),
                    'drift_percentage': float(drift_pct),
                    'requires_correction': abs(drift_pct) > drift_threshold,
                    'last_sync': balance.last_sync.isoformat() if balance.last_sync else None
                }
        
        # Check for currencies only in exchange
        for currency, amount in exchange_balances.items():
            if currency not in self.balances and amount > 0:
                drift_analysis[currency] = {
                    'domain_balance': 0.0,
                    'exchange_balance': amount,
                    'drift_amount': -amount,
                    'drift_percentage': -100.0,
                    'requires_correction': True,
                    'last_sync': None
                }
        
        return drift_analysis
    
    def create_drift_corrections(
        self,
        drift_analysis: Dict[str, Dict[str, Any]]
    ) -> List[Transaction]:
        """Create correction transactions for detected drift.
        
        Args:
            drift_analysis: Output from detect_balance_drift
            
        Returns:
            List of correction transactions
        """
        corrections = []
        
        for currency, drift_info in drift_analysis.items():
            if drift_info['requires_correction']:
                correction_amount = Decimal(str(drift_info['drift_amount'])) * -1  # Reverse the drift
                
                description = (
                    f"Balance sync correction for {currency}: "
                    f"Domain {drift_info['domain_balance']} → Exchange {drift_info['exchange_balance']} "
                    f"(Drift: {drift_info['drift_percentage']:.2f}%)"
                )
                
                correction = Transaction.create_sync_correction(
                    currency=currency,
                    amount=correction_amount,
                    description=description,
                    reference_data={
                        'drift_percentage': drift_info['drift_percentage'],
                        'exchange_balance': drift_info['exchange_balance'],
                        'domain_balance': drift_info['domain_balance']
                    }
                )
                
                corrections.append(correction)
        
        return corrections
    
    def get_transaction_history(
        self,
        currency: Optional[str] = None,
        transaction_type: Optional[TransactionType] = None,
        limit: Optional[int] = None
    ) -> List[Transaction]:
        """Get transaction history with optional filters.
        
        Args:
            currency: Optional currency filter
            transaction_type: Optional transaction type filter
            limit: Optional limit on number of transactions
            
        Returns:
            Filtered transaction history
        """
        filtered_transactions = self.transactions
        
        # Apply filters
        if currency:
            filtered_transactions = [t for t in filtered_transactions if t.currency == currency]
        
        if transaction_type:
            filtered_transactions = [t for t in filtered_transactions if t.transaction_type == transaction_type]
        
        # Sort by timestamp (most recent first)
        filtered_transactions.sort(key=lambda t: t.timestamp, reverse=True)
        
        # Apply limit
        if limit:
            filtered_transactions = filtered_transactions[:limit]
        
        return filtered_transactions
    
    def calculate_balance_summary(self) -> Dict[str, Any]:
        """Calculate comprehensive balance summary."""
        total_value_usd = Decimal('0')
        balance_breakdown = {}
        
        for currency, balance in self.balances.items():
            balance_breakdown[currency] = {
                'available': float(balance.available.amount),
                'reserved': float(balance.reserved.amount),
                'total': float(balance.total.amount),
                'last_updated': balance.last_updated.isoformat()
            }
            
            # Add to total value (would need price conversion for non-USD)
            if currency == 'USD':
                total_value_usd += balance.total.amount
        
        return {
            'total_currencies': len(self.balances),
            'total_value_usd': float(total_value_usd),
            'balance_breakdown': balance_breakdown,
            'last_sync': self.last_sync.isoformat() if self.last_sync else None,
            'transaction_count': len(self.transactions)
        }
