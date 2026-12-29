@echo off
rem One-time setup: Python packages and the screen build. Needs Python 3.10+ and Node.js.
cd /d "%~dp0"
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
