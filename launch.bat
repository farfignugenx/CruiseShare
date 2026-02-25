@echo off
setlocal EnableExtensions

:: ============================================================
:: CruiseShare — launch.bat
:: Portable-friendly launcher with auto-bootstrap + GUI
:: ============================================================

title CruiseShare - Easy Launcher

:: Re-launch as Administrator if needed
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [*] Requesting Administrator elevation...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath ""%~f0"" -Verb RunAs"
    exit /b
)

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "BOOTSTRAP=%ROOT%\bootstrap.ps1"
set "PYTHON=%ROOT%\.venv\Scripts\python.exe"
set "GUI=%ROOT%\launcher_gui.py"

if not exist "%BOOTSTRAP%" (
    echo [!] Missing bootstrap.ps1 in this folder.
    pause
    exit /b 1
)

if not exist "%GUI%" (
    echo [!] Missing launcher_gui.py in this folder.
    pause
    exit /b 1
)

echo.
echo  ============================================================
echo    CruiseShare - Easy Launcher
echo  ============================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%BOOTSTRAP%" -ProjectRoot "%ROOT%"
if %errorlevel% neq 0 (
    echo [!] Runtime bootstrap failed.
    pause
    exit /b 1
)

if not exist "%PYTHON%" (
    echo [!] Python environment missing: %PYTHON%
    pause
    exit /b 1
)

echo [*] Launching GUI...
"%PYTHON%" "%GUI%"
if %errorlevel% neq 0 (
    echo [!] GUI exited with an error.
    pause
    exit /b 1
)

exit /b 0
