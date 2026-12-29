@echo off
rem One-time setup: Python packages and the screen build. Needs Python 3.10+ and Node.js 18+.
cd /d "%~dp0"
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 || (echo Python 3.10 or newer is needed: https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^) & goto :failed)
where npm >nul 2>&1 || (echo Node.js 18 or newer is needed: https://nodejs.org & goto :failed)
if not exist .venv\Scripts\python.exe python -m venv .venv || goto :failed
.venv\Scripts\python -m pip install -r requirements.txt || goto :failed
cd web
call npm ci || goto :failed
call npm run build || goto :failed
cd ..
echo Setup finished. Run start.bat
exit /b 0
:failed
echo Setup failed. See the message above.
pause
exit /b 1
