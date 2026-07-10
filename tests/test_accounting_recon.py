"""Structured recon findings."""

from services.accounting.recon import compare_qty, build_report


class TestRecon:
    def test_critical_when_books_exceed_exchange(self):
        f = compare_qty('BTC', books_qty=1.0, exchange_qty=0.5)
        assert f.severity == 'CRITICAL'

    def test_ok_within_tolerance(self):
        f = compare_qty('BTC', books_qty=1.0, exchange_qty=0.96)
        assert f.severity == 'OK'

    def test_warn_exchange_higher(self):
        f = compare_qty('ETH', books_qty=0.0, exchange_qty=2.0)
        assert f.severity == 'WARN'

    def test_build_report(self):
        report = build_report({'BTC': 1.0}, {'BTC': 0.5})
        assert report.critical_count == 1
        assert not report.ok
