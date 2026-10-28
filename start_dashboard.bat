@echo off
echo ========================================
echo  Trading Bot Dashboard Launcher
echo ========================================
echo.

REM Check if WSL is installed
echo Checking WSL installation...
wsl --list >nul 2>&1
if %errorlevel% neq 0 (
    echo WSL is not installed. Please run: python setup_wsl.py
    pause
    exit /b 1
)

echo WSL is installed. Starting dashboard...
echo.

REM Start WSL and run dashboard
echo Starting web dashboard...
echo Dashboard will be available at: http://localhost:8050
echo.
wsl -e bash -c "cd ~/trading_bot && echo '📊 Starting Trading Dashboard...' && python3 dashboard.py"

echo.
echo Dashboard stopped. Press any key to exit...
pause >nul