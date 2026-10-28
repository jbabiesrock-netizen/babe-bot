# 🤖 Professional Stablecoin Trading Bot

A comprehensive trading bot for Quotex stablecoin pairs with advanced technical analysis, risk management, and real-time monitoring dashboard.

## 🎯 Features

### Trading Strategies
- **EMA Crossovers**: 9/21 and 50/200 exponential moving averages
- **RSI Signals**: Oversold/overbought detection with volume confirmation
- **Bollinger Band Breakouts**: Upper/lower band breakouts with volume spikes
- **Mean Reversion**: Trade price deviations from moving averages
- **Scalping**: Quick momentum trades with high volume

### Risk Management
- **Position Sizing**: Automated position size calculation (2% risk per trade)
- **Stop Loss/Take Profit**: ATR-based dynamic levels
- **Daily Loss Limits**: 5% maximum daily loss protection
- **Maximum Drawdown**: 20% account drawdown protection
- **Trade Frequency Limits**: Maximum 10 trades per hour

### Supported Pairs
- BTC/USDT
- ETH/USDT  
- SOL/USDT
- XRP/USDT
- BNB/USDT

### Timeframe
- **Primary**: 1-minute charts
- **Analysis**: Real-time with 200 candle history

## 🚀 Quick Start (Windows)

### Option 1: Automated WSL Setup (Recommended)

1. **Run the automated setup:**
   ```bash
   python setup_wsl.py
   ```

2. **Restart your computer** when prompted (WSL installation)

3. **Access WSL:**
   ```cmd
   wsl
   ```

4. **Navigate to bot directory:**
   ```bash
   cd ~/trading_bot
   ```

5. **Edit configuration:**
   ```bash
   nano config.json
   ```

6. **Start the bot:**
   ```bash
   python3 main_trading_bot.py
   ```

### Option 2: Manual WSL Setup

1. **Install WSL:**
   ```cmd
   wsl --install
   ```

2. **Update Ubuntu:**
   ```bash
   sudo apt update && sudo apt upgrade -y
   ```

3. **Install Python and tools:**
   ```bash
   sudo apt install python3 python3-pip git curl wget build-essential -y
   ```

4. **Install TA-Lib:**
   ```bash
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

5. **Install trading libraries:**
   ```bash
   pip3 install -r requirements.txt
   ```

## ⚙️ Configuration

Edit `config.json` to customize your trading parameters:

```json
{
    "symbols": ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "BNB/USDT"],
    "timeframe": "1m",
    "risk_per_trade": 0.02,
    "paper_trading": true,
    "strategies": {
        "ma_crossover": {
            "enabled": true,
            "ema_short": 9,
            "ema_long": 21
        },
        "rsi": {
            "enabled": true,
            "oversold": 30,
            "overbought": 70
        }
    }
}
```

### Key Settings

- **risk_per_trade**: Percentage of capital to risk per trade (0.02 = 2%)
- **paper_trading**: Set to `true` for simulation mode
- **max_open_positions**: Maximum concurrent trades
- **daily_loss_limit**: Maximum daily loss percentage

## 📊 Dashboard

Start the real-time monitoring dashboard:

```bash
python3 dashboard.py
```

Access at: `http://localhost:8050`

### Dashboard Features
- **Live Performance Metrics**: Balance, P&L, win rate
- **Active Signals**: Latest buy/sell signals with confidence levels
- **Price Charts**: Interactive candlestick charts with indicators
- **Position Monitoring**: Real-time position status

## 🧠 Strategy Details

### EMA Crossover Strategy
- **Golden Cross**: EMA 9 crosses above EMA 21 (BUY signal)
- **Death Cross**: EMA 9 crosses below EMA 21 (SELL signal)
- **Long-term Trend**: 50/200 EMA crossovers for major trend changes

### RSI Strategy
- **Oversold**: RSI < 30 with volume confirmation (BUY)
- **Overbought**: RSI > 70 with volume confirmation (SELL)
- **Volume Filter**: Minimum 1.2x average volume requirement

### Bollinger Band Strategy
- **Upper Breakout**: Price closes above upper band with high volume (BUY)
- **Lower Breakdown**: Price closes below lower band with high volume (SELL)
- **Volume Confirmation**: Minimum 1.5x average volume

### Mean Reversion Strategy
- **Oversold**: Price > 2 standard deviations below mean (BUY)
- **Overbought**: Price > 2 standard deviations above mean (SELL)

### Scalping Strategy
- **Quick Momentum**: >0.5% price change in 3 candles with volume spike
- **Volume Multiplier**: 2x average volume requirement

## ⚠️ Risk Management

