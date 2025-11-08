"""Transaction synchronization service for ensuring database consistency."""

from typing import List, Dict, Any, Optional
from datetime import datetime
from decimal import Decimal

from godzillabot.core.repositories import TradeRepository, TransactionRepository
from godzillabot.core.balance import Transaction
from godzillabot.core.value_objects import TradeId
from godzillabot.infrastructure.logging import StructuredLogger


class TransactionSyncService:
    """Service to ensure transaction history is complete and accurate."""
    
    def __init__(
        self,
        trade_repo: TradeRepository,
        transaction_repo: TransactionRepository,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize the sync service.
        
        Args:
            trade_repo: Trade repository for reading trade history
            transaction_repo: Transaction repository for managing transactions
            logger: Optional logger instance
        """
        self._trade_repo = trade_repo
        self._transaction_repo = transaction_repo
        self._logger = logger or StructuredLogger(__name__)
    
    async def validate_and_sync_transactions(self) -> Dict[str, Any]:
        """Validate transaction completeness and sync missing transactions.
        
        Returns:
            Dict with sync results and statistics
        """
        self._logger.info("Starting transaction history validation and sync...")
        
        try:
            # Get all trades from the database
            all_trades = await self._trade_repo.get_all()
            self._logger.info(f"Found {len(all_trades)} trades in database")
            
            # Get all existing transactions
            existing_transactions = await self._get_all_trade_transactions()
            existing_trade_ids = {tx.metadata.get('trade_id') for tx in existing_transactions if tx.metadata.get('trade_id')}
            self._logger.info(f"Found {len(existing_transactions)} existing trade transactions")
            
            # Find trades missing transactions
            missing_trade_ids = []
            sync_stats = {
                'total_trades': len(all_trades),
                'existing_transactions': len(existing_transactions),
                'missing_trades': 0,
                'synced_transactions': 0,
                'errors': 0,
                'skipped_trades': 0
            }
            
            for trade in all_trades:
                trade_id_str = str(trade.id.value)
                
                if trade_id_str not in existing_trade_ids:
                    # Check if trade has required data for transaction creation
                    if self._is_trade_valid_for_sync(trade):
                        missing_trade_ids.append(trade_id_str)
                        sync_stats['missing_trades'] += 1
                    else:
                        sync_stats['skipped_trades'] += 1
                        self._logger.debug(f"Skipping incomplete trade {trade_id_str}")
            
            self._logger.info(f"Found {len(missing_trade_ids)} trades missing transactions")
            
            # Sync missing transactions
            if missing_trade_ids:
                synced_count = await self._sync_missing_transactions(missing_trade_ids)
                sync_stats['synced_transactions'] = synced_count
            
            self._logger.info("Transaction sync completed", extra={
                'sync_stats': sync_stats
            })
            
            return sync_stats
            
        except Exception as e:
            self._logger.error(f"Transaction sync failed: {e}")
            raise
    
    async def _get_all_trade_transactions(self) -> List[Transaction]:
        """Get all transactions that originated from trades."""
        try:
            # Get recent transactions and filter for trade-related ones
            # We'll need to implement pagination if this becomes too large
            all_transactions = await self._transaction_repo.get_recent(limit=10000)
            
            trade_transactions = [
                tx for tx in all_transactions
                if tx.transaction_type.value in ['trade_buy', 'trade_sell'] and
                tx.metadata and tx.metadata.get('trade_id')
            ]
            
            return trade_transactions
            
        except Exception as e:
            self._logger.error(f"Failed to get trade transactions: {e}")
            return []
    
    def _is_trade_valid_for_sync(self, trade) -> bool:
        """Check if a trade has sufficient data for transaction creation.
        
        Args:
            trade: Trade entity to validate
            
        Returns:
            True if trade can be used to create transactions
        """
        return (
            trade.status.value == 'EXECUTED' and
            trade.quantity and
            trade.price and
            trade.pair and
            trade.side
        )
    
    async def _sync_missing_transactions(self, missing_trade_ids: List[str]) -> int:
        """Sync transactions for missing trade IDs.
        
        Args:
            missing_trade_ids: List of trade IDs that need transaction sync
            
        Returns:
            Number of successfully synced transactions
        """
        synced_count = 0
        
        for trade_id_str in missing_trade_ids:
            try:
                # Get the trade details
                trade = await self._trade_repo.get(TradeId(trade_id_str))
                
                if not trade:
                    self._logger.warning(f"Trade {trade_id_str} not found during sync")
                    continue
                
                # Create transactions for this trade
                transactions = await self._create_transactions_for_trade(trade)
                
                # Save all transactions
                for tx in transactions:
                    await self._transaction_repo.save(tx)
                    synced_count += 1
                
                self._logger.debug(f"Synced {len(transactions)} transactions for trade {trade_id_str}")
                
            except Exception as e:
                self._logger.error(f"Failed to sync transactions for trade {trade_id_str}: {e}")
                continue
        
        return synced_count
    
    async def _create_transactions_for_trade(self, trade) -> List[Transaction]:
        """Create transactions for a given trade using the unified method.
        
        Args:
            trade: Trade entity to create transactions for
            
        Returns:
            List of created transactions
        """
        try:
            # Extract trade details
            base_asset = trade.pair.base
            quote_asset = trade.pair.quote
            quantity = trade.quantity.value
            price = trade.executed_price.value if trade.executed_price else trade.price.value
            is_buy = trade.side.value == 'BUY'
            trade_id = str(trade.id.value)
            
            # Create base asset transactions (ADA, BTC, etc.)
            base_transactions = Transaction.create_trade_transaction(
                currency=base_asset,
                amount=quantity,
                is_buy=is_buy,
                trade_id=trade_id,
                description=f"{'Buy' if is_buy else 'Sell'} {quantity} {base_asset}"
            )
            
            # Create quote asset transactions (USD cost)
            total_cost = quantity * price
            quote_transactions = Transaction.create_trade_transaction(
                currency=quote_asset,
                amount=total_cost,
                is_buy=not is_buy,  # Opposite of base asset
                trade_id=trade_id,
                description=f"{'Payment for' if is_buy else 'Proceeds from'} {quantity} {base_asset}"
            )
            
            # Combine and add metadata
            all_transactions = base_transactions + quote_transactions
            for tx in all_transactions:
                tx.metadata = {
                    'trade_id': trade_id,
                    'pair': f"{base_asset}/{quote_asset}",
                    'executed_price': str(price),
                    'sync_source': 'startup_validation',
                    'trade_timestamp': trade.executed_at.isoformat() if trade.executed_at else trade.created_at.isoformat()
                }
            
            return all_transactions
            
        except Exception as e:
            self._logger.error(f"Failed to create transactions for trade {trade.id}: {e}")
            return []
    
    async def get_transaction_summary(self) -> Dict[str, Any]:
        """Get summary of current transaction state.
        
        Returns:
            Dict with transaction summary statistics
        """
        try:
            # Get transaction counts by currency
            from godzillabot.core.balance import TransactionType
            
            trade_buy_txs = await self._transaction_repo.find_by_type(TransactionType.TRADE_BUY)
            trade_sell_txs = await self._transaction_repo.find_by_type(TransactionType.TRADE_SELL)
            
            # Group by currency
            currency_stats = {}
            for tx in trade_buy_txs + trade_sell_txs:
                currency = tx.currency
                if currency not in currency_stats:
                    currency_stats[currency] = {'count': 0, 'net_amount': Decimal('0')}
                
                currency_stats[currency]['count'] += 1
                currency_stats[currency]['net_amount'] += tx.amount.amount
            
            return {
                'total_trade_transactions': len(trade_buy_txs) + len(trade_sell_txs),
                'trade_buy_count': len(trade_buy_txs),
                'trade_sell_count': len(trade_sell_txs),
                'currencies': currency_stats
            }
            
        except Exception as e:
            self._logger.error(f"Failed to get transaction summary: {e}")
            return {}
