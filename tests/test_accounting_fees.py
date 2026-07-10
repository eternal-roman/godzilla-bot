"""Accounting fee authority tests (A-25 / A-26).

Pinned to kraken-cli fee skill + TradeVolume starter rates.
"""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from services.fee_calculator import (
    calculate_fees,
    get_fee_rates,
    parse_trade_volume_payload,
)


FIXTURE = Path(__file__).parent / "fixtures" / "accounting" / "trade_volume_starter.json"


class TestFeeScheduleAuthority:
    def test_starter_rates_match_kraken_cli_skill(self):
        """Starter maker 0.16%, taker 0.26% (kraken-cli fee-optimization)."""
        rates = get_fee_rates(Decimal("0"))
        assert rates.maker == Decimal("0.0016")
        assert rates.taker == Decimal("0.0026")

    def test_starter_not_legacy_040_taker(self):
        rates = get_fee_rates(Decimal("0"))
        assert rates.taker != Decimal("0.0040")
        assert rates.maker != Decimal("0.0025")

    def test_round_trip_maker_taker_default(self):
        """Maker entry + taker exit on $1000 = $4.20 (0.42%)."""
        fees = calculate_fees(Decimal("1000"))
        assert float(fees.round_trip_fee_usd) == pytest.approx(4.20, abs=0.01)
        assert float(fees.fee_pct) == pytest.approx(0.42, abs=0.01)

    def test_higher_volume_lower_fees(self):
        low = calculate_fees(Decimal("1000"), volume_30d_usd=Decimal("0"))
        high = calculate_fees(Decimal("1000"), volume_30d_usd=Decimal("1000000"))
        assert high.round_trip_fee_usd < low.round_trip_fee_usd

    def test_parse_trade_volume_fixture(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        parsed = parse_trade_volume_payload(payload, pair_hint="XXBTZUSD")
        assert parsed["volume_30d_usd"] == Decimal("0")
        assert parsed["maker"] == Decimal("0.0016")
        assert parsed["taker"] == Decimal("0.0026")

    def test_live_rates_override_table(self):
        """When live rates provided, calculate_fees uses them."""
        fees = calculate_fees(
            Decimal("1000"),
            entry_type="taker",
            exit_type="taker",
            volume_30d_usd=Decimal("0"),
            live_maker=Decimal("0.0010"),
            live_taker=Decimal("0.0020"),
        )
        # 0.20% * 2 * 1000 = 4.00
        assert float(fees.round_trip_fee_usd) == pytest.approx(4.0, abs=0.01)
