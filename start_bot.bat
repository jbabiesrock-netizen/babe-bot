@echo off
echo ========================================
echo    Trading Bot Launcher (Windows)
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

echo WSL is installed. Starting trading bot...
echo.

REM Start WSL and run bot
wsl -e bash -c "cd ~/trading_bot && echo '🤖 Starting Trading Bot...' && python3 main_trading_bot.py"

echo.
echo Trading bot stopped. Press any key to exit...
pause >nul