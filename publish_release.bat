@echo off
setlocal
cd /d "%~dp0"
rem Usage: publish_release.bat [repo-name]   (needs: gh auth login, and build_installer.bat already run)
set "REPO=%~1"
if "%REPO%"=="" set "REPO=ULTRON-NEXUS"
set "SETUP=dist-installer\ULTRON-NEXUS-Setup-4.1.0.exe"
powershell -NoProfile -Command "(Get-FileHash '%SETUP%' -Algorithm SHA256).Hash.ToLower() + '  ULTRON-NEXUS-Setup-4.1.0.exe' | Set-Content -Encoding ascii 'dist-installer\SHA256SUMS.txt'"
if not exist "%SETUP%" (echo Run build_installer.bat first & exit /b 1)
gh repo view "%REPO%" >nul 2>nul
if errorlevel 1 (
  gh repo create "%REPO%" --public --source . --remote origin --push --description "ULTRON-NEXUS v4 - autonomous voice-driven Windows + web agent with a liquid particle HUD" || exit /b 1
) else (
  git push -u origin main || exit /b 1
)
gh release create v4.1.0 "%SETUP%" "dist-installer\SHA256SUMS.txt" --title "ULTRON-NEXUS v4.1.0" --notes "Download ULTRON-NEXUS-Setup-4.1.0.exe, double-click it and follow the installer. Windows SmartScreen may warn because the installer is unsigned: More info > Run anyway." || exit /b 1
echo Published.
