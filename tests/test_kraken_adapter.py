"""Tests for KrakenExchangeAdapter: nonce generation, asset mapping, base64 padding."""

import pytest
import time
import base64
from exchange.kraken_adapter import KrakenAssetMapper, KrakenExchangeAdapter


# ── Asset Mapping ────────────────────────────────────────────────────

class TestKrakenAssetMapper:
    """Tests for bidirectional asset name translation."""

    @pytest.mark.parametrize('kraken,standard', [
        ('XXBT', 'BTC'), ('XBT', 'BTC'), ('XETH', 'ETH'),
        ('ZUSD', 'USD'), ('ZEUR', 'EUR'), ('XADA', 'ADA'),
        ('SOL', 'SOL'), ('DOT', 'DOT'),  # passthrough
        ('XXBT.S', 'BTC'), ('XETH.M', 'ETH'),  # dotted suffix stripped
    ])
    def test_from_kraken(self, kraken, standard):
        assert KrakenAssetMapper.from_kraken(kraken) == standard

    def test_to_kraken_btc_to_xbt(self):
        assert KrakenAssetMapper.to_kraken('BTC') == 'XBT'
        assert KrakenAssetMapper.to_kraken('SOL') == 'SOL'  # passthrough

    def test_roundtrip_standard_assets(self):
        for kraken_name, standard_name in [
            ('XBT', 'BTC'), ('XETH', 'ETH'), ('ZUSD', 'USD'),
        ]:
            mapped = KrakenAssetMapper.from_kraken(kraken_name)
            assert mapped == standard_name
            back = KrakenAssetMapper.to_kraken(mapped)
            assert back in ('XBT', 'XXBT', 'XETH', 'ZUSD', standard_name)


class TestParseBalanceAsset:
    """Tests for parse_balance_asset: splitting dotted balance entries."""

    @pytest.mark.parametrize('raw,expected_base,expected_suffix', [
        ('XXBT', 'BTC', ''),
        ('XXBT.S', 'BTC', 'S'),
        ('XETH.F', 'ETH', 'F'),
        ('SOL', 'SOL', ''),
        ('SOL.M', 'SOL', 'M'),
        ('XXBT.S.M', 'BTC', 'S'),  # multiple dots: first split only
    ])
    def test_parse_balance_asset(self, raw, expected_base, expected_suffix):
        base, suffix = KrakenAssetMapper.parse_balance_asset(raw)
        assert base == expected_base
        assert suffix == expected_suffix


# ── Nonce Generation ─────────────────────────────────────────────────

class TestNonceGeneration:
    """Tests for _generate_nonce: monotonicity, thread safety, clock handling."""

    def _make_adapter(self):
        """Create adapter with dummy credentials (won't connect)."""
        # Use a valid base64 string for the secret
        return KrakenExchangeAdapter(
            api_key='test_key',
            api_secret=base64.b64encode(b'test_secret').decode(),
        )

    def test_nonce_is_positive_integer(self):
        adapter = self._make_adapter()
        nonce = adapter._generate_nonce()
        assert isinstance(nonce, int)
        assert nonce > 0

    def test_nonce_monotonically_increasing(self):
        """100 rapid nonce calls should produce strictly increasing values."""
        adapter = self._make_adapter()
        nonces = [adapter._generate_nonce() for _ in range(100)]
        for i in range(1, len(nonces)):
            assert nonces[i] > nonces[i - 1], \
                f"Nonce {nonces[i]} at index {i} is not greater than {nonces[i-1]}"

    def test_nonce_based_on_time_ns(self):
        """First nonce should be approximately current time in nanoseconds."""
        adapter = self._make_adapter()
        before = time.time_ns()
        nonce = adapter._generate_nonce()
        after = time.time_ns()
        # 100ms margin tolerates Windows timer jitter under CI load.
        assert before <= nonce <= after + 100_000_000

    def test_nonce_survives_simulated_clock_rollback(self):
        """If last_nonce is in the future (clock went back), nonce still increments."""
        adapter = self._make_adapter()
        # Set _last_nonce to a future value
        adapter._last_nonce = int(time.time() * 1_000_000_000) + 100_000_000_000
        old_nonce = adapter._last_nonce
        new_nonce = adapter._generate_nonce()
        assert new_nonce == old_nonce + 1

    def test_nonce_unique_across_1000_calls(self):
        """All nonces should be unique."""
        adapter = self._make_adapter()
        nonces = [adapter._generate_nonce() for _ in range(1000)]
        assert len(set(nonces)) == 1000


# ── Base64 Padding Fix ───────────────────────────────────────────────

class TestBase64PaddingFix:
    """Tests for _fix_base64_padding: handles missing padding characters."""

    def _fix(self, secret):
        """Call _fix_base64_padding on a dummy adapter."""
        adapter = KrakenExchangeAdapter.__new__(KrakenExchangeAdapter)
        return adapter._fix_base64_padding(secret)

    def test_valid_base64_unchanged(self):
        """Already valid base64 should be returned as-is."""
        valid = base64.b64encode(b'test_secret_key').decode()
        assert self._fix(valid) == valid

    def test_missing_one_pad_fixed(self):
        """Base64 missing padding characters should be fixed.

        We construct a secret whose length (mod 3) guarantees the base64
        encoding ends with ``=`` padding. ``b'test_secret_keyX'`` is 16
        bytes → 22-char base64 + ``==`` padding. Stripping the padding
        and passing it through ``_fix_base64_padding`` should restore a
        decodeable result.
        """
        valid = base64.b64encode(b'test_secret_keyX').decode()
        assert valid.endswith('='), (
            f"Test fixture is invalid -- base64 of 16-byte input should "
            f"end with '=' padding, got {valid!r}"
        )
        stripped = valid.rstrip('=')
        assert stripped != valid  # something was actually removed
        result = self._fix(stripped)
        # Should be decodeable after fix
        decoded = base64.b64decode(result, validate=True)
        assert decoded == b'test_secret_keyX'

    def test_whitespace_stripped(self):
        """Leading/trailing whitespace should be stripped."""
        valid = base64.b64encode(b'hello').decode()
        result = self._fix(f"  {valid}  ")
        assert result == valid

    def test_invalid_base64_raises(self):
        """Completely invalid base64 should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid Kraken API secret"):
            self._fix("not!valid@base64$$$")

    def test_empty_string_returns_empty(self):
        """Empty string is technically valid base64 (decodes to empty bytes)."""
        result = self._fix("")
        assert result == ""
        # Verify it decodes without error
        assert base64.b64decode(result, validate=True) == b""
