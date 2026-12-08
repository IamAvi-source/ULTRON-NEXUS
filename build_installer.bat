@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo Run install_and_run.bat once first to create .venv & exit /b 1)
".venv\Scripts\python.exe" -m pip install pyinstaller || exit /b 1
".venv\Scripts\python.exe" -m PyInstaller installer\ultron.spec --noconfirm --clean || exit /b 1
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
"%ISCC%" installer\ultron.iss || exit /b 1
echo.
echo Installer ready: dist-installer\ULTRON-NEXUS-Setup-4.1.0.exe
