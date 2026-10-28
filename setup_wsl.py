"""
WSL Setup Script for Trading Bot
Automated setup for Windows 10/11 with WSL
"""

import subprocess
import sys
import os

def run_command(command, description=""):
    """Run a command and handle errors"""
    print(f"\n🔧 {description}")
    print(f"Running: {command}")
    
    try:
        result = subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
        print("✅ Success!")
        if result.stdout:
            print(f"Output: {result.stdout}")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Error: {e}")
        if e.stderr:
            print(f"Error details: {e.stderr}")
        return False

def check_wsl_installed():
    """Check if WSL is already installed"""
    try:
        result = subprocess.run("wsl --list", shell=True, capture_output=True, text=True)
        return result.returncode == 0
    except:
        return False

def setup_wsl():
    """Setup WSL for trading bot development"""
    print("🚀 Setting up WSL for Trading Bot Development")
    print("=" * 50)
    
    # Step 1: Check WSL installation
    print("\n📋 Step 1: Checking WSL Installation")
    if check_wsl_installed():
        print("✅ WSL is already installed")
    else:
        print("❌ WSL is not installed")
        install = input("Would you like to install WSL? (y/n): ")
        if install.lower() == 'y':
            if not run_command("wsl --install", "Installing WSL with Ubuntu"):
                print("❌ Failed to install WSL. Please run 'wsl --install' manually as Administrator.")
                return False
            print("🔄 Please restart your computer after WSL installation completes.")
            input("Press Enter after restart to continue...")
        else:
            print("❌ Cannot proceed without WSL.")
            return False
    
    # Step 2: Check if Ubuntu is running
    print("\n📋 Step 2: Checking Ubuntu Setup")
    if not run_command("wsl --list --running", "Checking running WSL distributions"):
        print("⚠️  Ubuntu may not be running. Starting WSL...")
        run_command("wsl", "Starting WSL")
    
    # Step 3: Setup Ubuntu environment
    ubuntu_commands = [
        ("sudo apt update", "Updating package lists"),
        ("sudo apt upgrade -y", "Upgrading packages"),
        ("sudo apt install python3 python3-pip git curl wget build-essential -y", "Installing Python and basic tools"),
        ("pip3 install --upgrade pip", "Upgrading pip"),
        ("mkdir -p ~/trading_bot", "Creating trading bot directory"),
        ("cd ~/trading_bot && pwd", "Navigating to trading bot directory")
    ]
    
    for cmd, desc in ubuntu_commands:
        wsl_cmd = f'wsl -e bash -c "{cmd}"'
        if not run_command(wsl_cmd, desc):
            print(f"⚠️  Failed to execute: {desc}")
    
    # Step 4: Install TA-Lib dependencies
    print("\n📋 Step 3: Installing TA-Lib Dependencies")
    talib_commands = [
        ("sudo apt install wget -y", "Installing wget"),
        ("cd ~ && wget http://prdownloads.sourceforge.net/ta-lib/ta-lib-0.4.0-src.tar.gz", "Downloading TA-Lib source"),
        ("cd ~ && tar -xzf ta-lib-0.4.0-src.tar.gz", "Extracting TA-Lib"),
        ("cd ~/ta-lib && ./configure --prefix=/usr", "Configuring TA-Lib"),
        ("cd ~/ta-lib && make", "Building TA-Lib (this may take a while)"),
        ("cd ~/ta-lib && sudo make install", "Installing TA-Lib"),
        ("cd ~/trading_bot && pip3 install ta-lib", "Installing Python TA-Lib wrapper")
    ]
    
    for cmd, desc in talib_commands:
        wsl_cmd = f'wsl -e bash -c "{cmd}"'
        if not run_command(wsl_cmd, desc):
            print(f"⚠️  Failed to execute: {desc}")
            if "make" in cmd:
                print("⏳ TA-Lib compilation can take 10-15 minutes. Please be patient.")
    
    # Step 5: Install Python trading libraries
    print("\n📋 Step 4: Installing Python Trading Libraries")
    trading_libs = [
        "pandas>=2.0.0",
        "numpy>=1.24.0",
        "ccxt>=4.0.0",
        "matplotlib>=3.7.0",
        "plotly>=5.15.0",
        "requests>=2.31.0",
        "websocket-client>=1.6.0",
        "python-dotenv>=1.0.0",
        "schedule>=1.2.0",
        "aiohttp>=3.8.0",
        "flask>=2.3.0",
        "yfinance>=0.2.18",
        "beautifulsoup4>=4.12.0",
        "lxml>=4.9.0"
    ]
    
    for lib in trading_libs:
        wsl_cmd = f'wsl -e bash -c "cd ~/trading_bot && pip3 install {lib}"'
        if not run_command(wsl_cmd, f"Installing {lib}"):
            print(f"⚠️  Failed to install: {lib}")
    
    # Step 6: Copy trading bot files to WSL
    print("\n📋 Step 5: Copying Trading Bot Files")
    bot_files = [
        "main_trading_bot.py",
        "config.json",
        "quotex_integration.py",
        "risk_management.py",
        "dashboard.py",
        "requirements.txt"
    ]
    
    for file in bot_files:
        if os.path.exists(file):
            wsl_cmd = f'wsl cp "{os.path.abspath(file)}" ~/trading_bot/'
            if not run_command(wsl_cmd, f"Copying {file}"):
                print(f"⚠️  Failed to copy: {file}")
        else:
            print(f"⚠️  File not found: {file}")
    
    # Step 7: Create startup script
    print("\n📋 Step 6: Creating Startup Script")
    startup_script = """#!/bin/bash
# Trading Bot Startup Script

echo "🤖 Starting Trading Bot..."
echo "Current directory: $(pwd)"
echo "Python version: $(python3 --version)"

# Navigate to trading bot directory
cd ~/trading_bot

# Check if config exists
if [ ! -f "config.json" ]; then
    echo "❌ config.json not found!"
    exit 1
fi

# Activate virtual environment if exists
if [ -d "venv" ]; then
    source venv/bin/activate
    echo "✅ Virtual environment activated"
fi

# Start the trading bot
echo "🚀 Launching trading bot..."
python3 main_trading_bot.py
"""
    
    with open("start_bot.sh", "w") as f:
        f.write(startup_script)
    
    run_command("wsl cp start_bot.sh ~/trading_bot/", "Copying startup script")
    run_command('wsl -e bash -c "chmod +x ~/trading_bot/start_bot.sh"', "Making startup script executable")
    
    print("\n✅ WSL Setup Complete!")
    print("=" * 50)
    print("\n🎯 Next Steps:")
    print("1. Open WSL: Type 'wsl' in Command Prompt")
    print("2. Navigate to bot: cd ~/trading_bot")
    print("3. Edit config: nano config.json")
    print("4. Start bot: ./start_bot.sh")
    print("5. Or run dashboard: python3 dashboard.py")
    
    print("\n📚 Useful WSL Commands:")
    print("- wsl: Enter Linux environment")
    print("- exit: Exit Linux environment")
    print("- wsl --shutdown: Shutdown WSL")
    
    print("\n⚠️  Important Notes:")
    print("- Quotex integration requires web scraping approach")
    print("- Start with paper trading configuration")
    print("- Monitor bot through the web dashboard")
    
    return True

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--help":
        print("WSL Trading Bot Setup")
        print("Usage: python setup_wsl.py")
        print("\nThis script will:")
        print("1. Install WSL with Ubuntu")
        print("2. Setup Python environment")
        print("3. Install trading libraries")
        print("4. Configure TA-Lib")
        print("5. Copy bot files to WSL")
        sys.exit(0)
    
    try:
        success = setup_wsl()
        if success:
            print("\n🎉 Setup completed successfully!")
            input("Press Enter to exit...")
        else:
            print("\n❌ Setup failed. Please check the errors above.")
            input("Press Enter to exit...")
    except KeyboardInterrupt:
        print("\n\n⏹️  Setup cancelled by user.")
        input("Press Enter to exit...")