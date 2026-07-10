# Vendored third-party code

## `ledger/`

Python ledger reference kernel (snapshot from upstream `ledger` package).

- **Used by:** `services/accounting/kernel_import.py` (shadow double-entry).
- **Also present:** repo-root `ledger/` (preferred import path) and `ledger_kernel/` (used by `services/financial_kernel.py` proofs). Prefer re-copy from upstream over hand-edits; keep versions aligned via each package’s `__version__` / README.
