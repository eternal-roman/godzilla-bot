"""Regression tests for optional headless admin bind parsing."""

from bot.admin_server import _parse_bind


def test_parse_bind_invalid_port_uses_host_only_and_default_port():
    """Non-numeric port must not pass the full bind string as hostname to TCPSite."""
    host, port = _parse_bind("127.0.0.1:invalid")
    assert host == "127.0.0.1"
    assert port == 9099


def test_parse_bind_valid_host_port():
    host, port = _parse_bind("127.0.0.1:8080")
    assert host == "127.0.0.1"
    assert port == 8080


def test_parse_bind_empty_defaults():
    host, port = _parse_bind("")
    assert host == "127.0.0.1"
    assert port == 9099


def test_parse_bind_host_only_uses_default_port():
    host, port = _parse_bind("localhost")
    assert host == "localhost"
    assert port == 9099
