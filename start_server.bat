@echo off
REM ==========================================================================
REM  RRBP DocGen web - run the server on an office Windows PC.
REM  Other PCs on the office network open  http://<this-PC's-IP>:8000
REM                                                RRBP Advisors | www.rrbp.in
REM  Needs: Python 3.12 (python.org, tick "Add python.exe to PATH")
REM  PDFs:  uses Microsoft Word on this PC if installed, otherwise LibreOffice
REM ==========================================================================
setlocal
cd /d "%~dp0"
title RRBP DocGen web server

where python >nul 2>nul
if errorlevel 1 (
    echo  Python was not found. Install Python 3.12 from https://www.python.org/downloads/windows/
    echo  and tick "Add python.exe to PATH" on the first screen of the installer.
    pause
    exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,10) else 1)" 2>nul
if errorlevel 1 (
    echo  This needs Python 3.10 or newer. Install Python 3.12 from python.org.
    pause
    exit /b 1
)

if not exist .venv-web (
    echo  First start: installing libraries ^(3-5 minutes^)...
    python -m venv .venv-web || goto :fail
    call .venv-web\Scripts\activate.bat
    python -m pip install --upgrade pip >nul
    pip install -r requirements-web.txt || goto :fail
) else (
    call .venv-web\Scripts\activate.bat
)

REM Web data is kept next to the program, in the "data" folder
if "%RRBP_DOCGEN_HOME%"=="" set RRBP_DOCGEN_HOME=%~dp0data
echo.
echo  Data folder: %RRBP_DOCGEN_HOME%
echo  Keep this window open while people are using RRBP DocGen.
python -m web --port 8000
pause
exit /b 0

:fail
echo.
echo  Setup failed. Scroll up for the first ERROR line.
pause
exit /b 1
