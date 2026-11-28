@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title KeyLens

if not exist ".venv\Scripts\python.exe" goto :create_venv
".venv\Scripts\python.exe" -c "import PySide6, comtypes, PIL, cv2" >nul 2>nul
if errorlevel 1 goto :install_deps
goto :run

:create_venv
echo [KeyLens] Creating local Python environment .venv ...
py -3 -m venv .venv
if errorlevel 1 python -m venv .venv
if errorlevel 1 goto :setup_error

:install_deps
echo [KeyLens] Installing dependencies. This can take a few minutes on first run ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :setup_error

:run
echo [KeyLens] Starting ...
".venv\Scripts\python.exe" main.py
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="0" goto :eof
echo.
echo [KeyLens] The application exited with code %CODE%.
echo See: %APPDATA%\KeyLens\logs\keylens.log
pause
exit /b %CODE%

:setup_error
echo.
echo [KeyLens] Setup failed. Review the error messages above.
echo If the network is unavailable, install dependencies manually:
echo   py -3 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
pause
exit /b 1
