import os
import time
import json
import logging
import pandas as pd
import numpy as np
import talib
import ccxt
import requests
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import asyncio
import websockets
from dataclasses import dataclass
from enum import Enum

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('trading_bot.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class SignalType(Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"

class TradingStrategy(Enum):
    MA_CROSSOVER = "MA_CROSSOVER"
    RSI_OVERSOLD = "RSI_OVERSOLD"
    BOLLINGER_BREAKOUT = "BOLLINGER_BREAKOUT"
    MEAN_REVERSION = "MEAN_REVERSION"
    SCALPING = "SCALPING"

@dataclass
class TradingSignal:
    symbol: str
    signal_type: SignalType
    strategy: TradingStrategy
    confidence: float
    entry_price: float
    stop_loss: float
    take_profit: float
    timestamp: datetime
    reasoning: str

@dataclass
class MarketData:
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

class TechnicalIndicators:
    """Calculate various technical indicators for trading signals"""
    
    @staticmethod
    def ema(data: pd.Series, period: int) -> pd.Series:
        return talib.EMA(data.values, timeperiod=period)
    
    @staticmethod
    def rsi(data: pd.Series, period: int = 14) -> pd.Series:
        return talib.RSI(data.values, timeperiod=period)
    
    @staticmethod
    def bollinger_bands(data: pd.Series, period: int = 20, std_dev: float = 2) -> Tuple[pd.Series, pd.Series, pd.Series]:
        upper, middle, lower = talib.BBANDS(data.values, timeperiod=period, nbdevup=std_dev, nbdevdn=std_dev)
        return upper, middle, lower
    
    @staticmethod
    def sma(data: pd.Series, period: int) -> pd.Series:
        return talib.SMA(data.values, timeperiod=period)
    
    @staticmethod
    def volume_sma(data: pd.Series, period: int = 20) -> pd.Series:
        return talib.SMA(data.values, timeperiod=period)
    
    @staticmethod
    def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
        return talib.ATR(high.values, low.values, close.values, timeperiod=period)

class QuotexTradingBot:
    """Main trading bot class for Quotex stablecoin pairs"""
    
    def __init__(self, config_path: str = "config.json"):
        self.config = self.load_config(config_path)
        self.symbols = self.config["symbols"]
        self.timeframe = self.config["timeframe"]
        self.risk_per_trade = self.config["risk_per_trade"]
        self.running = False
        
        # Initialize exchange (Note: You'll need to implement Quotex API)
        self.exchange = self.initialize_exchange()
        
        # Data storage
        self.price_data = {symbol: [] for symbol in self.symbols}
        self.signals = []
        
        # Risk management
        self.max_position_size = self.config.get("max_position_size", 0.1)  # 10% max per trade
        self.daily_loss_limit = self.config.get("daily_loss_limit", 0.05)  # 5% daily loss limit
        
        logger.info("Trading bot initialized successfully")
    
    def load_config(self, config_path: str) -> Dict:
        """Load configuration from file"""
        default_config = {
            "symbols": ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "BNB/USDT"],
            "timeframe": "1m",
            "risk_per_trade": 0.02,  # 2% risk per trade
            "api_key": "your_api_key_here",
            "api_secret": "your_api_secret_here",
            "paper_trading": True,
            "strategies": {
                "ma_crossover": {"enabled": True, "ema_short": 9, "ema_long": 21},
                "ma_crossover_long": {"enabled": True, "ema_short": 50, "ema_long": 200},
                "rsi": {"enabled": True, "oversold": 30, "overbought": 70},
                "bollinger": {"enabled": True, "period": 20, "std_dev": 2},
                "mean_reversion": {"enabled": True, "threshold": 2.0},
                "scalping": {"enabled": True, "min_profit": 0.5}
            }
        }
        
        if os.path.exists(config_path):
            with open(config_path, 'r') as f:
                config = json.load(f)
                # Merge with defaults
                for key, value in default_config.items():
                    if key not in config:
                        config[key] = value
                return config
        else:
            with open(config_path, 'w') as f:
                json.dump(default_config, f, indent=4)
            return default_config
    
    def initialize_exchange(self):
        """Initialize exchange connection"""
        # Note: Quotex may not have a public API like Binance
        # You may need to use web scraping or a different approach
        try:
            # For now, using Binance as example - replace with Quotex implementation
            exchange = ccxt.binance({
                'apiKey': self.config.get("api_key", ""),
                'secret': self.config.get("api_secret", ""),
                'sandbox': self.config.get("paper_trading", True),
                'enableRateLimit': True,
            })
            return exchange
        except Exception as e:
            logger.error(f"Failed to initialize exchange: {e}")
            return None
    
    async def fetch_market_data(self, symbol: str, limit: int = 100) -> Optional[pd.DataFrame]:
        """Fetch recent market data for a symbol"""
        try:
            if self.exchange:
                ohlcv = self.exchange.fetch_ohlcv(symbol, self.timeframe, limit=limit)
                df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
                df.set_index('timestamp', inplace=True)
                return df
        except Exception as e:
            logger.error(f"Error fetching data for {symbol}: {e}")
        return None
    
    def calculate_ma_crossover_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate EMA crossover signals"""
        if len(df) < 200:
            return None
        
        strategies = self.config["strategies"]
        
        # 9/21 EMA Crossover
        if strategies["ma_crossover"]["enabled"]:
            ema_9 = TechnicalIndicators.ema(df['close'], strategies["ma_crossover"]["ema_short"])
            ema_21 = TechnicalIndicators.ema(df['close'], strategies["ma_crossover"]["ema_long"])
            
            current_ema_9 = ema_9.iloc[-1]
            current_ema_21 = ema_21.iloc[-1]
            prev_ema_9 = ema_9.iloc[-2]
            prev_ema_21 = ema_21.iloc[-2]
            
            # Golden Cross (Buy signal)
            if prev_ema_9 <= prev_ema_21 and current_ema_9 > current_ema_21:
                return self.create_signal(
                    symbol, SignalType.BUY, TradingStrategy.MA_CROSSOVER,
                    df['close'].iloc[-1], "Golden Cross: EMA 9 crossed above EMA 21"
                )
            
            # Death Cross (Sell signal)
            elif prev_ema_9 >= prev_ema_21 and current_ema_9 < current_ema_21:
                return self.create_signal(
                    symbol, SignalType.SELL, TradingStrategy.MA_CROSSOVER,
                    df['close'].iloc[-1], "Death Cross: EMA 9 crossed below EMA 21"
                )
        
        # 50/200 EMA Crossover (Long-term trend)
        if strategies["ma_crossover_long"]["enabled"]:
            ema_50 = TechnicalIndicators.ema(df['close'], strategies["ma_crossover_long"]["ema_short"])
            ema_200 = TechnicalIndicators.ema(df['close'], strategies["ma_crossover_long"]["ema_long"])
            
            current_ema_50 = ema_50.iloc[-1]
            current_ema_200 = ema_200.iloc[-1]
            prev_ema_50 = ema_50.iloc[-2]
            prev_ema_200 = ema_200.iloc[-2]
            
            # Long-term bullish
            if prev_ema_50 <= prev_ema_200 and current_ema_50 > current_ema_200:
                return self.create_signal(
                    symbol, SignalType.BUY, TradingStrategy.MA_CROSSOVER,
                    df['close'].iloc[-1], "Bullish Trend: EMA 50 crossed above EMA 200", confidence=0.8
                )
        
        return None
    
    def calculate_rsi_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate RSI-based signals"""
        if len(df) < 20:
            return None
        
        rsi_config = self.config["strategies"]["rsi"]
        if not rsi_config["enabled"]:
            return None
        
        rsi = TechnicalIndicators.rsi(df['close'])
        current_rsi = rsi.iloc[-1]
        
        # Volume confirmation
        current_volume = df['volume'].iloc[-1]
        avg_volume = TechnicalIndicators.volume_sma(df['volume']).iloc[-1]
        volume_confirmation = current_volume > avg_volume * 1.2
        
        # Oversold (Buy signal)
        if current_rsi < rsi_config["oversold"] and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.RSI_OVERSOLD,
                df['close'].iloc[-1], f"RSI Oversold: {current_rsi:.2f} with volume confirmation"
            )
        
        # Overbought (Sell signal)
        elif current_rsi > rsi_config["overbought"] and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.RSI_OVERSOLD,
                df['close'].iloc[-1], f"RSI Overbought: {current_rsi:.2f} with volume confirmation"
            )
        
        return None
    
    def calculate_bollinger_breakout_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate Bollinger Band breakout signals"""
        if len(df) < 25:
            return None
        
        bollinger_config = self.config["strategies"]["bollinger"]
        if not bollinger_config["enabled"]:
            return None
        
        upper, middle, lower = TechnicalIndicators.bollinger_bands(
            df['close'], bollinger_config["period"], bollinger_config["std_dev"]
        )
        
        current_price = df['close'].iloc[-1]
        current_upper = upper.iloc[-1]
        current_lower = lower.iloc[-1]
        prev_upper = upper.iloc[-2]
        prev_lower = lower.iloc[-2]
        
        # Volume confirmation
        current_volume = df['volume'].iloc[-1]
        avg_volume = TechnicalIndicators.volume_sma(df['volume']).iloc[-1]
        volume_confirmation = current_volume > avg_volume * 1.5
        
        # Upper band breakout (Buy signal)
        if df['close'].iloc[-2] <= prev_upper and current_price > current_upper and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.BOLLINGER_BREAKOUT,
                current_price, f"Upper Band Breakout with high volume"
            )
        
        # Lower band breakdown (Sell signal)
        elif df['close'].iloc[-2] >= prev_lower and current_price < current_lower and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.BOLLINGER_BREAKOUT,
                current_price, f"Lower Band Breakdown with high volume"
            )
        
        return None
    
    def calculate_mean_reversion_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate mean reversion signals"""
        if len(df) < 50:
            return None
        
        config = self.config["strategies"]["mean_reversion"]
        if not config["enabled"]:
            return None
        
        # Calculate mean and standard deviation
        mean_price = df['close'].rolling(window=20).mean().iloc[-1]
        std_price = df['close'].rolling(window=20).std().iloc[-1]
        current_price = df['close'].iloc[-1]
        
        # Z-score (how many standard deviations from mean)
        z_score = (current_price - mean_price) / std_price
        
        # Buy when price is significantly below mean
        if z_score < -config["threshold"]:
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.MEAN_REVERSION,
                current_price, f"Mean Reversion: Price {z_score:.2f} std below mean"
            )
        
        # Sell when price is significantly above mean
        elif z_score > config["threshold"]:
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.MEAN_REVERSION,
                current_price, f"Mean Reversion: Price {z_score:.2f} std above mean"
            )
        
        return None
    
    def calculate_scalping_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate short-term scalping signals"""
        if len(df) < 10:
            return None
        
        config = self.config["strategies"]["scalping"]
        if not config["enabled"]:
            return None
        
        # Quick momentum check
        price_change = (df['close'].iloc[-1] - df['close'].iloc[-3]) / df['close'].iloc[-3] * 100
        volume_spike = df['volume'].iloc[-1] > df['volume'].iloc[-5:].mean() * 2
        
        if abs(price_change) > config["min_profit"] and volume_spike:
            if price_change > 0:
                return self.create_signal(
                    symbol, SignalType.BUY, TradingStrategy.SCALPING,
                    df['close'].iloc[-1], f"Scalping: Quick upward momentum {price_change:.2f}%", confidence=0.6
                )
            else:
                return self.create_signal(
                    symbol, SignalType.SELL, TradingStrategy.SCALPING,
                    df['close'].iloc[-1], f"Scalping: Quick downward momentum {price_change:.2f}%", confidence=0.6
                )
        
        return None
    
    def create_signal(self, symbol: str, signal_type: SignalType, strategy: TradingStrategy, 
                     entry_price: float, reasoning: str, confidence: float = 0.7) -> TradingSignal:
        """Create a trading signal with risk management"""
        
        # Calculate ATR for stop loss and take profit
        df = self.price_data.get(symbol)
        if df and len(df) > 14:
            atr = TechnicalIndicators.atr(df['high'], df['low'], df['close']).iloc[-1]
            
            if signal_type == SignalType.BUY:
                stop_loss = entry_price - (atr * 2)  # 2x ATR stop loss
                take_profit = entry_price + (atr * 3)  # 3x ATR take profit
            else:
                stop_loss = entry_price + (atr * 2)
                take_profit = entry_price - (atr * 3)
        else:
            # Default risk/reward if no ATR available
            risk_amount = entry_price * self.risk_per_trade
            if signal_type == SignalType.BUY:
                stop_loss = entry_price - risk_amount
                take_profit = entry_price + (risk_amount * 1.5)
            else:
                stop_loss = entry_price + risk_amount
                take_profit = entry_price - (risk_amount * 1.5)
        
        return TradingSignal(
            symbol=symbol,
            signal_type=signal_type,
            strategy=strategy,
            confidence=confidence,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            timestamp=datetime.now(),
            reasoning=reasoning
        )
    
    def filter_signals(self, signals: List[TradingSignal]) -> List[TradingSignal]:
        """Filter signals based on market conditions and risk management"""
        filtered_signals = []
        
        for signal in signals:
            # Check confidence threshold
            if signal.confidence < 0.6:
                continue
            
            # Check for conflicting signals (same symbol with opposite direction)
            conflicting = [s for s in filtered_signals if s.symbol == signal.symbol and s.signal_type != signal.signal_type]
            if conflicting:
                # Keep the higher confidence signal
                if signal.confidence > conflicting[0].confidence:
                    filtered_signals.remove(conflicting[0])
                    filtered_signals.append(signal)
                continue
            
            # Check daily loss limit
            # This would need actual P&L tracking implementation
            filtered_signals.append(signal)
        
        return filtered_signals
    
    async def analyze_symbol(self, symbol: str) -> List[TradingSignal]:
        """Analyze a single symbol for trading signals"""
        signals = []
        
        try:
            df = await self.fetch_market_data(symbol, limit=200)
            if df is None or len(df) < 50:
                return signals
            
            # Store for ATR calculations
            self.price_data[symbol] = df
            
            # Generate signals from different strategies
            ma_signal = self.calculate_ma_crossover_signal(df, symbol)
            if ma_signal:
                signals.append(ma_signal)
            
            rsi_signal = self.calculate_rsi_signal(df, symbol)
            if rsi_signal:
                signals.append(rsi_signal)
            
            bollinger_signal = self.calculate_bollinger_breakout_signal(df, symbol)
            if bollinger_signal:
                signals.append(bollinger_signal)
            
            mean_reversion_signal = self.calculate_mean_reversion_signal(df, symbol)
            if mean_reversion_signal:
                signals.append(mean_reversion_signal)
            
            scalping_signal = self.calculate_scalping_signal(df, symbol)
            if scalping_signal:
                signals.append(scalping_signal)
            
        except Exception as e:
            logger.error(f"Error analyzing {symbol}: {e}")
        
        return signals
    
    async def run_analysis(self):
        """Run analysis on all symbols"""
        all_signals = []
        
        for symbol in self.symbols:
            signals = await self.analyze_symbol(symbol)
            all_signals.extend(signals)
            
            # Small delay to avoid rate limiting
            await asyncio.sleep(0.1)
        
        # Filter and rank signals
        filtered_signals = self.filter_signals(all_signals)
        
        # Sort by confidence
        filtered_signals.sort(key=lambda x: x.confidence, reverse=True)
        
        return filtered_signals
    
    def log_signals(self, signals: List[TradingSignal]):
        """Log trading signals"""
        if not signals:
            logger.info("No trading signals generated")
            return
        
        logger.info(f"Generated {len(signals)} trading signals:")
        for signal in signals:
            logger.info(f"  {signal.symbol} {signal.signal_type.value} | "
                       f"Strategy: {signal.strategy.value} | "
                       f"Confidence: {signal.confidence:.2f} | "
                       f"Entry: {signal.entry_price:.6f} | "
                       f"SL: {signal.stop_loss:.6f} | "
                       f"TP: {signal.take_profit:.6f} | "
                       f"Reason: {signal.reasoning}")
    
    async def start_trading(self):
        """Main trading loop"""
        logger.info("Starting trading bot...")
        self.running = True
        
        while self.running:
            try:
                # Run analysis
                signals = await self.run_analysis()
                
                # Log signals
                self.log_signals(signals)
                
                # Here you would implement actual order execution
                # For now, we'll just log the signals
                
                # Wait for next interval (1 minute)
                await asyncio.sleep(60)
                
            except KeyboardInterrupt:
                logger.info("Stopping trading bot...")
                self.running = False
            except Exception as e:
                logger.error(f"Error in trading loop: {e}")
                await asyncio.sleep(10)
    
    def stop_trading(self):
        """Stop the trading bot"""
        self.running = False

# Main execution
if __name__ == "__main__":
    bot = QuotexTradingBot()
    
    try:
        asyncio.run(bot.start_trading())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}")