### Built-in Protections
1. **Position Sizing**: Automatic calculation based on 2% risk
2. **Stop Loss**: 2x ATR below entry price
3. **Take Profit**: 3x ATR above entry price
4. **Daily Loss Limit**: Stop trading at 5% daily loss
5. **Maximum Drawdown**: Emergency stop at 20% drawdown
6. **Position Limits**: Maximum 3 open positions
7. **Trade Frequency**: Maximum 10 trades per hour

### Safety Features
- Paper trading mode for testing
- Emergency stop functionality
- Real-time P&L monitoring
- Automatic position closure on stop loss/take profit

## 🔧 Quotex Integration

**Important**: Quotex doesn't have an official public API. The bot includes:

1. **Web Scraping Module**: Selenium-based automation
2. **Alternative Data Sources**: Binance/Yahoo Finance fallbacks
3. **Manual Trading Mode**: Generate signals for manual execution

### Setup Quotex Integration

1. **Install Chrome Driver:**
   ```bash
   sudo apt install chromium-chromedriver -y
   ```

2. **Update config with credentials:**
   ```json
   {
       "quotex_username": "your_username",
       "quotex_password": "your_password"
   }
   ```

3. **Test integration:**
   ```bash
   python3 quotex_integration.py
   ```

## 📈 Performance Monitoring

### Key Metrics
- **Win Rate**: Percentage of profitable trades
- **Profit Factor**: Total profit / Total loss
- **Maximum Drawdown**: Largest peak-to-trough decline
- **Sharpe Ratio**: Risk-adjusted returns
- **Average Trade**: P&L per trade

### Logging
All trades and signals are logged to:
- `trading_bot.log`: Detailed trading log
- Dashboard: Real-time visualization
- Console output: Live updates

## 🛠️ Advanced Usage

### Custom Strategy Development
```python
def custom_strategy_signal(df, symbol):
    # Your custom logic here
    if your_condition:
        return TradingSignal(
            symbol=symbol,
            signal_type=SignalType.BUY,
            strategy=TradingStrategy.CUSTOM,
            confidence=0.8,
            entry_price=current_price,
            reasoning="Custom signal triggered"
        )
    return None
```

### Backtesting
Use historical data to test strategies:
```python
# Load historical data
historical_data = pd.read_csv('BTC_USDT_historical.csv')

# Backtest strategy
backtest_results = backtest_strategy(historical_data, strategy_function)
```

### API Integration
Connect to external services:
```python
# Telegram notifications
if telegram_enabled:
    send_telegram_signal(signal)

# Email alerts
if email_enabled:
    send_email_alert(signal)
```

## 🔒 Security Best Practices

1. **API Keys**: Never share your API keys
2. **Paper Trading**: Always test with paper trading first
3. **Risk Limits**: Set appropriate risk per trade (1-2%)
4. **Monitoring**: Regularly monitor bot performance
5. **Backup**: Backup configuration and log files

## 📞 Support & Troubleshooting

### Common Issues

**Q: TA-Lib installation fails**
```bash
# Alternative installation
sudo apt install python3-ta-lib -y
```

**Q: Quotex connection issues**
- Check internet connection
- Verify login credentials
- Ensure Chrome driver is installed

**Q: Dashboard not loading**
```bash
# Install Flask dependencies
pip3 install flask flask-cors
```

**Q: High memory usage**
- Reduce timeframe analysis window
- Limit number of active symbols
- Clear log files regularly

### Performance Optimization

1. **Reduce symbol count** for better performance
2. **Increase timeframe** for fewer calculations
3. **Use SSD storage** for faster data access
4. **Monitor CPU usage** and adjust accordingly

## 📚 Learning Resources

- **Technical Analysis**: [Investopedia TA Guide](https://www.investopedia.com/articles/technical/)
- **Risk Management**: [Position Sizing Calculator](https://www.babypips.com/tools/position-size-calculator)
- **Python Trading**: [QuantStart Trading Guides](https://www.quantstart.com/articles/)

## 📄 License & Disclaimer

**⚠️ IMPORTANT DISCLAIMER**: This software is for educational and research purposes only. Trading cryptocurrencies involves substantial risk of loss. Use at your own risk. Always start with paper trading and never invest more than you can afford to lose.

- Start with paper trading mode
- Monitor closely before using real funds
- Understand all strategies before deployment
- Keep risk per trade low (1-2%)

## 🔄 Updates & Maintenance

- **Regular Updates**: Check for strategy improvements
- **Log Rotation**: Clean up old log files weekly
- **Performance Review**: Monthly strategy performance analysis
- **Security Updates**: Keep dependencies updated

---

**Happy Trading! 🚀**

Remember: The goal is consistent, profitable trading with proper risk management. Start small, test thoroughly, and scale gradually.