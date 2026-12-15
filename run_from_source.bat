@echo off
REM RRBP DocGen - run directly from source (no build). RRBP Advisors | www.rrbp.in
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.11+ is required. Download it from https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv (
    echo Creating virtual environment...
    python -m venv .venv || (pause & exit /b 1)
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    pip install -r requirements.txt || (pause & exit /b 1)
) else (
    call .venv\Scripts\activate.bat
)
start "" pythonw main.py
