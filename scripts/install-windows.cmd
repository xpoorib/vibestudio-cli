@echo off
REM VibeStudio quick installer (cmd fallback)
where python >nul 2>nul
if errorlevel 1 (
    echo Python not found. Install from https://www.python.org/downloads/ first.
    exit /b 1
)
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m vibestudio.cli.main doctor
echo.
echo Done. Use: .venv\Scripts\python.exe -m vibestudio.cli.main --help
echo Or run vibe.cmd in the repository root.
