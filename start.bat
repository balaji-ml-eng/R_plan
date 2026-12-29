@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call setup.bat || exit /b 1
if not exist web\dist\index.html call setup.bat || exit /b 1
echo TerraPlot is at http://localhost:8600  -  close this window to stop it.
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8600"
.venv\Scripts\python app.py
pause
