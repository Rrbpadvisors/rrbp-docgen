@echo off
REM ==========================================================================
REM  RRBP DocGen - build the Windows app (.exe) and, if Inno Setup is
REM  installed, a one-click installer.            RRBP Advisors | www.rrbp.in
REM
REM  Needs: Python 3.12 (3.10 - 3.13 work) (python.org, tick "Add python.exe to PATH")
REM  Optional: Inno Setup 6 (jrsoftware.org) for RRBP_DocGen_Setup.exe
REM ==========================================================================
setlocal
cd /d "%~dp0"

echo.
echo  RRBP DocGen - Windows build          RRBP Advisors ^| www.rrbp.in
echo  ------------------------------------------------------------------
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo  Python was not found.
    echo  Install Python 3.12 from https://www.python.org/downloads/windows/
    echo  and tick "Add python.exe to PATH" on the first screen of the installer.
    pause
    exit /b 1
)

python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,10) else 1)" 2>nul
if errorlevel 1 (
    echo  This build needs Python 3.10 or newer. You have:
    python --version
    echo  Install Python 3.12 from https://www.python.org/downloads/windows/
    pause
    exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info[:2] <= (3,13) else 1)" 2>nul
if errorlevel 1 (
    echo  NOTE: You have a very new Python version. If the build fails while
    echo        installing PySide6, install Python 3.12 and run this again.
    echo.
)
for /f "delims=" %%v in ('python --version') do echo  Using %%v
echo.

if not exist .venv (
    echo [1/4] Creating build environment...
    python -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat

echo [2/4] Installing libraries...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt pyinstaller || goto :fail

if not exist assets\rrbp_logo.png (
    echo.
    echo  NOTE: assets\rrbp_logo.png not found - the app will use the RRBP text mark.
    echo        Copy rrbp-logo.png from the "RRBP Brand" folder to assets\rrbp_logo.png
    echo        and run this script again, or set the logo later in Settings.
    echo.
)

echo [3/4] Building RRBP DocGen.exe ...
pyinstaller --noconfirm --clean --windowed ^
    --name "RRBP DocGen" ^
    --icon assets\app.ico ^
    --add-data "assets;assets" ^
    --collect-all docx ^
    --collect-all docxcompose ^
    --collect-all docxtpl ^
    --collect-data reportlab ^
    --hidden-import win32com.client ^
    --hidden-import pythoncom ^
    --version-file version_info.txt ^
    main.py || goto :fail

echo [4/4] Building installer...
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
    %ISCC% installer.iss || goto :fail
    echo.
    echo Installer ready: dist\RRBP_DocGen_Setup.exe
) else (
    echo Inno Setup not found - skipping installer.
    echo The app is ready to run from: dist\RRBP DocGen\RRBP DocGen.exe
)
echo.
echo  ==================================================================
echo   Done. Opening the dist folder...
echo  ==================================================================
start "" explorer "%~dp0dist"
pause
exit /b 0

:fail
echo.
echo  Build failed. Scroll up to the first red/ERROR line, or see the
echo  Troubleshooting table in the build guide.
pause
exit /b 1
