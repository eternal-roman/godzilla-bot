"""Shadow double-entry ledger for GodzillaBot fills (Phase 2).

Posts every fill through the vendored ledger kernel. Multi-asset accounts
(CUST/CASH/CLR per venue+currency). Does not replace PortfolioTracker yet
(shadow mode) — callers compare drift and rely on audit_hash.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set

from services.accounting.events import FillEvent
from services.accounting.kernel_import import (
    Account,
    AccountType,
    LOT_TAGS,
    Ledger,
    Money,
    create_entry,
    empty_ledger,
    make_line,
    relief_for,
    validate_entry,
)

logger = logging.getLogger(__name__)


def _iso_date(ts: str) -> str:
    """Kernel expects YYYY-MM-DD effective dates."""
    if not ts:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        # handle Z
        cleaned = ts.replace("Z", "+00:00")
        return datetime.fromisoformat(cleaned).strftime("%Y-%m-%d")
    except Exception:
        return ts[:10] if len(ts) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _safe_id(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)[:80]


@dataclass
class ShadowPostResult:
    ok: bool
    entry_ids: List[str] = field(default_factory=list)
    audit_hash: Optional[str] = None
    error: Optional[str] = None
    skipped: bool = False


class ShadowLedger:
    """In-memory immutable ledger rebuilt by successive apply()."""

    def __init__(self, venue: str = "KRAKEN"):
        self.venue = venue.upper()
        self._ledger: Ledger = empty_ledger()
        self._posted_ids: Set[str] = set()
        self._accounts: Dict[str, Account] = {}

    @property
    def ledger(self) -> Ledger:
        return self._ledger

    def audit_hash(self) -> str:
        return self._ledger.audit_hash()

    def _acct(self, code: str, name: str, atype: AccountType) -> Account:
        if code not in self._accounts:
            self._accounts[code] = Account(code, name, atype)
        return self._accounts[code]

    def cust(self, asset: str) -> Account:
        a = asset.upper()
        return self._acct(f"CUST:{self.venue}:{a}", f"Custody{a}", AccountType.Asset)

    def cash(self, ccy: str) -> Account:
        c = ccy.upper()
        return self._acct(f"CASH:{self.venue}:{c}", f"Cash{c}", AccountType.Asset)

    def clr(self, ccy: str) -> Account:
        c = ccy.upper()
        return self._acct(f"CLR:{self.venue}:{c}", f"Clearing{c}", AccountType.Asset)

    def fee_exp(self) -> Account:
        return self._acct("FEE:TRADE", "TradingFees", AccountType.Expense)

    def fill_to_entries(self, event: FillEvent) -> List[Any]:
        """Build validated balanced entries for a fill (multi-asset)."""
        base = event.base.upper()
        quote = event.quote.upper()
        fill_id = _safe_id(event.venue_trade_id or event.local_trade_id or "fill")
        date = _iso_date(event.effective_at)
        side = event.side.lower()

        qty_m = Money.from_(event.quantity, base)
        price_m = Money.from_(event.price, quote)
        notional = price_m.mul(str(qty_m.to_decimal()))

        fee_ccy = (event.fee_currency or quote).upper()
        fee_raw = Decimal(str(event.fee or "0"))
        if fee_raw != 0:
            if fee_ccy != quote:
                # Convert base-denominated fee to quote via fill price
                if fee_ccy == base:
                    fee_m = Money.from_(str(fee_raw * Decimal(event.price)), quote)
                else:
                    # Unknown fee ccy — treat amount as quote (explicit assumption)
                    logger.warning(
                        "Shadow fee currency %s != quote %s; treating as quote",
                        fee_ccy, quote,
                    )
                    fee_m = Money.from_(str(fee_raw), quote)
            else:
                fee_m = Money.from_(str(fee_raw), quote)
        else:
            fee_m = Money.zero(quote)

        method = "FIFO"
        entries = []

        if side == "buy":
            # Lot cost = notional + entry fee (quote). Matches PortfolioTracker FIFO.
            acquire_cost = notional.add(fee_m) if not fee_m.is_zero() else notional
            base_leg = create_entry(
                f"{fill_id}-base",
                date,
                [
                    make_line(
                        self.cust(base),
                        qty_m,
                        "debit",
                        {
                            LOT_TAGS["tradeId"]: fill_id,
                            LOT_TAGS["role"]: "acquire",
                            LOT_TAGS["quote"]: quote,
                            LOT_TAGS["costBasis"]: str(acquire_cost.to_decimal()),
                            LOT_TAGS["method"]: method,
                        },
                    ),
                    make_line(self.clr(base), qty_m, "credit"),
                ],
                f"Buy {event.quantity} {base} @ {event.price} (base)",
            )
            cash_out = acquire_cost
            qlines = [make_line(self.clr(quote), notional, "debit")]
            if not fee_m.is_zero():
                qlines.append(make_line(self.fee_exp(), fee_m, "debit"))
            qlines.append(make_line(self.cash(quote), cash_out, "credit"))
            quote_leg = create_entry(
                f"{fill_id}-quote", date, qlines, f"Buy {base} settlement",
            )
            entries = [base_leg, quote_leg]
        elif side == "sell":
            # Net proceeds after exit fee — realized P&L via relief_for matches cash.
            net_proceeds = notional.sub(fee_m) if not fee_m.is_zero() else notional
            base_leg = create_entry(
                f"{fill_id}-base",
                date,
                [
                    make_line(self.clr(base), qty_m, "debit"),
                    make_line(
                        self.cust(base),
                        qty_m,
                        "credit",
                        {
                            LOT_TAGS["tradeId"]: fill_id,
                            LOT_TAGS["role"]: "dispose",
                            LOT_TAGS["quote"]: quote,
                            LOT_TAGS["proceeds"]: str(net_proceeds.to_decimal()),
                            LOT_TAGS["method"]: method,
                        },
                    ),
                ],
                f"Sell {event.quantity} {base} @ {event.price} (base)",
            )
            cash_in = net_proceeds
            qlines = [make_line(self.cash(quote), cash_in, "debit")]
            if not fee_m.is_zero():
                qlines.append(make_line(self.fee_exp(), fee_m, "debit"))
            qlines.append(make_line(self.clr(quote), notional, "credit"))
            quote_leg = create_entry(
                f"{fill_id}-quote", date, qlines, f"Sell {base} settlement",
            )
            entries = [base_leg, quote_leg]
        else:
            raise ValueError(f"Unknown side {side}")

        for e in entries:
            vr = validate_entry(e)
            if not vr.ok:
                raise ValueError(f"Invalid entry {e.id}: {vr.violations}")
        return entries

    def post_fill(self, event: FillEvent) -> ShadowPostResult:
        """Idempotent post by venue_trade_id."""
        key = event.venue_trade_id or event.local_trade_id or ""
        if not key:
            return ShadowPostResult(ok=False, error="missing venue_trade_id")
        if key in self._posted_ids:
            return ShadowPostResult(
                ok=True, skipped=True, audit_hash=self.audit_hash(),
            )
        try:
            entries = self.fill_to_entries(event)
            ids = []
            for e in entries:
                self._ledger, res = self._ledger.apply(e)
                if not res.ok:
                    return ShadowPostResult(
                        ok=False, error=f"apply failed: {res.violations}",
                    )
                ids.append(e.id)
            if not self._ledger.verify_fundamental_equation():
                return ShadowPostResult(ok=False, error="fundamental equation failed")
            self._posted_ids.add(key)
            return ShadowPostResult(
                ok=True, entry_ids=ids, audit_hash=self.audit_hash(),
            )
        except Exception as e:
            logger.exception("Shadow post failed for %s", key)
            return ShadowPostResult(ok=False, error=str(e))

    def open_qty(self, asset: str) -> Optional[Decimal]:
        """Sum open lot quantities for asset via relief_for."""
        try:
            r = relief_for(self._ledger, asset.upper(), "FIFO")
            total = Decimal("0")
            for lot in r.open_lots:
                total += lot.quantity.to_decimal()
            return total
        except Exception as e:
            logger.debug("open_qty failed for %s: %s", asset, e)
            return None

    def compare_open_qty(self, asset: str, books_qty: float, eps: float = 1e-8) -> Dict[str, Any]:
        shadow = self.open_qty(asset)
        if shadow is None:
            return {"asset": asset, "ok": True, "note": "no shadow lots"}
        drift = abs(float(shadow) - float(books_qty))
        return {
            "asset": asset,
            "shadow_qty": float(shadow),
            "books_qty": float(books_qty),
            "drift": drift,
            "ok": drift <= eps,
        }

    def open_basis(self, asset: str) -> Optional[Dict[str, float]]:
        """Open lot qty + total cost basis in quote (from lot tags). Phase 3 SoT."""
        try:
            r = relief_for(self._ledger, asset.upper(), "FIFO")
            if not r.open_lots:
                return None
            qty = Decimal("0")
            basis = Decimal("0")
            quote = r.quote or "USD"
            for lot in r.open_lots:
                qty += lot.quantity.to_decimal()
                basis += lot.cost_basis.to_decimal()
            if qty <= 0:
                return None
            return {
                "qty": float(qty),
                "total_cost": float(basis),
                "avg_price": float(basis / qty),
                "quote": quote,
            }
        except Exception as e:
            logger.debug("open_basis failed for %s: %s", asset, e)
            return None

    def post_funding(
        self,
        ref_id: str,
        date: str,
        amount: str,
        currency: str,
        kind: str = "deposit",
    ) -> ShadowPostResult:
        """Deposit/withdrawal: Dr/Cr CASH vs FUNDING equity (Phase 4)."""
        key = f"fund:{kind}:{ref_id}"
        if key in self._posted_ids:
            return ShadowPostResult(ok=True, skipped=True, audit_hash=self.audit_hash())
        try:
            ccy = currency.upper()
            amt = Money.from_(amount, ccy)
            fund = self._acct(f"FUNDING:{self.venue}", "OwnerFunding", AccountType.Equity)
            cash = self.cash(ccy)
            d = _iso_date(date)
            fid = _safe_id(key)
            if kind == "deposit":
                lines = [
                    make_line(cash, amt, "debit"),
                    make_line(fund, amt, "credit"),
                ]
            else:
                lines = [
                    make_line(fund, amt, "debit"),
                    make_line(cash, amt, "credit"),
                ]
            entry = create_entry(fid, d, lines, f"{kind} {amount} {ccy}")
            vr = validate_entry(entry)
            if not vr.ok:
                return ShadowPostResult(ok=False, error=str(vr.violations))
            self._ledger, res = self._ledger.apply(entry)
            if not res.ok:
                return ShadowPostResult(ok=False, error=str(res.violations))
            self._posted_ids.add(key)
            return ShadowPostResult(
                ok=True, entry_ids=[entry.id], audit_hash=self.audit_hash(),
            )
        except Exception as e:
            return ShadowPostResult(ok=False, error=str(e))

    def snapshot(self) -> Dict[str, Any]:
        """Phase 7 period snapshot for operators / API."""
        return {
            "audit_hash": self.audit_hash(),
            "posted_fills": len(self._posted_ids),
            "equation_ok": self._ledger.verify_fundamental_equation(),
        }
