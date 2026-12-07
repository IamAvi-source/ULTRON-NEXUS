@echo off
setlocal
cd /d "%~dp0"
title ULTRON-NEXUS v4 // Installer and Launcher
echo ====================================================================
echo   ULTRON-NEXUS v4 AUTONOMOUS EDITION
echo ====================================================================

set "VENV_DIR=%~dp0.venv"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "MARKER=%~dp0.venv\.deps_ok"

rem A .venv copied from another PC or sandbox points at a Python that no longer exists. Rebuild it.
rem This file avoids parenthesised blocks on purpose: paths like "Program Files (x86)" break them.
if not exist "%VENV_DIR%" goto :find_python
"%VENV_PY%" -c "import sys" >nul 2>nul
if not errorlevel 1 goto :have_venv
echo Existing .venv does not work on this machine - rebuilding it...
rmdir /s /q "%VENV_DIR%"

:find_python
set "PY_CMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto :make_venv
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto :make_venv

echo.
echo ERROR: Python 3.10 or newer was not found on this machine.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
echo or run:  winget install Python.Python.3.12
echo Then double-click this file again.
pause
exit /b 1

:make_venv
echo [1/4] Creating virtual environment...
%PY_CMD% -m venv "%VENV_DIR%"
if exist "%VENV_PY%" goto :have_venv
echo ERROR: Could not create the virtual environment.
pause
exit /b 1

:have_venv
if exist "%MARKER%" goto :launch

echo [2/4] Installing core packages...
"%VENV_PY%" -m pip install --upgrade pip >nul 2>nul
"%VENV_PY%" -m pip install -r "%~dp0requirements.txt"
if not errorlevel 1 goto :core_ok
echo.
echo ERROR: Core package install failed. Check your internet connection and run again.
pause
exit /b 1

:core_ok
set "PF86=%ProgramFiles(x86)%"
if exist "%PF86%\Microsoft\Edge\Application\msedge.exe" goto :have_edge
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" goto :have_edge
echo [3/4] Edge not found - downloading Chromium for browser control...
"%VENV_PY%" -m playwright install chromium
goto :optional

:have_edge
echo [3/4] Microsoft Edge found - skipping browser download.

:optional
echo [4/4] Installing optional voice and gesture packages (failure here is OK)...
"%VENV_PY%" -m pip install -r "%~dp0requirements-optional.txt"
if errorlevel 1 echo Optional packages were skipped - wake word and gestures will be unavailable.
echo ok> "%MARKER%"

:launch
echo Launching ULTRON-NEXUS v4 HUD...
"%VENV_PY%" "%~dp0main.py"
if errorlevel 1 echo ULTRON exited with an error. If this keeps happening, delete the .venv folder and run again.
pause
