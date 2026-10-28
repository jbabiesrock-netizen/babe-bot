# WSL Setup Guide for Windows Trading Bot Development

## Step 1: Install WSL
Open Command Prompt as Administrator and run:
```
wsl --install
```
This installs WSL2 and Ubuntu by default. Restart your computer when prompted.

## Step 2: Set Up Ubuntu
After restart, Ubuntu will open automatically. If not, open Command Prompt and run:
```
wsl
```
Follow the prompts to create your username and password.

## Step 3: Update Ubuntu
```
sudo apt update && sudo apt upgrade -y
```

## Step 4: Install Python and Trading Dependencies
```
sudo apt install python3 python3-pip git -y
pip3 install --upgrade pip
```

## Step 5: Install Trading Libraries
```
pip3 install pandas numpy ta-lib ccxt matplotlib plotly requests websocket-client python-binance python-dotenv schedule
```

## Step 6: Install TA-Lib (for technical indicators)
```
sudo apt install build-essential wget -y
cd ~
wget http://prdownloads.sourceforge.net/ta-lib/ta-lib-0.4.0-src.tar.gz
tar -xzf ta-lib-0.4.0-src.tar.gz
cd ta-lib/
./configure --prefix=/usr
make
sudo make install
cd ..
pip3 install ta-lib
```

## Step 7: Create Trading Directory
```
mkdir ~/trading_bot
cd ~/trading_bot
```

Your Windows C: drive will be accessible at /mnt/c/ in WSL.

## Step 8: Access Windows Files
To work with Windows files easily:
```
cd /mnt/c/Users/YourUsername/Desktop  # Replace YourUsername
```
Or create symbolic links for easier access.