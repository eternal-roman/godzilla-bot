"""Import repo-root vendored ledger package (ledger/)."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if (_ROOT / "ledger").is_dir() and str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from ledger.money import Money, register_scale_resolver  # noqa: E402
from ledger.account import Account, AccountType  # noqa: E402
from ledger.journal import (  # noqa: E402
    make_line,
    create_entry,
    validate_entry,
)
from ledger.ledger import empty_ledger, Ledger  # noqa: E402
from ledger.lots import relief_for, realized_pnl  # noqa: E402
from ledger.trading import LOT_TAGS  # noqa: E402
from ledger.verify import run_trace  # noqa: E402


def _default_crypto_scale(currency: str):
    c = currency.upper()
    if c in ("USD", "EUR", "GBP", "USDC", "USDT", "DAI"):
        return 2
    # Most crypto base assets: 8 decimal places (Kraken-style)
    return 8


register_scale_resolver(_default_crypto_scale)

__all__ = [
    "Money",
    "Account",
    "AccountType",
    "make_line",
    "create_entry",
    "validate_entry",
    "empty_ledger",
    "Ledger",
    "relief_for",
    "realized_pnl",
    "LOT_TAGS",
    "run_trace",
    "register_scale_resolver",
]
