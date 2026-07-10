# Third-party vendored dependencies

## `ledger/`

Python reference kernel from:

`C:\Users\elamj\Dev\ledger\reference-implementations\python\ledger`

Version alignment: see `ledger/__init__.py` (`__version__`).

Used by `services/accounting/kernel_import.py` for shadow double-entry posting
(Phase 2 of accounting remediation). Re-copy after upstream ledger releases
when shadow hash compatibility is desired.
