# ledger (vendored Python kernel)

Double-entry money primitives used by GodzillaBot shadow accounting (`services/accounting` via `kernel_import`). Do not edit casually — re-copy from the upstream ledger package when updating.

## Usage in this repo

```python
from ledger.money import Money
from ledger.account import Account, AccountType
from ledger.journal import create_balanced_entry
from ledger.ledger import empty_ledger

cash = Account("1000", "Cash", AccountType.Asset)
equity = Account("3000", "Equity", AccountType.Equity)
entry = create_balanced_entry(
    "cap1", "2026-07-10", cash, equity,
    Money.from_("10000", "USD"), "Seed",
)
ledger, res = empty_ledger().apply(entry)
assert res.ok
assert ledger.verify_fundamental_equation()
```

Lots / trading helpers: `ledger.lots` (`relief_for`, `build_lots`, `realized_pnl`), `ledger.trading`.

## Invariants

- `Money.from_` rejects raw non-integer `float`
- Per-currency debits == credits; no mixed currencies in one entry
- Immutable `Ledger.apply` re-validates; deterministic `audit_hash`

## Tests

```bash
python -m pytest ledger/tests/ -q
```
