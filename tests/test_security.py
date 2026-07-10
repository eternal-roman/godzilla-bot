"""Auth helpers and public-safe bind policy."""

import pytest

from security import is_loopback_host, tokens_equal


def test_tokens_equal_match():
    assert tokens_equal("abc", "abc") is True


def test_tokens_equal_mismatch_and_length():
    assert tokens_equal("abc", "abd") is False
    assert tokens_equal("short", "much-longer-token") is False
    assert tokens_equal("", "secret") is False
    assert tokens_equal("secret", "") is False
    assert tokens_equal(None, "x") is False


def test_tokens_equal_empty_expected_never_matches():
    assert tokens_equal("", "") is False


def test_loopback_hosts():
    assert is_loopback_host("127.0.0.1")
    assert is_loopback_host("localhost")
    assert is_loopback_host("::1")
    assert not is_loopback_host("0.0.0.0")
    assert not is_loopback_host("192.168.1.10")


@pytest.mark.asyncio
async def test_admin_refuses_non_loopback(monkeypatch):
    from bot.admin_server import start_admin_server

    monkeypatch.setenv("GODZILLABOT_ADMIN_TOKEN", "t")
    runner = await start_admin_server("0.0.0.0:9099", orchestrator=object())  # type: ignore[arg-type]
    assert runner is None
