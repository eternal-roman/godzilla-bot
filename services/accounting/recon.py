"""Structured exchange vs books reconciliation (A-04 foundation)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ReconFinding:
    asset: str
    books_qty: float
    exchange_qty: float
    severity: str  # 'OK' | 'WARN' | 'CRITICAL'
    message: str


@dataclass
class ReconReport:
    findings: List[ReconFinding] = field(default_factory=list)

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == 'CRITICAL')

    @property
    def ok(self) -> bool:
        return self.critical_count == 0


def compare_qty(
    asset: str,
    books_qty: float,
    exchange_qty: float,
    relative_tolerance: float = 0.05,
    abs_dust: float = 1e-8,
) -> ReconFinding:
    """Compare books open qty to exchange balance.

    CRITICAL when books > exchange * (1 - tolerance) materially
    (same policy as orchestrator 0.95 cover rule).
    """
    if books_qty <= abs_dust and exchange_qty <= abs_dust:
        return ReconFinding(asset, books_qty, exchange_qty, 'OK', 'both flat')

    if books_qty > abs_dust and exchange_qty < books_qty * (1.0 - relative_tolerance):
        return ReconFinding(
            asset,
            books_qty,
            exchange_qty,
            'CRITICAL',
            f'exchange {exchange_qty:.8f} below books open qty {books_qty:.8f}',
        )

    if exchange_qty > abs_dust and books_qty + abs_dust < exchange_qty * (1.0 - relative_tolerance):
        return ReconFinding(
            asset,
            books_qty,
            exchange_qty,
            'WARN',
            f'exchange holds more than books ({exchange_qty:.8f} vs {books_qty:.8f})',
        )

    return ReconFinding(asset, books_qty, exchange_qty, 'OK', 'within tolerance')


def build_report(
    books_by_asset: Dict[str, float],
    exchange_by_asset: Dict[str, float],
    relative_tolerance: float = 0.05,
) -> ReconReport:
    assets = set(books_by_asset) | {
        a for a, q in exchange_by_asset.items() if q > 0 and '.' not in a
    }
    findings = []
    for asset in sorted(assets):
        findings.append(
            compare_qty(
                asset,
                float(books_by_asset.get(asset, 0.0)),
                float(exchange_by_asset.get(asset, 0.0)),
                relative_tolerance=relative_tolerance,
            )
        )
    return ReconReport(findings=findings)
