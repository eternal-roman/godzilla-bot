"""Configuration get/update endpoints."""

import json
from pathlib import Path

from fastapi import APIRouter, Request, HTTPException

from dashboard.schemas import ConfigResponse

router = APIRouter()

# Reject oversized config payloads before json.load parses them. 256 KiB
# is generous for a sensible trading config and blocks memory-exhaustion
# payloads from authenticated callers.
_MAX_CONFIG_BYTES = 256 * 1024


@router.get("/config", response_model=ConfigResponse)
async def get_config(request: Request):
    config_path = Path(request.app.state.config_path)
    try:
        with open(config_path, encoding='utf-8') as f:
            data = json.load(f)
        return ConfigResponse(config=data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _normalize_config_body(body: dict) -> dict:
    """Accept bare config JSON; unwrap a single accidental ``{config: ...}`` layer."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Config body must be a JSON object")
    # Frontend sends the raw config object. Reject / unwrap common mistakes.
    if "trading" not in body and isinstance(body.get("config"), dict):
        inner = body["config"]
        if "trading" in inner:
            body = inner
        elif isinstance(inner.get("config"), dict) and "trading" in inner["config"]:
            body = inner["config"]
    if "trading" not in body:
        raise HTTPException(
            status_code=400,
            detail="Config must include a top-level 'trading' object",
        )
    return body


@router.put("/config", response_model=ConfigResponse)
async def update_config(request: Request, body: dict):
    config_path = Path(request.app.state.config_path)

    from config import load_settings
    tmp_path: Path | None = None
    try:
        body = _normalize_config_body(body)
        serialized = json.dumps(body, indent=2)
        if len(serialized.encode('utf-8')) > _MAX_CONFIG_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Config too large (>{_MAX_CONFIG_BYTES} bytes)",
            )
        # Write to temp file first, validate, then replace original.
        # UTF-8 encoding avoids the Windows cp1252 default.
        tmp_path = config_path.with_suffix('.tmp')
        with open(tmp_path, 'w', encoding='utf-8') as f:
            f.write(serialized)

        # Validate the temp config (will clamp values and attach warnings)
        settings = load_settings(str(tmp_path))

        # Validation passed -- replace original
        tmp_path.replace(config_path)
        request.app.state.settings = settings

        # Collect clamping warnings
        warnings = getattr(settings, '_clamped_warnings', [])

        # Re-read the (potentially clamped) file
        with open(config_path, encoding='utf-8') as f:
            validated = json.load(f)

        return ConfigResponse(
            config=validated,
            warnings=warnings,
            restart_required=True,
        )
    except HTTPException:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass
        raise
    except Exception as e:
        # Clean up temp file if it exists
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass
        raise HTTPException(status_code=400, detail=f"Invalid config: {e}")
