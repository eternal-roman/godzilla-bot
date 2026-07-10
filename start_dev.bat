@echo off
title GodzillaBot Development
cd /d "%~dp0"

echo Starting GodzillaBot in DEVELOPMENT mode...
echo.

REM Activate .venv in the child window if present so the API runs with
REM the project's pinned Python interpreter (matches start_all.bat).
if exist ".venv\Scripts\activate.bat" (
    start "GodzillaBot API" cmd /k "call .venv\Scripts\activate.bat && python main.py --dashboard --dry-run --port 8080"
) else (
    start "GodzillaBot API" cmd /k "python main.py --dashboard --dry-run --port 8080"
)
start "Vite Dev Server" cmd /k "cd frontend && npm run dev"

echo   Dashboard: http://localhost:5173 (Vite hot-reload)
echo   API:       http://localhost:8080/api
echo.
echo   Both windows must be open for full functionality.
