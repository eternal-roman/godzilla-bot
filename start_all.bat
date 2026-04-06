@echo off
title GodzillaBot Dashboard
cd /d "%~dp0"

python --version >NUL 2>&1 || (
    echo ERROR: Python not found. Install Python 3.11+
    pause
    exit /b 1
)

if not exist "frontend\dist\index.html" (
    echo Building frontend...
    cd frontend
    call npm install
    call npm run build
    cd ..
)

if exist ".venv\Scripts\activate.bat" call .venv\Scripts\activate.bat

echo.
echo   ========================================
echo     GodzillaBot Dashboard
echo     http://localhost:8080
echo     Press Ctrl+Break to stop
echo   ========================================
echo.

python main.py --dashboard --dry-run --port 8080
pause
