"""Balance synchronization service for preventing drift between domain and exchange."""

import asyncio
from typing import Dict, Any, Optional, Callable, Awaitable, List
from datetime import datetime, timedelta
from decimal import Decimal
import time

from godzillabot.core.balance import TradingLedger, Transaction, TransactionType
from godzillabot.core.enums import TradingMode
from godzillabot.infrastructure.logging import StructuredLogger, DualLoggingAdapter
from godzillabot.shared.constants import Colors
from godzillabot.shared.trading_constants import TradingConstants


class BalanceSynchronizationService:
    """Service for synchronizing domain balances with exchange balances."""
    
    def __init__(
        self,
        trading_ledger: TradingLedger,
        get_exchange_balances_fn: Callable[[], Awaitable[Dict[str, float]]],
        trading_constants: TradingConstants,
        dual_logger: Optional[DualLoggingAdapter] = None,
        sync_interval_minutes: int = 15,
        drift_threshold_pct: float = 1.0,  # 1% drift threshold
        max_retries: int = 3,
        logger: Optional[StructuredLogger] = None
    ):
        """Initialize balance synchronization service.
        
        Args:
            trading_ledger: Domain trading ledger
            get_exchange_balances_fn: Function to fetch exchange balances
            trading_constants: Trading constants for configuration
            dual_logger: Optional dual logging adapter
            sync_interval_minutes: Synchronization interval in minutes
            drift_threshold_pct: Drift threshold percentage for corrections
            max_retries: Maximum retry attempts for sync operations
            logger: Optional logger
        """
        self._ledger = trading_ledger
        self._get_exchange_balances = get_exchange_balances_fn
        self._constants = trading_constants
        self._dual_logger = dual_logger
        self._sync_interval = timedelta(minutes=sync_interval_minutes)
        self._drift_threshold = Decimal(str(drift_threshold_pct))
        self._max_retries = max_retries
        self._logger = logger or StructuredLogger(__name__)
        
        # Service state
        self._running = False
        self._sync_task: Optional[asyncio.Task] = None
        self._last_sync: Optional[datetime] = None
        self._sync_stats = {
            'total_syncs': 0,
            'corrections_applied': 0,
            'last_sync_duration_ms': 0.0,
            'consecutive_errors': 0,
            'total_drift_corrected_usd': 0.0
        }
        
        self._logger.info(
            f"Balance synchronization service initialized: "
            f"Interval {sync_interval_minutes}min, Threshold {drift_threshold_pct}%, "
            f"Mode: {self._constants.get_trading_mode()}"
        )
    
    async def start(self) -> None:
        """Start the balance synchronization service."""
        if self._running:
            return
        
        # Only start sync for live trading mode
        if not self._constants.is_live_trading():
            self._logger.info(
                f"Balance sync disabled for {self._constants.get_trading_mode()} mode"
            )
            return
        
        self._running = True
        
        # Log startup
        if self._dual_logger:
            self._dual_logger.log_system_event(
                "balance_sync_startup",
                f"Balance synchronization started (interval: {self._sync_interval.total_seconds():.0f}s)"
            )
        
        # Start sync task
        self._sync_task = asyncio.create_task(self._sync_loop())
        
        try:
            await self._sync_task
        except asyncio.CancelledError:
            self._logger.info("Balance synchronization service stopped")
        except Exception as e:
            self._logger.error(f"Balance synchronization service failed: {e}")
    
    async def stop(self) -> None:
        """Stop the balance synchronization service."""
        if not self._running:
            return
        
        self._running = False
        
        if self._sync_task and not self._sync_task.done():
            self._sync_task.cancel()
            try:
                await asyncio.wait_for(self._sync_task, timeout=5.0)
            except asyncio.TimeoutError:
                self._logger.warning("Balance sync service did not stop gracefully")
            except asyncio.CancelledError:
                pass
        
        # Log shutdown
        if self._dual_logger:
            self._dual_logger.log_system_event(
                "balance_sync_shutdown",
                f"Balance synchronization stopped after {self._sync_stats['total_syncs']} syncs"
            )
    
    async def sync_now(self, force: bool = False) -> Dict[str, Any]:
        """Perform immediate balance synchronization.
        
        Args:
            force: Force sync even if not in live mode
            
        Returns:
            Synchronization result
        """
        if not force and not self._constants.is_live_trading():
            return {
                'skipped': True,
                'reason': f'Sync disabled for {self._constants.get_trading_mode()} mode'
            }
        
        start_time = time.time()
        
        try:
            # Fetch exchange balances
            exchange_balances = await self._get_exchange_balances()
            
            # Detect drift
            drift_analysis = self._ledger.detect_balance_drift(
                exchange_balances, self._drift_threshold
            )
            
            # Apply corrections if needed
            corrections_applied = 0
            total_drift_corrected = Decimal('0')
            
            currencies_with_drift = [
                currency for currency, info in drift_analysis.items()
                if info['requires_correction']
            ]
            
            if currencies_with_drift:
                corrections = self._ledger.create_drift_corrections(drift_analysis)
                
                for correction in corrections:
                    try:
                        # Apply correction to ledger
                        events = self._ledger.apply_transaction(correction)
                        corrections_applied += 1
                        
                        # Track total drift corrected (in USD terms)
                        if correction.currency == 'USD':
                            total_drift_corrected += abs(correction.amount.amount)
                        
                        # Log correction
                        self._log_drift_correction(correction, drift_analysis[correction.currency])
                        
                    except Exception as e:
                        self._logger.error(f"Failed to apply drift correction for {correction.currency}: {e}")
            
            # Update sync stats
            sync_duration = (time.time() - start_time) * 1000
            self._sync_stats['total_syncs'] += 1
            self._sync_stats['corrections_applied'] += corrections_applied
            self._sync_stats['last_sync_duration_ms'] = sync_duration
            self._sync_stats['total_drift_corrected_usd'] += float(total_drift_corrected)
            self._sync_stats['consecutive_errors'] = 0  # Reset error count on success
            
            self._last_sync = datetime.now()
            self._ledger.last_sync = self._last_sync
            
            # Log sync completion
            if self._dual_logger:
                self._dual_logger.log_system_event(
                    "balance_sync_completed",
                    f"Balance sync completed: {corrections_applied} corrections applied",
                    {
                        'currencies_synced': list(exchange_balances.keys()),
                        'corrections_applied': corrections_applied,
                        'sync_duration_ms': sync_duration
                    }
                )
            
            return {
                'success': True,
                'currencies_checked': len(exchange_balances),
                'drift_detected': currencies_with_drift,
                'corrections_applied': corrections_applied,
                'total_drift_corrected_usd': float(total_drift_corrected),
                'sync_duration_ms': sync_duration,
                'drift_analysis': drift_analysis
            }
            
        except Exception as e:
            # Update error stats
            self._sync_stats['consecutive_errors'] += 1
            
            self._logger.error(f"Balance synchronization failed: {e}")
            
            if self._dual_logger:
                self._dual_logger.log_error("balance_sync", str(e), "balance_service")
            
            return {
                'success': False,
                'error': str(e),
                'consecutive_errors': self._sync_stats['consecutive_errors']
            }
    
    async def _sync_loop(self) -> None:
        """Main synchronization loop."""
        while self._running:
            try:
                # Perform sync
                await self.sync_now()
                
                # Wait for next sync interval
                await asyncio.sleep(self._sync_interval.total_seconds())
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._logger.error(f"Error in balance sync loop: {e}")
                
                # Exponential backoff on errors
                error_delay = min(300, 30 * (2 ** self._sync_stats['consecutive_errors']))
                await asyncio.sleep(error_delay)
    
    def _log_drift_correction(
        self,
        correction: Transaction,
        drift_info: Dict[str, Any]
    ) -> None:
        """Log drift correction with visual formatting."""
        drift_pct = drift_info['drift_percentage']
        
        # Determine severity color
        if abs(drift_pct) > 5:
            color = Colors.ERROR
            severity = "CRITICAL"
        elif abs(drift_pct) > 2:
            color = Colors.WARNING
            severity = "HIGH"
        else:
            color = Colors.INFO
            severity = "MEDIUM"
        
        correction_msg = (
            f"{color}[BALANCE CORRECTION | {severity}]{Colors.RESET} "
            f"{correction.currency}: {drift_info['drift_amount']:+.8f} "
            f"({drift_pct:+.2f}% drift)"
        )
        
        if self._dual_logger:
            self._dual_logger.console.warning(correction_msg)
        else:
            self._logger.warning(correction_msg)
        
        # Log details
        detail_msg = (
            f"  • Domain: {drift_info['domain_balance']:.8f} → "
            f"Exchange: {drift_info['exchange_balance']:.8f}"
        )
        
        if self._dual_logger:
            self._dual_logger.console.info(detail_msg)
        else:
            self._logger.info(detail_msg)
    
    def get_sync_statistics(self) -> Dict[str, Any]:
        """Get comprehensive synchronization statistics."""
        stats = self._sync_stats.copy()
        stats.update({
            'service_running': self._running,
            'sync_interval_minutes': self._sync_interval.total_seconds() / 60,
            'drift_threshold_percent': float(self._drift_threshold),
            'last_sync': self._last_sync.isoformat() if self._last_sync else None,
            'next_sync_eta': (
                (self._last_sync + self._sync_interval).isoformat() 
                if self._last_sync else "immediate"
            ),
            'trading_mode': self._constants.get_trading_mode(),
            'sync_enabled': self._constants.is_live_trading()
        })
        
        # Calculate success rate
        if stats['total_syncs'] > 0:
            error_rate = stats['consecutive_errors'] / stats['total_syncs']
            stats['sync_success_rate'] = (1.0 - error_rate) * 100
        else:
            stats['sync_success_rate'] = 100.0
        
        return stats
    
    def get_balance_health_report(self) -> Dict[str, Any]:
        """Generate balance health report."""
        health_report = {
            'timestamp': datetime.now().isoformat(),
            'overall_health': 'healthy',
            'currencies': {},
            'recommendations': []
        }
        
        # Analyze each currency balance
        total_drift_score = 0.0
        currency_count = 0
        
        for currency, balance in self._ledger.balances.items():
            currency_health = {
                'available': float(balance.available.amount),
                'reserved': float(balance.reserved.amount),
                'total': float(balance.total.amount),
                'last_updated': balance.last_updated.isoformat(),
                'last_sync': balance.last_sync.isoformat() if balance.last_sync else None,
                'health_score': 100.0
            }
            
            # Check for stale data
            if balance.last_updated < datetime.now() - timedelta(hours=1):
                currency_health['health_score'] -= 20.0
                health_report['recommendations'].append(
                    f"{currency} balance not updated in over 1 hour"
                )
            
            # Check for missing sync
            if not balance.last_sync or balance.last_sync < datetime.now() - timedelta(hours=2):
                currency_health['health_score'] -= 15.0
                health_report['recommendations'].append(
                    f"{currency} needs balance synchronization"
                )
            
            # Check for excessive reserves
            if balance.total.amount > 0:
                reserve_pct = balance.reserved.amount / balance.total.amount * 100
                if reserve_pct > 50:
                    currency_health['health_score'] -= 10.0
                    health_report['recommendations'].append(
                        f"{currency} has high reserved percentage ({reserve_pct:.1f}%)"
                    )
            
            health_report['currencies'][currency] = currency_health
            total_drift_score += currency_health['health_score']
            currency_count += 1
        
        # Calculate overall health
        if currency_count > 0:
            avg_health_score = total_drift_score / currency_count
            
            if avg_health_score >= 90:
                health_report['overall_health'] = 'excellent'
            elif avg_health_score >= 80:
                health_report['overall_health'] = 'good'
            elif avg_health_score >= 70:
                health_report['overall_health'] = 'fair'
            else:
                health_report['overall_health'] = 'poor'
            
            health_report['average_health_score'] = avg_health_score
        
        # Add service statistics
        health_report['sync_service'] = self.get_sync_statistics()
        
        return health_report
