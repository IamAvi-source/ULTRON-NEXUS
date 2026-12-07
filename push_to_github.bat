@echo off
title Push ULTRON-NEXUS v4 to GitHub
echo ====================================================================
echo   GitHub Repository Initializer (Author: Avinash Narayan Bhalerao)
echo ====================================================================
set /p REPO_URL="Paste your empty GitHub repo URL (e.g. https://github.com/username/ULTRON-NEXUS.git): "
git init
git config user.name "Avinash Narayan Bhalerao"
git add .
git commit -m "Initial commit: ULTRON-NEXUS v4 Full Autonomous AI & Always-On Wake Word"
git branch -M main
git remote add origin %REPO_URL%
git push -u origin main
echo Done!
pause
