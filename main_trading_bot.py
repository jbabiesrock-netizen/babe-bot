import os
from dotenv import load_dotenv
from notifier import send_alert, format_position_alert

load_dotenv()


def apply_env_overrides(config: dict) -> dict:
    """Let .env values override config.json. Defaults to paper mode."""
    paper = os.getenv("PAPER_TRADING", "true").strip().lower()
    config["paper_trading"] = paper not in ("0", "false", "no")
    return config
import time
import json
import logging
import pandas as pd
import numpy as np
import talib
import ccxt
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import asyncio
from dataclasses import dataclass
from enum import Enum
from risk_management import RiskManager
from candlestick_patterns import (
    detect_dragonfly_doji,
    get_completed_candles,
    timeframe_to_timedelta,
)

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
    RSI_OVERBOUGHT = "RSI_OVERBOUGHT"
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
    """Calculate technical indicators while preserving the input index."""

    @staticmethod
    def _series(values, index: pd.Index) -> pd.Series:
        return pd.Series(values, index=index)

    @staticmethod
    def ema(data: pd.Series, period: int) -> pd.Series:
        return TechnicalIndicators._series(
            talib.EMA(data.to_numpy(dtype=float), timeperiod=period), data.index
        )

    @staticmethod
    def rsi(data: pd.Series, period: int = 14) -> pd.Series:
        return TechnicalIndicators._series(
            talib.RSI(data.to_numpy(dtype=float), timeperiod=period), data.index
        )

    @staticmethod
    def bollinger_bands(
        data: pd.Series, period: int = 20, std_dev: float = 2
    ) -> Tuple[pd.Series, pd.Series, pd.Series]:
        upper, middle, lower = talib.BBANDS(
            data.to_numpy(dtype=float),
            timeperiod=period,
            nbdevup=std_dev,
            nbdevdn=std_dev,
        )
        return (
            TechnicalIndicators._series(upper, data.index),
            TechnicalIndicators._series(middle, data.index),
            TechnicalIndicators._series(lower, data.index),
        )

    @staticmethod
    def sma(data: pd.Series, period: int) -> pd.Series:
        return TechnicalIndicators._series(
            talib.SMA(data.to_numpy(dtype=float), timeperiod=period), data.index
        )

    @staticmethod
    def volume_sma(data: pd.Series, period: int = 20) -> pd.Series:
        return TechnicalIndicators._series(
            talib.SMA(data.to_numpy(dtype=float), timeperiod=period), data.index
        )

    @staticmethod
    def atr(
        high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
    ) -> pd.Series:
        values = talib.ATR(
            high.to_numpy(dtype=float),
            low.to_numpy(dtype=float),
            close.to_numpy(dtype=float),
            timeperiod=period,
        )
        return TechnicalIndicators._series(values, close.index)


