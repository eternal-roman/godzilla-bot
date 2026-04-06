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

    # Validate by attempting to load with the existing loader
    from config import load_settings
    try:
        # Write the new config
        with open(config_path, 'w') as f:
            json.dump(body, f, indent=2)

        # Reload to validate (will clamp values)
        settings = load_settings(str(config_path))
        request.app.state.settings = settings

        # Re-read the (potentially clamped) file
        with open(config_path) as f:
            validated = json.load(f)

        return ConfigResponse(config=validated)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid config: {e}")
