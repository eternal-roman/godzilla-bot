"""Configuration get/update endpoints."""

import json
from pathlib import Path

from fastapi import APIRouter, Request, HTTPException

from dashboard.schemas import ConfigResponse

router = APIRouter()


@router.get("/config", response_model=ConfigResponse)
async def get_config(request: Request):
    config_path = Path(request.app.state.config_path)
    try:
        with open(config_path) as f:
            data = json.load(f)
        return ConfigResponse(config=data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/config", response_model=ConfigResponse)
async def update_config(request: Request, body: dict):
    config_path = Path(request.app.state.config_path)

    from config import load_settings
    tmp_path: Path | None = None
    try:
        # Write to temp file first, validate, then replace original
        tmp_path = config_path.with_suffix('.tmp')
        with open(tmp_path, 'w') as f:
            json.dump(body, f, indent=2)

        # Validate the temp config (will clamp values and attach warnings)
        settings = load_settings(str(tmp_path))

        # Validation passed -- replace original
        tmp_path.replace(config_path)
        request.app.state.settings = settings

        # Collect clamping warnings
        warnings = getattr(settings, '_clamped_warnings', [])

        # Re-read the (potentially clamped) file
        with open(config_path) as f:
            validated = json.load(f)

        return ConfigResponse(config=validated, warnings=warnings)
    except Exception as e:
        # Clean up temp file if it exists
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
        raise HTTPException(status_code=400, detail=f"Invalid config: {e}")