class ZenitramBot:
    """Paper-trading bot: market data in, signals out, simulated trades."""

    def __init__(self, config_path: str = "config.json"):
        self.config = self.load_config(config_path)
        self.symbols = self.config["symbols"]
        self.timeframe = self.config["timeframe"]
        # Signals come from self.timeframe candles. Open positions are watched
        # on finer candles so stops and targets react within minutes.
        self.monitor_timeframe = self.config.get("monitor_timeframe", self.timeframe)
        timeframe_to_timedelta(self.timeframe)          # fail early if invalid
        timeframe_to_timedelta(self.monitor_timeframe)
        self.stop_atr_multiplier = float(self.config.get("stop_atr_multiplier", 2.0))
        self.target_atr_multiplier = float(self.config.get("target_atr_multiplier", 3.0))
        if not (np.isfinite(self.stop_atr_multiplier) and self.stop_atr_multiplier > 0
                and np.isfinite(self.target_atr_multiplier) and self.target_atr_multiplier > 0):
            raise ValueError("ATR multipliers must be positive numbers")
        self.risk_per_trade = self.config["risk_per_trade"]
        self.running = False

        # Public market data only (paper trading)
        self.exchange = self.initialize_exchange()

        # Catch candle sizes the exchange cannot serve (Coinbase has no 4h).
        supported = getattr(self.exchange, "timeframes", None)
        if isinstance(supported, dict) and supported:
            for name in {self.timeframe, self.monitor_timeframe}:
                if name not in supported:
                    raise ValueError(
                        f"Timeframe {name!r} is not available on this exchange. "
                        f"Choose one of: {', '.join(supported)}"
                    )

        # Data storage
        self.price_data = {symbol: [] for symbol in self.symbols}
        self.monitor_data = {}
        # Newest signal already acted on per symbol, so a stopped-out trade
        # does not re-enter on the same candle's signal.
        self._last_entry_signal = {}
        self.signals = []
        # Candlestick observations are informational, not trade signals.
        self.pattern_observations = []
        self.last_observed_candles = {}

        # Risk management
        self.max_position_size = self.config.get("max_position_size", 0.1)  # 10% max per trade
        self.daily_loss_limit = self.config.get("daily_loss_limit", 0.05)  # 5% daily loss limit

        # Simulated trading costs (fractions of trade value).
        self.fee_rate = float(self.config.get("paper_fee_rate", 0.001))
        self.maker_fee_rate = float(
            self.config.get("paper_maker_fee_rate", self.fee_rate)
        )
        self.slippage_rate = float(self.config.get("paper_slippage_rate", 0.0003))

        self.risk_manager = RiskManager(
            fee_rate=self.fee_rate,
            maker_fee_rate=self.maker_fee_rate,
            slippage_rate=self.slippage_rate,
            initial_balance=self.config.get("initial_balance", 10000),
            max_risk_per_trade=self.risk_per_trade,
            max_daily_loss=self.daily_loss_limit,
            max_open_positions=self.config.get("risk_management",
{}).get("max_open_positions", 3),
            max_trades_per_hour=self.config.get("risk_management",
{}).get("max_trades_per_hour", 10),
            trade_history_file=os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "trade_history.csv"
            ),
            risk_state_file=os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "risk_state.json"
            )
        )

        logger.info(
            "Trading bot initialized: signals on %s candles, positions watched on %s candles",
            self.timeframe, self.monitor_timeframe,
        )

    def load_config(self, config_path: str) -> Dict:
        """Load configuration from file"""
        default_config = {
            "symbols": ["BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD"],
            "timeframe": "6h",
            "monitor_timeframe": "1m",
            "stop_atr_multiplier": 2.0,
            "target_atr_multiplier": 3.0,
            "paper_max_signal_age_seconds": 300,
            "paper_max_entry_deviation_fraction": 0.003,
            "risk_per_trade": 0.02,  # 2% risk per trade
            "paper_trading": True,
            "paper_fee_rate": 0.001,
            "paper_maker_fee_rate": 0.001,
            "paper_slippage_rate": 0.0003,
            "paper_allow_shorts": True,
            "min_confidence": 0.6,
            "min_reward_to_cost_ratio": 2.0,
            "strategies": {
                "ma_crossover": {"enabled": True, "ema_short": 9, "ema_long": 21},
                "ma_crossover_long": {"enabled": True, "ema_short": 50, "ema_long": 200},
                "rsi": {"enabled": True, "oversold": 30, "overbought": 70, "period": 14},
                "bollinger": {"enabled": True, "period": 20, "std_dev": 2},
                "mean_reversion": {"enabled": True, "threshold": 2.0},
                "scalping": {"enabled": False, "min_profit": 0.5}
            }
        }

        if os.path.exists(config_path):
            with open(config_path, 'r') as f:
                config = json.load(f)
                # Merge with defaults
                for key, value in default_config.items():
                    if key not in config:
                        config[key] = value
                return apply_env_overrides(config)
        else:
            with open(config_path, 'w') as f:
                json.dump(default_config, f, indent=4)
            return default_config

    def initialize_exchange(self):
        """Initialize public market-data access for paper trading by default."""
        try:
            if self.config.get("paper_trading", True):
                # Public market data only: do not load API credentials.
                return ccxt.coinbase({
                    "enableRateLimit": True,
                })

            # Live mode is intentionally blocked until a separate,
            # explicitly reviewed live-trading adapter is implemented.
            raise RuntimeError(
                "Live trading is not implemented. Keep paper_trading enabled."
            )
        except Exception as e:
            logger.error(f"Failed to initialize exchange: {e}")
            raise

    async def fetch_market_data(self, symbol: str, limit: int = 100,
                                timeframe: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Fetch recent market data for a symbol"""
        try:
            if self.exchange:
                ohlcv = self.exchange.fetch_ohlcv(
                    symbol, timeframe or self.timeframe, limit=limit
                )
                df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
                df.set_index('timestamp', inplace=True)
                return df
        except Exception as e:
            logger.error(f"Error fetching data for {symbol}: {e}")
        return None

    def calculate_ma_crossover_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate EMA crossover signals"""
        strategies = self.config["strategies"]

        # Require enough candles for the enabled EMA strategies.
        required_periods = []
        for strategy_name in ("ma_crossover", "ma_crossover_long"):
            strategy_config = strategies[strategy_name]
            if strategy_config["enabled"]:
                required_periods.append(
                    max(
                        strategy_config["ema_short"],
                        strategy_config["ema_long"],
                    )
                )

        if not required_periods or len(df) < max(required_periods):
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

            # A cross that agrees with the bigger trend (price vs EMA 50) is
            # more convincing than one against it.
            trend_ema = TechnicalIndicators.ema(df['close'], 50).iloc[-1]
            last_close = df['close'].iloc[-1]

            # Golden Cross (Buy signal)
            if prev_ema_9 <= prev_ema_21 and current_ema_9 > current_ema_21:
                with_trend = bool(pd.notna(trend_ema) and last_close > trend_ema)
                return self.create_signal(
                    symbol, SignalType.BUY, TradingStrategy.MA_CROSSOVER,
                    last_close, "Golden Cross: EMA 9 crossed above EMA 21"
                    + (" (with trend)" if with_trend else " (against trend)"),
                    confidence=self.strength_confidence(0.6 if with_trend else 0.1),
                )

            # Death Cross (Sell signal)
            elif prev_ema_9 >= prev_ema_21 and current_ema_9 < current_ema_21:
                with_trend = bool(pd.notna(trend_ema) and last_close < trend_ema)
                return self.create_signal(
                    symbol, SignalType.SELL, TradingStrategy.MA_CROSSOVER,
                    last_close, "Death Cross: EMA 9 crossed below EMA 21"
                    + (" (with trend)" if with_trend else " (against trend)"),
                    confidence=self.strength_confidence(0.6 if with_trend else 0.1),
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
        rsi_config = self.config["strategies"]["rsi"]
        if not rsi_config["enabled"]:
            return None

        period = int(rsi_config.get("period", 14))
        if period < 2 or len(df) < max(20, period * 2):
            return None

        rsi = TechnicalIndicators.rsi(df['close'], period)
        current_rsi = rsi.iloc[-1]
        if pd.isna(current_rsi):
            return None

        # Volume confirmation
        current_volume = df['volume'].iloc[-1]
        avg_volume = TechnicalIndicators.volume_sma(df['volume']).iloc[-1]
        volume_confirmation = current_volume > avg_volume * 1.2

        # Oversold (Buy signal)
        if current_rsi < rsi_config["oversold"] and volume_confirmation:
            depth = (rsi_config["oversold"] - current_rsi) / rsi_config["oversold"]
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.RSI_OVERSOLD,
                df['close'].iloc[-1], f"RSI Oversold: {current_rsi:.2f} with volume confirmation",
                confidence=self.strength_confidence(depth / 0.5),
            )

        # Overbought (Sell signal)
        elif current_rsi > rsi_config["overbought"] and volume_confirmation:
            room = 100 - rsi_config["overbought"]
            depth = (current_rsi - rsi_config["overbought"]) / room
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.RSI_OVERBOUGHT,
                df['close'].iloc[-1], f"RSI Overbought: {current_rsi:.2f} with volume confirmation",
                confidence=self.strength_confidence(depth / 0.5),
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
        volume_ratio = current_volume / avg_volume if avg_volume > 0 else 0.0
        breakout_confidence = self.strength_confidence((volume_ratio - 1.5) / 1.5)

        # Upper band breakout (Buy signal)
        if df['close'].iloc[-2] <= prev_upper and current_price > current_upper and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.BOLLINGER_BREAKOUT,
                current_price, f"Upper Band Breakout with high volume",
                confidence=breakout_confidence,
            )

        # Lower band breakdown (Sell signal)
        elif df['close'].iloc[-2] >= prev_lower and current_price < current_lower and volume_confirmation:
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.BOLLINGER_BREAKOUT,
                current_price, f"Lower Band Breakdown with high volume",
                confidence=breakout_confidence,
            )

        return None

    def calculate_mean_reversion_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate mean reversion signals"""

        if len(df) < 50:
            return None

        config = self.config["strategies"]["mean_reversion"]

        if not config["enabled"]:
            return None

        # Use the configured lookback period.
        lookback_period = int(config.get("lookback_period", 20))

        if lookback_period < 2 or len(df) < lookback_period:
            return None

        # Calculate mean and standard deviation.
        mean_price = df['close'].rolling(window=lookback_period).mean().iloc[-1]
        std_price = df['close'].rolling(window=lookback_period).std().iloc[-1]
        current_price = df['close'].iloc[-1]

        # Avoid invalid calculations when price variation is zero or unusable.
        if (
            not np.isfinite(mean_price)
            or not np.isfinite(std_price)
            or not np.isfinite(current_price)
            or std_price <= 0
        ):
            return None

        # Z-score (how many standard deviations from mean)
        z_score = (current_price - mean_price) / std_price

        threshold = config["threshold"]
        stretch = (abs(z_score) - threshold) / threshold

        # Buy when price is significantly below mean.
        if z_score < -threshold:
            return self.create_signal(
                symbol, SignalType.BUY, TradingStrategy.MEAN_REVERSION,
                current_price, f"Mean Reversion: Price {z_score:.2f} std below mean",
                confidence=self.strength_confidence(stretch / 0.5),
            )

        # Sell when price is significantly above mean.
        elif z_score > threshold:
            return self.create_signal(
                symbol, SignalType.SELL, TradingStrategy.MEAN_REVERSION,
                current_price, f"Mean Reversion: Price {z_score:.2f} std above mean",
                confidence=self.strength_confidence(stretch / 0.5),
            )

        return None

    def calculate_scalping_signal(self, df: pd.DataFrame, symbol: str) -> Optional[TradingSignal]:
        """Calculate short-term scalping signals"""
        if len(df) < 10:
            return None

        config = self.config["strategies"]["scalping"]
        if not config["enabled"]:
            return None

        # Validate prices before calculating momentum.
        reference_price = float(df["close"].iloc[-3])
        latest_price = float(df["close"].iloc[-1])

        if not np.isfinite(reference_price) or not np.isfinite(latest_price):
            return None

        if reference_price <= 0 or latest_price <= 0:
            return None

        # Quick momentum check
        price_change = (latest_price - reference_price) / reference_price * 100

        # Validate recent volume data before checking for a spike.
        recent_volume = df["volume"].iloc[-5:].astype(float)

        if not np.isfinite(recent_volume.to_numpy()).all():
            return None

        if (recent_volume < 0).any():
            return None

        volume_multiplier = float(config.get("volume_multiplier", 2.0))

        if not np.isfinite(volume_multiplier) or volume_multiplier <= 0:
            return None

        volume_spike = recent_volume.iloc[-1] > recent_volume.mean() * volume_multiplier

        if abs(price_change) > config["min_profit"] and volume_spike:
            if price_change > 0:
                return self.create_signal(
                    symbol, SignalType.BUY, TradingStrategy.SCALPING,
                    df['close'].iloc[-1], f"Scalping: Quick upward momentum {price_change:.2f}%",
                    confidence=self.strength_confidence(
                        (abs(price_change) - config["min_profit"]) / config["min_profit"]
                    ),
                )
            else:
                return self.create_signal(
                    symbol, SignalType.SELL, TradingStrategy.SCALPING,
                    df['close'].iloc[-1], f"Scalping: Quick downward momentum {price_change:.2f}%",
                    confidence=self.strength_confidence(
                        (abs(price_change) - config["min_profit"]) / config["min_profit"]
                    ),
                )

        return None

    @staticmethod
    def strength_confidence(strength: float) -> float:
        """Map signal strength (0 = just triggered, 1 = very strong) to a
        confidence between 0.55 and 0.90."""
        strength = min(1.0, max(0.0, float(strength)))
        return round(0.55 + 0.35 * strength, 3)

    def create_signal(
        self,
        symbol: str,
        signal_type: SignalType,
        strategy: TradingStrategy,
        entry_price: float,
        reasoning: str,
        confidence: float = 0.7
    ) -> Optional[TradingSignal]:
        """Create a trading signal with validated risk levels."""

        # Only BUY and SELL signals are supported.
        if signal_type not in (SignalType.BUY, SignalType.SELL):
            return None

        try:
            entry_price = float(entry_price)
            confidence = float(confidence)
        except (TypeError, ValueError):
            return None

        if not np.isfinite(entry_price) or entry_price <= 0:
            return None

        if not np.isfinite(confidence) or not 0 <= confidence <= 1:
            return None

        # Try ATR-based stop loss and take profit.
        atr = float("nan")
        df = self.price_data.get(symbol)

        if isinstance(df, pd.DataFrame) and len(df) > 14:
            atr_value = TechnicalIndicators.atr(
                df["high"], df["low"], df["close"]
            ).iloc[-1]

            if pd.notna(atr_value):
                atr = float(atr_value)

        if np.isfinite(atr) and atr > 0:
            risk_amount = atr * self.stop_atr_multiplier
            reward_amount = atr * self.target_atr_multiplier
        else:
            # Fall back to the configured percentage risk.
            risk_amount = entry_price * self.risk_per_trade
            reward_amount = risk_amount * 1.5

        if signal_type == SignalType.BUY:
            stop_loss = entry_price - risk_amount
            take_profit = entry_price + reward_amount
        else:
            stop_loss = entry_price + risk_amount
            take_profit = entry_price - reward_amount

        # Reject invalid or incorrectly positioned risk levels.
        if not all(np.isfinite(value) and value > 0 for value in (
            stop_loss, take_profit
        )):
            return None

        if signal_type == SignalType.BUY:
            if not stop_loss < entry_price < take_profit:
                return None
        else:
            if not take_profit < entry_price < stop_loss:
                return None

        return TradingSignal(
            symbol=symbol,
            signal_type=signal_type,
            strategy=strategy,
            confidence=confidence,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            timestamp=self._paper_now().to_pydatetime(),
            reasoning=reasoning
        )


    def round_trip_cost_fraction(self) -> float:
        """Worst-case cost of one trade as a fraction of its value: taker
        fees both ways plus slippage on a market entry and a stop exit."""
        return 2 * self.fee_rate + 2 * self.slippage_rate

    def filter_signals(self, signals: List[TradingSignal]) -> List[TradingSignal]:
        """Keep signals that pass confidence, cost and risk checks, then merge
        same-direction duplicates and resolve opposing ones."""
        min_confidence = float(self.config.get("min_confidence", 0.6))
        allow_shorts = bool(self.config.get("paper_allow_shorts", True))
        min_ratio = float(self.config.get("min_reward_to_cost_ratio", 0) or 0)
        cost = self.round_trip_cost_fraction()

        filtered_signals = []

        for signal in signals:
            if signal.signal_type == SignalType.HOLD:
                continue

            if signal.confidence < min_confidence:
                continue

            if signal.signal_type == SignalType.SELL and not allow_shorts:
                logger.info(
                    "Skipped SELL signal for %s: shorting is turned off",
                    signal.symbol,
                )
                continue

            # Skip trades whose target barely covers the cost of making them.
            if min_ratio > 0 and cost > 0 and signal.entry_price > 0:
                reward = abs(signal.take_profit - signal.entry_price) / signal.entry_price
                if reward / cost < min_ratio:
                    logger.info(
                        "Skipped %s signal for %s: target is only %.1fx the "
                        "trading cost (need %.1fx)",
                        signal.signal_type.value, signal.symbol,
                        reward / cost, min_ratio,
                    )
                    continue

            # Check risk eligibility before changing existing filtered signals.
            side = (
                "buy"
                if signal.signal_type == SignalType.BUY
                else "sell"
            )

            allowed, reason = self.risk_manager.can_open_position(
                signal.symbol,
                side,
            )

            if not allowed:
                logger.info(
                    "Risk manager rejected %s signal for %s: %s",
                    signal.signal_type.value,
                    signal.symbol,
                    reason,
                )
                continue

            # Resolve opposing signals only after the new signal is approved.
            conflicting = [
                existing for existing in filtered_signals
                if existing.symbol == signal.symbol
                and existing.signal_type != signal.signal_type
            ]

            if conflicting:
                strongest_conflict = max(
                    conflicting,
                    key=lambda existing: existing.confidence,
                )

                if signal.confidence < strongest_conflict.confidence:
                    continue

                filtered_signals = [
                    existing for existing in filtered_signals
                    if existing not in conflicting
                ]

                if signal.confidence == strongest_conflict.confidence:
                    # Equally strong opposite views: trade neither.
                    logger.info(
                        "Dropped conflicting %s signals for %s: equal confidence",
                        signal.signal_type.value, signal.symbol,
                    )
                    continue

            # Same symbol and direction from another strategy: merge into one
            # signal, keeping the stronger one and adding a bonus for agreement.
            duplicate_at = next(
                (
                    position for position, existing in enumerate(filtered_signals)
                    if existing.symbol == signal.symbol
                    and existing.signal_type == signal.signal_type
                ),
                None,
            )
            if duplicate_at is not None:
                existing = filtered_signals[duplicate_at]
                winner, other = (
                    (signal, existing)
                    if signal.confidence > existing.confidence
                    else (existing, signal)
                )
                winner.confidence = min(0.95, round(winner.confidence + 0.05, 3))
                winner.reasoning += f" | Also signalled by {other.strategy.value}"
                filtered_signals[duplicate_at] = winner
                continue

            filtered_signals.append(signal)

        return filtered_signals

    def observe_candlestick_patterns(self, symbol: str, df: pd.DataFrame) -> List[dict]:
        """Record patterns from completed candles without creating trade signals."""
        observations = []

        try:
            completed = get_completed_candles(df, self.timeframe).sort_index()

            for candle_timestamp, candle in completed.iterrows():
                previous_timestamp = self.last_observed_candles.get(symbol)

                if previous_timestamp is not None and candle_timestamp <= previous_timestamp:
                    continue

                # Mark this candle as examined, even if no pattern is detected.
                self.last_observed_candles[symbol] = candle_timestamp

                pattern = detect_dragonfly_doji(candle)

                if pattern is None:
                    continue

                record = {
                    "symbol": symbol,
                    "pattern": pattern.pattern,
                    "direction": pattern.direction,
                    "timestamp": pattern.timestamp or str(candle_timestamp),
                    "explanation": pattern.explanation,
                }

                observations.append(record)
                self.pattern_observations.append(record)

                logger.info(
                    "Observed %s on %s at %s",
                    pattern.pattern,
                    symbol,
                    candle_timestamp,
                )

            # Keep recent observations bounded in memory.
            self.pattern_observations = self.pattern_observations[-500:]

        except Exception as e:
            logger.error("Error observing candlestick patterns for %s: %s", symbol, e)

        return observations

    async def analyze_symbol(self, symbol: str) -> List[TradingSignal]:
        """Analyze a symbol using completed candles only."""
        signals = []

        # Do not reuse a previous refresh's data for paper execution.
        self.price_data[symbol] = pd.DataFrame()

        try:
            # Fetch extra candles to retain sufficient completed history.
            raw_df = await self.fetch_market_data(symbol, limit=202)

            if raw_df is None or len(raw_df) < 50:
                return signals

            # Preserve raw market data for paper execution and ATR.
            self.price_data[symbol] = raw_df

            # Record candlestick observations separately.
            self.observe_candlestick_patterns(symbol, raw_df)

            # Strategies must only receive fully completed candles.
            now = self._paper_now()
            signal_df = get_completed_candles(
                raw_df,
                self.timeframe,
                now=now,
            )

            if signal_df.empty:
                logger.info("No completed candles available for %s", symbol)
                return signals

            # Signal timestamp = close time of the latest completed candle.
            candle_timestamp = pd.Timestamp(signal_df.index[-1])

            if candle_timestamp.tzinfo is None:
                candle_timestamp = candle_timestamp.tz_localize("UTC")
            else:
                candle_timestamp = candle_timestamp.tz_convert("UTC")

            signal_timestamp = (
                candle_timestamp + pd.Timedelta(self.timeframe)
            ).to_pydatetime()

            # Generate strategy signals from completed candles.
            strategies = [
                self.calculate_ma_crossover_signal,
                self.calculate_rsi_signal,
                self.calculate_bollinger_breakout_signal,
                self.calculate_mean_reversion_signal,
                self.calculate_scalping_signal,
            ]

            for strategy in strategies:
                signal = strategy(signal_df, symbol)

                if signal:
                    signal.timestamp = signal_timestamp
                    signals.append(signal)

        except Exception as e:
            logger.error(f"Error analyzing {symbol}: {e}")

        return signals
    async def refresh_monitor_data(self):
        """Load the fine-grained candles used to watch prices and positions."""
        if self.monitor_timeframe == self.timeframe:
            self.monitor_data = self.price_data
            return

        monitor = {}
        for symbol in self.symbols:
            df = await self.fetch_market_data(
                symbol, limit=300, timeframe=self.monitor_timeframe
            )
            monitor[symbol] = df if df is not None else pd.DataFrame()
            await asyncio.sleep(0.1)
        self.monitor_data = monitor

    def _execution_feed(self):
        """Candles used for current prices and stop/target checks."""
        if self.monitor_timeframe == self.timeframe:
            return self.price_data
        return self.monitor_data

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
    def _paper_now(self):
        """Return the execution clock in UTC; replaceable in tests."""
        return pd.Timestamp.now(tz="UTC")

    def execute_paper_signals(self, signals: List[TradingSignal]):
        """Execute approved signals in the local paper-trading simulator."""

        # Never execute through this method unless paper mode is enabled.
        if not self.config.get("paper_trading", True):
            logger.error("Paper execution blocked: paper_trading is disabled.")
            return

        # Accept only valid prices with usable, recent candle timestamps.
        current_prices = {}
        now = self._paper_now()

        try:
            max_age_seconds = float(
                self.config.get("paper_max_price_age_seconds", 180)
            )
            if not np.isfinite(max_age_seconds) or max_age_seconds <= 0:
                raise ValueError("Price age limit must be finite and positive")
        except (TypeError, ValueError):
            logger.error("Paper execution blocked: invalid price age limit.")
            return

        feed = self._execution_feed()
        # A candle's timestamp is its open time, so allow for its length.
        max_age_seconds += max(
            0.0, timeframe_to_timedelta(self.monitor_timeframe).total_seconds() - 60
        )

        for symbol, df in feed.items():
            if not isinstance(df, pd.DataFrame) or df.empty:
                continue

            if not isinstance(df.index, pd.DatetimeIndex):
                logger.warning("Paper price rejected for %s: no datetime index", symbol)
                continue

            try:
                timestamp = df.index[-1]
                if pd.isna(timestamp):
                    logger.warning("Paper price rejected for %s: missing timestamp", symbol)
                    continue

                # The existing fetch method produces naive UTC epoch timestamps.
                if timestamp.tzinfo is None:
                    timestamp = timestamp.tz_localize("UTC")
                else:
                    timestamp = timestamp.tz_convert("UTC")

                age_seconds = (now - timestamp).total_seconds()
                if not 0 <= age_seconds <= max_age_seconds:
                    logger.warning(
                        "Paper price rejected for %s: timestamp age %.3f seconds",
                        symbol,
                        age_seconds,
                    )
                    continue

                price = float(df["close"].iloc[-1])
                if np.isfinite(price) and price > 0:
                    current_prices[symbol] = price
            except (KeyError, TypeError, ValueError, OverflowError):
                logger.warning("Could not read latest price for %s", symbol)

        # Update existing simulated positions first.
        if getattr(self, "_gap_detected", False):
            self.risk_manager.update_positions(
                current_prices, gap=True, candles=feed
            )
            logger.warning("Gap guard: new entries skipped this cycle")
            return
        self.risk_manager.update_positions(
            current_prices, candles=feed
        )

        # Respect the risk manager's emergency and daily stop conditions.
        should_stop, reason = self.risk_manager.should_stop_trading()

        if should_stop:
            logger.warning("Paper trading paused by risk manager: %s", reason)
            return

        # Do not increase exposure while an open position has no price.
        missing_prices = sorted({
            position.symbol
            for position in self.risk_manager.positions
            if position.status == "open"
            and position.symbol not in current_prices
        })
        if missing_prices:
            logger.warning(
                "Paper entries paused: missing prices for open positions: %s",
                ", ".join(missing_prices),
            )
            return

        # Signal-age policy affects entries, not existing-position updates.
        try:
            max_signal_age_seconds = float(
                self.config.get("paper_max_signal_age_seconds", 180)
            )
            if (
                not np.isfinite(max_signal_age_seconds)
                or max_signal_age_seconds <= 0
            ):
                raise ValueError("Signal age limit must be finite and positive")
        except (TypeError, ValueError):
            logger.error("Paper entries blocked: invalid signal age limit.")
            return

        # Entry deviation policy does not interrupt position updates.
        try:
            raw_deviation_limit = self.config.get(
                "paper_max_entry_deviation_fraction", 0.005
            )
            if isinstance(raw_deviation_limit, bool):
                raise ValueError("Deviation limit must not be boolean")
            max_entry_deviation = float(raw_deviation_limit)
            if (
                not np.isfinite(max_entry_deviation)
                or not 0 <= max_entry_deviation < 1
            ):
                raise ValueError("Deviation limit must be in [0, 1)")
        except (TypeError, ValueError, OverflowError):
            logger.error("Paper entries blocked: invalid entry deviation limit.")
            return

        # Open simulated positions for approved signals.
        for signal in signals:
            try:
                if not isinstance(signal.timestamp, (datetime, pd.Timestamp)):
                    raise ValueError("Signal timestamp must be a datetime")

                signal_time = pd.Timestamp(signal.timestamp)
                if pd.isna(signal_time) or signal_time.tzinfo is None:
                    raise ValueError("Signal timestamp must be timezone-aware")

                signal_time = signal_time.tz_convert("UTC")
                signal_age_seconds = (now - signal_time).total_seconds()
            except (TypeError, ValueError, OverflowError):
                logger.warning(
                    "Paper entry skipped for %s: invalid signal timestamp",
                    signal.symbol,
                )
                continue

            if not 0 <= signal_age_seconds <= max_signal_age_seconds:
                logger.warning(
                    "Paper entry skipped for %s: signal age %.3f seconds",
                    signal.symbol,
                    signal_age_seconds,
                )
                continue

            last_entry = self._last_entry_signal.get(signal.symbol)
            if last_entry is not None and signal_time <= last_entry:
                logger.debug(
                    "Paper entry skipped for %s: this signal was already used",
                    signal.symbol,
                )
                continue

            if signal.symbol not in current_prices:
                logger.warning(
                    "Paper entry skipped for %s: no accepted current price",
                    signal.symbol,
                )
                continue

            side = (
                "buy"
                if signal.signal_type == SignalType.BUY
                else "sell"
            )

            try:
                if isinstance(signal.entry_price, bool):
                    raise ValueError("Entry price must not be boolean")
                entry_price = float(signal.entry_price)
                if not np.isfinite(entry_price) or entry_price <= 0:
                    raise ValueError("Entry price must be finite and positive")

                market_price = current_prices[signal.symbol]
                deviation = abs(market_price - entry_price) / entry_price
            except (TypeError, ValueError, OverflowError):
                logger.warning(
                    "Paper entry skipped for %s: invalid signal entry price",
                    signal.symbol,
                )
                continue

            if not np.isfinite(deviation) or deviation > max_entry_deviation:
                logger.warning(
                    "Paper entry skipped for %s: price deviation %.6f "
                    "exceeds limit %.6f",
                    signal.symbol,
                    deviation,
                    max_entry_deviation,
                )
                continue

            position = self.risk_manager.open_position(
                symbol=signal.symbol,
                side=side,
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                take_profit=signal.take_profit,
                strategy=signal.strategy.value
            )

            if position is not None:
                self._last_entry_signal[signal.symbol] = signal_time
                try:
                    send_alert(format_position_alert(
                        side, signal.symbol, position.entry_price,
                        position.stop_loss, position.take_profit,
                        signal.strategy.value, signal.confidence,
                        signal.reasoning,
                    ))
                except Exception:
                    logger.warning("Could not send Telegram alert")
                logger.info(
                    "PAPER POSITION OPENED: %s %s at %.6f | "
                    "Size: %.8f | SL: %.6f | TP: %.6f",
                    side.upper(),
                    signal.symbol,
                    position.entry_price,
                    position.size,
                    position.stop_loss,
                    position.take_profit
                )

    async def start_trading(self):
        """Main trading loop"""
        logger.info("Starting trading bot...")
        self.running = True

        while self.running:
            try:
                # Run analysis
                now = self._paper_now()
                last_scan = getattr(self, "_last_scan_at", None)
                try:
                    max_gap = float(
                        self.config.get("paper_max_scan_gap_seconds", 300)
                    )
                except (TypeError, ValueError):
                    max_gap = 300.0
                if last_scan is None:
                    self._gap_detected = True
                    logger.info(
                        "Gap guard: first scan after startup; positions that "
                        "passed a stop or target will fill at those levels"
                    )
                elif (now - last_scan).total_seconds() > max_gap:
                    self._gap_detected = True
                    logger.warning(
                        "Gap guard: %.0f seconds since the last scan; "
                        "positions that passed a stop or target will fill "
                        "at those levels",
                        (now - last_scan).total_seconds(),
                    )
                else:
                    self._gap_detected = False
                self._last_scan_at = now
                signals = await self.run_analysis()
                await self.refresh_monitor_data()
                self.signals.extend(signals)
                self.signals = self.signals[-100:]

                # Log signals
                self.log_signals(signals)

                # Execute approved signals in paper mode only.
                self.execute_paper_signals(signals)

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
    bot = ZenitramBot()

    try:
        asyncio.run(bot.start_trading())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
