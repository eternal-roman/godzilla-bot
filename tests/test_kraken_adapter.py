"""Tests for KrakenExchangeAdapter: nonce generation, asset mapping, base64 padding."""

import pytest
import time
import base64
from exchange.kraken_adapter import KrakenAssetMapper, KrakenExchangeAdapter


# ── Asset Mapping ────────────────────────────────────────────────────

class TestKrakenAssetMapper:
    """Tests for bidirectional asset name translation."""

    def test_from_kraken_xxbt_to_btc(self):
        assert KrakenAssetMapper.from_kraken('XXBT') == 'BTC'

    def test_from_kraken_xbt_to_btc(self):
        assert KrakenAssetMapper.from_kraken('XBT') == 'BTC'

    def test_from_kraken_xeth_to_eth(self):
        assert KrakenAssetMapper.from_kraken('XETH') == 'ETH'

    def test_from_kraken_zusd_to_usd(self):
        assert KrakenAssetMapper.from_kraken('ZUSD') == 'USD'

    def test_from_kraken_zeur_to_eur(self):
        assert KrakenAssetMapper.from_kraken('ZEUR') == 'EUR'

    def test_from_kraken_xada_to_ada(self):
        assert KrakenAssetMapper.from_kraken('XADA') == 'ADA'

    def test_from_kraken_unknown_passthrough(self):
        """Unknown assets should pass through unchanged."""
        assert KrakenAssetMapper.from_kraken('SOL') == 'SOL'
        assert KrakenAssetMapper.from_kraken('DOT') == 'DOT'
        assert KrakenAssetMapper.from_kraken('AVAX') == 'AVAX'

    def test_to_kraken_btc_to_xbt(self):
        """BTC should always map to XBT (explicit override, not dict reversal)."""
        assert KrakenAssetMapper.to_kraken('BTC') == 'XBT'

    def test_to_kraken_unknown_passthrough(self):
        """Unknown assets should pass through unchanged."""
        assert KrakenAssetMapper.to_kraken('SOL') == 'SOL'

    def test_from_kraken_dotted_suffix_stripped(self):
        """Staked assets like 'XXBT.S' should map to 'BTC'."""
        assert KrakenAssetMapper.from_kraken('XXBT.S') == 'BTC'
        assert KrakenAssetMapper.from_kraken('XETH.M') == 'ETH'

    def test_roundtrip_standard_assets(self):
        """to_kraken(from_kraken(x)) should be stable for known assets."""
        for kraken_name, standard_name in [
            ('XBT', 'BTC'), ('XETH', 'ETH'), ('ZUSD', 'USD'),
        ]:
            mapped = KrakenAssetMapper.from_kraken(kraken_name)
            assert mapped == standard_name
            # Note: to_kraken('BTC') -> 'XBT', to_kraken('ETH') -> 'XETH' (via dict)
            back = KrakenAssetMapper.to_kraken(mapped)
            assert back in ('XBT', 'XXBT', 'XETH', 'ZUSD', standard_name)


class TestParseBalanceAsset:
    """Tests for parse_balance_asset: splitting dotted balance entries."""

    def test_simple_asset(self):
        base, suffix = KrakenAssetMapper.parse_balance_asset('XXBT')
        assert base == 'BTC'
        assert suffix == ''

    def test_staked_asset(self):
        base, suffix = KrakenAssetMapper.parse_balance_asset('XXBT.S')
        assert base == 'BTC'
        assert suffix == 'S'

    def test_flex_asset(self):
        base, suffix = KrakenAssetMapper.parse_balance_asset('XETH.F')
        assert base == 'ETH'
        assert suffix == 'F'

    def test_unknown_asset_no_suffix(self):
        base, suffix = KrakenAssetMapper.parse_balance_asset('SOL')
        assert base == 'SOL'
        assert suffix == ''

    def test_unknown_asset_with_suffix(self):
        base, suffix = KrakenAssetMapper.parse_balance_asset('SOL.M')
        assert base == 'SOL'
        assert suffix == 'M'

    def test_multiple_dots_only_first_split(self):
        """Assets with multiple dots should only split on first dot."""
        base, suffix = KrakenAssetMapper.parse_balance_asset('XXBT.S.M')
        assert base == 'BTC'
        assert suffix == 'S'  # Only second part (index 1)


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
        before = int(time.time() * 1_000_000_000)
        nonce = adapter._generate_nonce()
        after = int(time.time() * 1_000_000_000)
        assert before <= nonce <= after + 1_000_000  # allow small margin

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
        """Base64 missing 1 padding character should be fixed."""
        valid = base64.b64encode(b'test_secret_key').decode()
        if valid.endswith('='):
            stripped = valid.rstrip('=')
            result = self._fix(stripped)
            # Should be decodeable after fix
            base64.b64decode(result, validate=True)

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
