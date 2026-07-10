"""Config PUT body normalization (unwrap accidental wrappers)."""

import pytest
from fastapi import HTTPException

from dashboard.routers.config import _normalize_config_body


def test_bare_config_ok():
    body = {"trading": {"mode": "dry_run"}, "risk": {}}
    assert _normalize_config_body(body)["trading"]["mode"] == "dry_run"


def test_unwrap_single_config_wrapper():
    body = {"config": {"trading": {"mode": "dry_run"}, "risk": {}}}
    out = _normalize_config_body(body)
    assert out["trading"]["mode"] == "dry_run"
    assert "config" not in out or "trading" in out


def test_unwrap_double_nested():
    body = {"config": {"config": {"trading": {"mode": "live"}}}}
    out = _normalize_config_body(body)
    assert out["trading"]["mode"] == "live"


def test_reject_missing_trading():
    with pytest.raises(HTTPException) as ei:
        _normalize_config_body({"risk": {}})
    assert ei.value.status_code == 400
