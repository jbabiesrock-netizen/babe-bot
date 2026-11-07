"""
Risk Management Module for Trading Bot
Handles position sizing, stop loss, take profit, and portfolio risk
"""

import pandas as pd
import csv
import json
import numpy as np
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import logging
import os
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)

# Column order of trade_history.csv. If an existing file has a different
# header it is moved to archive/ so old and new formats are never mixed.
TRADE_FIELDS = [
    "Date Opened",
    "Date Closed",
    "Trading Pair",
    "Direction",
    "Entry Price",
    "Closing Price",
    "Trade Size",
    "Stop Loss",
    "Take Profit",
    "Gross P&L",
    "Fees",
    "Profit / Loss",
    "Trade Result",
    "Why It Closed",
    "Strategy",
]

@dataclass
class Position:
    symbol: str
    side: str  # 'buy' or 'sell'
    entry_price: float
    size: float
    stop_loss: float
    take_profit: float
    entry_time: datetime
    close_time: Optional[datetime] = None
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    status: str = 'open'  # 'open', 'closed'
    strategy: str = "unknown"  # which rule opened the position
    signal_price: float = 0.0  # price the signal asked for, before slippage
    entry_fee: float = 0.0     # fee paid on entry
    fees: float = 0.0          # entry + exit fees, set when the trade closes
    gross_pnl: float = 0.0     # profit before fees, set when the trade closes

@dataclass
class RiskMetrics:
    total_balance: float
    available_balance: float
    total_risk: float
    open_positions_value: float
    daily_pnl: float
    max_drawdown: float
    win_rate: float
    profit_factor: float

class RiskManager:
    """Comprehensive risk management for trading bot"""
    def __init__(self, initial_balance: float, max_risk_per_trade: float = 0.02,
                 max_daily_loss: float = 0.05, max_open_positions: int = 3,
                 max_trades_per_hour: int = 10,
                 trade_history_file: str = "trade_history.csv",
                 risk_state_file: str = "risk_state.json",
                 fee_rate: float = 0.0,
                 slippage_rate: float = 0.0,
                 maker_fee_rate: Optional[float] = None):
        # Simulated trading costs, as a fraction of trade value (0.001 = 0.1%).
        # fee_rate is the taker fee, charged on market orders (entries, stop
        # losses). maker_fee_rate is charged on take-profit limit orders and
        # defaults to fee_rate. slippage_rate makes market
        # orders (entries, stop losses, emergency closes) fill slightly worse
        # than the quoted price. Take-profit limit orders fill at their price.
        if maker_fee_rate is None:
            maker_fee_rate = fee_rate
        for name, value in (("fee_rate", fee_rate),
                            ("maker_fee_rate", maker_fee_rate),
                            ("slippage_rate", slippage_rate)):
            if (isinstance(value, bool) or not np.isfinite(value)
                    or not 0 <= value < 0.05):
                raise ValueError(f"{name} must be between 0 and 0.05")
        self.fee_rate = float(fee_rate)
        self.maker_fee_rate = float(maker_fee_rate)
        self.slippage_rate = float(slippage_rate)
        self.current_balance = initial_balance
        self.initial_balance = initial_balance
        self.max_risk_per_trade = max_risk_per_trade
        self.max_daily_loss = max_daily_loss
        self.max_open_positions = max_open_positions
        self.max_trades_per_hour = max_trades_per_hour
        self.trade_history_file = trade_history_file
        self.risk_state_file = risk_state_file
        self.positions: List[Position] = []
        self.closed_positions: List[Position] = []
        self.daily_trades = 0
        self.daily_loss = 0.0
        self.last_reset = datetime.now().date()
        self.daily_starting_equity = initial_balance
        self.trade_timestamps: List[datetime] = []

        # Performance tracking
        self.total_trades = 0
        self.winning_trades = 0
        self.losing_trades = 0
        self.total_profit = 0.0
        self.total_loss = 0.0
        self.peak_balance = initial_balance
        self.max_drawdown = 0.0
        self._ensure_journal_schema()
        self.load_risk_state()

    def reset_daily_metrics(self):
        """Reset daily metrics and capture equity at the start of a new day."""
        today = datetime.now().date()

        if today > self.last_reset:
            current_equity = self.get_risk_metrics().total_balance

            self.daily_trades = 0
            self.daily_loss = 0.0
            self.daily_starting_equity = current_equity
            self.last_reset = today

            logger.info(
                f"Daily risk metrics reset. Starting equity: "
                f"{self.daily_starting_equity:.2f}"
            )
            self.save_risk_state()
    # ---------- persistence helpers ----------

    @staticmethod
    def _position_to_dict(p: Position) -> dict:
        d = asdict(p)
        d["entry_time"] = p.entry_time.isoformat()
        d["close_time"] = p.close_time.isoformat() if p.close_time else None
        return d

    @staticmethod
    def _position_from_dict(d: dict) -> Position:
        side = str(d["side"]).lower()
        if side not in ("buy", "sell"):
            raise ValueError(f"bad side: {side}")
        numbers = {
            k: float(d[k]) for k in
            ("entry_price", "size", "stop_loss", "take_profit",
             "unrealized_pnl", "realized_pnl")
        }
        if not all(np.isfinite(v) for v in numbers.values()):
            raise ValueError("non-finite number in saved position")
        return Position(
            symbol=str(d["symbol"]),
            side=side,
            entry_time=datetime.fromisoformat(d["entry_time"]),
            close_time=(datetime.fromisoformat(d["close_time"])
                        if d.get("close_time") else None),
            status=str(d["status"]),
            strategy=str(d.get("strategy") or "unknown"),
            signal_price=float(d.get("signal_price") or 0.0),
            entry_fee=float(d.get("entry_fee") or 0.0),
            fees=float(d.get("fees") or 0.0),
            gross_pnl=float(d.get("gross_pnl") or 0.0),
            **numbers,
        )

    def save_risk_state(self):
        """Persist account and daily risk state so they survive restarts."""
        state = {
            "version": 2,
            "date": self.last_reset.isoformat(),
            "daily_starting_equity": self.daily_starting_equity,
            "daily_trades": self.daily_trades,
            "daily_loss": self.daily_loss,
            "account": {
                "current_balance": self.current_balance,
                "positions": [self._position_to_dict(p) for p in self.positions],
                "closed_positions": [
                    self._position_to_dict(p) for p in self.closed_positions[-500:]
                ],
                "trade_timestamps": [t.isoformat() for t in self.trade_timestamps],
                "performance": {
                    "total_trades": self.total_trades,
                    "winning_trades": self.winning_trades,
                    "losing_trades": self.losing_trades,
                    "total_profit": self.total_profit,
                    "total_loss": self.total_loss,
                    "peak_balance": self.peak_balance,
                    "max_drawdown": self.max_drawdown,
                },
            },
        }

        tmp_path = f"{self.risk_state_file}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.risk_state_file)  # atomic swap
        except OSError as e:
            logger.error(f"Could not save risk state: {e}")

    def _restore_account_state(self, state: dict) -> bool:
        """Restore balance, positions and performance. All-or-nothing."""
        account = state.get("account")
        if account is None:
            return False  # old-format file, nothing to restore
        try:
            balance = float(account["current_balance"])
            if not np.isfinite(balance) or balance < 0:
                raise ValueError("invalid saved balance")

            positions = [self._position_from_dict(p) for p in account["positions"]]
            closed = [self._position_from_dict(p)
                      for p in account.get("closed_positions", [])]
            timestamps = [datetime.fromisoformat(t)
                          for t in account.get("trade_timestamps", [])]

            perf = account["performance"]
            total_trades = int(perf["total_trades"])
            winning = int(perf["winning_trades"])
            losing = int(perf["losing_trades"])
            total_profit = float(perf["total_profit"])
            total_loss = float(perf["total_loss"])
            peak = float(perf["peak_balance"])
            drawdown = float(perf["max_drawdown"])
            if not all(np.isfinite(v) for v in
                       (total_profit, total_loss, peak, drawdown)):
                raise ValueError("non-finite performance value")
        except (KeyError, TypeError, ValueError) as e:
            logger.warning(f"Could not restore account state: {e}")
            return False

        self.current_balance = balance
        self.positions = positions
        self.closed_positions = closed
        self.trade_timestamps = timestamps
        self.total_trades = total_trades
        self.winning_trades = winning
        self.losing_trades = losing
        self.total_profit = total_profit
        self.total_loss = total_loss
        self.peak_balance = peak
        self.max_drawdown = drawdown
        logger.info("Account state restored successfully.")
        return True

    def load_risk_state(self):
        """Restore account state (always) and daily metrics (same day only)."""
        try:
            with open(self.risk_state_file, "r", encoding="utf-8") as f:
                state = json.load(f)
        except FileNotFoundError:
            logger.info("No saved risk state found. Starting fresh.")
            return
        except (OSError, ValueError) as e:  # JSONDecodeError is a ValueError
            message = (
                f"Cannot safely restore risk state from "
                f"{self.risk_state_file}: {e}"
            )
            logger.error(message)
            raise RuntimeError(message) from e

        if not isinstance(state, dict):
            message = (
                f"Cannot safely restore risk state from "
                f"{self.risk_state_file}: expected a JSON object"
            )
            logger.error(message)
            raise RuntimeError(message)

        version = state.get("version")
        if type(version) is not int or version != 2:
            message = (
                f"Cannot safely restore risk state from "
                f"{self.risk_state_file}: unsupported state version "
                f"{version!r}; expected integer 2"
            )
            logger.error(message)
            raise RuntimeError(message)

        account_restored = self._restore_account_state(state)
        if not account_restored:
            message = (
                f"Cannot safely restore risk state from "
                f"{self.risk_state_file}: invalid account state"
            )
            logger.error(message)
            raise RuntimeError(message)

        try:
            saved_date = datetime.fromisoformat(state["date"]).date()
            starting_equity = float(state["daily_starting_equity"])
            daily_trades = int(state["daily_trades"])
            daily_loss = float(state["daily_loss"])
        except (KeyError, TypeError, ValueError) as e:
            message = "Cannot safely restore risk state: invalid daily state"
            logger.error(f"{message}: {e}")
            raise RuntimeError(message) from e

        today = datetime.now().date()
        if (
            not np.isfinite(starting_equity)
            or starting_equity <= 0
            or daily_trades < 0
            or not np.isfinite(daily_loss)
            or saved_date > today
        ):
            message = "Cannot safely restore risk state: invalid daily state"
            logger.error(message)
            raise RuntimeError(message)

        if saved_date < today:
            self.daily_starting_equity = self.get_risk_metrics().total_balance
            self.daily_trades = 0
            self.daily_loss = 0.0
            self.last_reset = today
            logger.info("Account restored; daily metrics reset for today.")
            return

        self.last_reset = saved_date
        self.daily_starting_equity = starting_equity
        self.daily_trades = daily_trades
        self.daily_loss = daily_loss
        logger.info("Daily risk state restored successfully.")

    def _ensure_journal_schema(self):
        """Move a trade journal with an out-of-date header into archive/."""
        path = self.trade_history_file
        try:
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                return
            with open(path, newline="", encoding="utf-8") as f:
                header = next(csv.reader(f), [])
            if header == TRADE_FIELDS:
                return
            archive_dir = os.path.join(
                os.path.dirname(os.path.abspath(path)), "archive"
            )
            os.makedirs(archive_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            destination = os.path.join(
                archive_dir, f"trade_history_{stamp}_old-format.csv"
            )
            os.replace(path, destination)
            logger.warning(
                "Trade journal had an old format; archived it to %s", destination
            )
        except OSError:
            logger.exception("Could not check or archive the trade journal")

    def _slipped(self, price: float, side: str, opening: bool) -> float:
        """Apply adverse slippage: buys fill higher, sells fill lower."""
        pays_more = (side.lower() == 'buy') == opening
        factor = 1 + self.slippage_rate if pays_more else 1 - self.slippage_rate
        return price * factor

    def calculate_position_size(self, entry_price: float, stop_loss: float,
                                side: str) -> float:
        """Calculate position size with input and risk validation"""
        try:
            if not isinstance(side, str) or side.lower() not in ('buy', 'sell'):
                logger.warning(f"Invalid trade direction: {side}")
                return 0.0

            if not np.isfinite(entry_price) or not np.isfinite(stop_loss):
                logger.warning("Entry and stop-loss prices must be finite")
                return 0.0

            if entry_price <= 0 or stop_loss <= 0:
                logger.warning("Entry and stop-loss prices must be positive")
                return 0.0

            if side.lower() == 'buy' and stop_loss >= entry_price:
                logger.warning("Buy stop-loss must be below entry price")
                return 0.0

            if side.lower() == 'sell' and stop_loss <= entry_price:
                logger.warning("Sell stop-loss must be above entry price")
                return 0.0

            if not np.isfinite(self.current_balance) or self.current_balance <= 0:
                return 0.0

            if not np.isfinite(self.max_risk_per_trade) or not 0 < self.max_risk_per_trade <= 0.02:
                logger.warning("Risk per trade must be greater than 0 and no more than 2%")
                return 0.0

            risk_amount = self.current_balance * self.max_risk_per_trade
            price_diff = abs(entry_price - stop_loss)
            position_size = risk_amount / price_diff

            max_position_value = self.current_balance * 0.1
            max_position_size = max_position_value / entry_price
            position_size = min(position_size, max_position_size)

            logger.info(
                f"Calculated position size: {position_size:.6f} "
                f"for {side} at {entry_price}"
            )
            return position_size

        except (TypeError, ValueError, OverflowError) as e:
            logger.error(f"Invalid position sizing input: {e}")
            return 0.0

    def can_open_position(self, symbol: str, side: str) -> Tuple[bool, str]:
        """Check if we can open a new position"""
        self.reset_daily_metrics()

        # Check daily loss limit using today's realized P&L
        daily_pnl = self.get_risk_metrics().daily_pnl
        daily_loss_limit = self.daily_starting_equity * self.max_daily_loss

        if daily_pnl <= -daily_loss_limit:
            return False, f"Daily loss limit reached: {abs(daily_pnl):.2f}"
        # Check maximum open positions
        open_positions = [p for p in self.positions if p.status == 'open']
        if len(open_positions) >= self.max_open_positions:
            return False, f"Maximum open positions reached: {len(open_positions)}"

        # Check if we already have position for this symbol
        symbol_positions = [p for p in open_positions if p.symbol == symbol]
        if symbol_positions:
            return False, f"Already have open position for {symbol}"

        # Check if we have enough balance
        if self.current_balance < (self.initial_balance * 0.1):  # Keep 10% minimum
            return False, f"Insufficient balance: {self.current_balance:.2f}"

        # Check trade frequency (max 10 trades per rolling hour)
        one_hour_ago = datetime.now() - timedelta(hours=1)

        self.trade_timestamps = [
            timestamp for timestamp in self.trade_timestamps
            if timestamp > one_hour_ago
        ]

        if len(self.trade_timestamps) >= self.max_trades_per_hour:
            return False, f"Maximum {self.max_trades_per_hour} trades per rolling hour reached"
        return True, "Position can be opened"

    def open_position(self, symbol: str, side: str, entry_price: float,
                     stop_loss: float, take_profit: float,
                     strategy: str = "unknown") -> Optional[Position]:
        """Open a new trading position"""
                # Validate symbol
        if not isinstance(symbol, str) or not symbol.strip():
            logger.warning("Invalid or empty trading symbol")
            return None

        # Validate trade direction
        if not isinstance(side, str) or side.lower() not in ('buy', 'sell'):
            logger.warning(f"Invalid trade direction: {side}")
            return None

        # Validate prices
        try:
            prices = [entry_price, stop_loss, take_profit]

            if not all(np.isfinite(price) and price > 0 for price in prices):
                logger.warning("Entry, stop-loss, and take-profit must be positive finite prices")
                return None
        except (TypeError, ValueError):
            logger.warning("Invalid price input")
            return None

        # Validate stop-loss and take-profit placement
        if side.lower() == 'buy':
            if stop_loss >= entry_price or take_profit <= entry_price:
                logger.warning("Buy stop-loss must be below entry and take-profit above entry")
                return None
        else:
            if stop_loss <= entry_price or take_profit >= entry_price:
                logger.warning("Sell stop-loss must be above entry and take-profit below entry")
                return None
        can_open, reason = self.can_open_position(symbol, side)
        if not can_open:
            logger.warning(f"Cannot open position for {symbol}: {reason}")
            return None

        # Market entries fill slightly worse than the quoted price.
        signal_price = entry_price
        entry_price = self._slipped(signal_price, side, opening=True)
        if side.lower() == 'buy':
            levels_ok = stop_loss < entry_price < take_profit
        else:
            levels_ok = take_profit < entry_price < stop_loss
        if not levels_ok:
            logger.warning(
                f"Cannot open {symbol}: filled price {entry_price} is outside "
                f"its stop-loss and take-profit levels"
            )
            return None

        # Calculate position size
        position_size = self.calculate_position_size(entry_price, stop_loss, side)
        if position_size <= 0:
            logger.error(f"Invalid position size calculated for {symbol}")
            return None
        # Check whether sufficient cash is available for margin
        required_margin = position_size * entry_price * 0.1

        if required_margin > self.current_balance:
            logger.warning(
                f"Insufficient available balance for {symbol}: "
                f"need {required_margin:.2f}, "
                f"have {self.current_balance:.2f}"
            )
            return None

        # Create position
        position = Position(
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            size=position_size,
            stop_loss=stop_loss,
            take_profit=take_profit,
            entry_time=datetime.now(),
            strategy=str(strategy or "unknown"),
            signal_price=signal_price,
            entry_fee=position_size * entry_price * self.fee_rate,
        )

        self.positions.append(position)
        self.daily_trades += 1
        self.trade_timestamps.append(position.entry_time)

        # Update available balance
        position_value = position_size * entry_price
        self.current_balance -= position_value * 0.1  # Reserve 10% margin
        self.save_risk_state()

        logger.info(f"Opened {side} position for {symbol}: {position_size:.6f} at {entry_price}")
        return position

    def _bars_since_entry(self, position: Position, candles):
        """Return (low, high) of each candle that opened after the entry.

        None means no usable candle data, so only the latest price is known.
        """
        df = (candles or {}).get(position.symbol)
        if (not isinstance(df, pd.DataFrame) or df.empty
                or not isinstance(df.index, pd.DatetimeIndex)
                or not {"high", "low"}.issubset(df.columns)):
            return None
        entry = position.entry_time
        entry_utc = pd.Timestamp(entry.astimezone(timezone.utc)).tz_localize(None)
        index = df.index
        if index.tz is not None:
            index = index.tz_convert("UTC").tz_localize(None)
        recent = df.loc[index >= entry_utc, ["low", "high"]].astype(float).dropna()
        return list(zip(recent["low"], recent["high"]))

    def _check_exit(self, position: Position, current_price: float,
                    candles, gap: bool):
        """Decide whether a stop or target was reached.

        Returns (reason, reference_price) or None. Candle highs and lows are
        used so a wick between two scans still triggers the order, as it would
        on a real exchange. If one candle touched both levels the stop is
        assumed to have come first. Orders fill at their own level; market
        slippage is added later when the position closes.
        """
        is_buy = position.side.lower() == 'buy'
        stop, target = position.stop_loss, position.take_profit

        def touched(low: float, high: float):
            if is_buy:
                stop_hit, target_hit = low <= stop, high >= target
            else:
                stop_hit, target_hit = high >= stop, low <= target
            if stop_hit:
                return "Stop loss hit"
            if target_hit:
                return "Take profit hit"
            return None

        bars = self._bars_since_entry(position, candles)
        reason = None
        if bars is not None:
            for low, high in bars:
                reason = touched(low, high)
                if reason:
                    break
        if reason is None:
            reason = touched(current_price, current_price)
        if reason is None:
            return None

        level = stop if reason == "Stop loss hit" else target
        if bars is not None or gap:
            reference = level  # the resting order filled at its level
        else:
            reference = current_price
        if gap:
            reason += " (gap)"
        return reason, reference

    def update_positions(self, current_prices: Dict[str, float],
                         gap: bool = False, candles=None):
        """Update all open positions with current prices.

        candles (optional) maps symbol -> OHLC DataFrame so stops and targets
        can trigger on wicks between scans.
        """
        has_price_update = any(
            p.status == "open" and p.symbol in current_prices
            for p in self.positions
        )

        for position in self.positions[:]:
            if position.status != 'open':
                continue

            if position.symbol in current_prices:
                current_price = current_prices[position.symbol]

                # Calculate unrealized P&L
                if position.side.lower() == 'buy':
                    position.unrealized_pnl = (current_price - position.entry_price) * position.size
                else:
                    position.unrealized_pnl = (position.entry_price - current_price) * position.size
                # Update drawdown using current account equity
                open_positions = [
                    p for p in self.positions if p.status == 'open'
                ]
                reserved_margin = sum(
                    p.size * p.entry_price * 0.1 for p in open_positions
                )
                unrealized_pnl = sum(
                    p.unrealized_pnl for p in open_positions
                )
                current_equity = (
                    self.current_balance + reserved_margin + unrealized_pnl
                )

                if current_equity > self.peak_balance:
                    self.peak_balance = current_equity

                if self.peak_balance > 0:
                    drawdown = (
                        self.peak_balance - current_equity
                    ) / self.peak_balance
                    self.max_drawdown = max(self.max_drawdown, drawdown)

                # Check for stop loss or take profit
                outcome = self._check_exit(
                    position, current_price, candles, gap
                )
                if outcome is not None:
                    close_reason, exit_price = outcome
                    self.close_position(position, exit_price, close_reason)

        if has_price_update:
            self.save_risk_state()

    def close_position(self, position: Position, exit_price: float, reason: str):
        """Close a trading position"""
        if position.status != 'open':
            return

        # Stops and emergency closes are market orders and slip; take-profit
        # limit orders fill at their price.
        if not reason.startswith("Take profit"):
            exit_price = self._slipped(exit_price, position.side, opening=False)

        # Calculate realized P&L after fees
        if position.side.lower() == 'buy':
            gross = (exit_price - position.entry_price) * position.size
        else:
            gross = (position.entry_price - exit_price) * position.size
        limit_exit = reason.startswith("Take profit")
        exit_fee = position.size * exit_price * (
            self.maker_fee_rate if limit_exit else self.fee_rate
        )
        position.gross_pnl = gross
        position.fees = position.entry_fee + exit_fee
        position.realized_pnl = gross - position.fees

        position.status = 'closed'
        position.close_time = datetime.now()

        # Return reserved margin and apply realized profit or loss
        position_value = position.size * position.entry_price
        self.current_balance += (position_value * 0.1) + position.realized_pnl

        # Update performance metrics
        self.total_trades += 1
        if position.realized_pnl > 0:
            self.winning_trades += 1
            self.total_profit += position.realized_pnl
        else:
            self.losing_trades += 1
            self.total_loss += abs(position.realized_pnl)

        # Update drawdown using total account equity
        open_positions = [
            p for p in self.positions
            if p.status == 'open' and p is not position
        ]

        reserved_margin = sum(
            p.size * p.entry_price * 0.1 for p in open_positions
        )

        unrealized_pnl = sum(
            p.unrealized_pnl for p in open_positions
        )

        current_equity = (
            self.current_balance + reserved_margin + unrealized_pnl
        )

        if current_equity > self.peak_balance:
            self.peak_balance = current_equity

        if self.peak_balance > 0:
            drawdown = (
                self.peak_balance - current_equity
            ) / self.peak_balance
            self.max_drawdown = max(self.max_drawdown, drawdown)

        # Move to closed positions
        self.positions.remove(position)
        self.closed_positions.append(position)
        # Save a readable record of the completed paper trade
        try:
            self._ensure_journal_schema()

            trade_result = (
                "Profit" if position.realized_pnl > 0
                else "Loss" if position.realized_pnl < 0
                else "Break-even"
            )

            trade_record = {
                "Date Opened": position.entry_time.isoformat(),
                "Date Closed": position.close_time.isoformat(),
                "Trading Pair": position.symbol,
                "Direction": position.side.title(),
                "Entry Price": round(position.entry_price, 8),
                "Closing Price": round(exit_price, 8),
                "Trade Size": round(position.size, 8),
                "Stop Loss": round(position.stop_loss, 8),
                "Take Profit": round(position.take_profit, 8),
                "Gross P&L": round(position.gross_pnl, 2),
                "Fees": round(position.fees, 2),
                "Profit / Loss": round(position.realized_pnl, 2),
                "Trade Result": trade_result,
                "Why It Closed": reason,
                "Strategy": position.strategy,
            }

            with open(
                self.trade_history_file,
                "a",
                newline="",
                encoding="utf-8"
            ) as history_file:
                writer = csv.DictWriter(
                    history_file,
                    fieldnames=TRADE_FIELDS
                )

                if history_file.tell() == 0:
                    writer.writeheader()

                writer.writerow(trade_record)

        except OSError:
            logger.exception("Could not save the completed trade to the journal")

        logger.info(f"Closed {position.side} position for {position.symbol} at {exit_price} "
                   f"P&L: {position.realized_pnl:.2f} (fees {position.fees:.2f}) "
                   f"Reason: {reason}")
        self.save_risk_state()

    def close_all_positions(self, current_prices: Dict[str, float]):
        """Close all open positions (emergency stop)"""
        for position in self.positions[:]:  # Copy list to avoid modification during iteration
            if position.status == 'open' and position.symbol in current_prices:
                self.close_position(position, current_prices[position.symbol], "Emergency close")

    def get_risk_metrics(self) -> RiskMetrics:
        """Get current risk metrics"""
        open_positions = [p for p in self.positions if p.status == 'open']
        open_value = sum(p.size * p.entry_price for p in open_positions)

        total_risk = sum(abs(p.size * (p.entry_price - p.stop_loss)) for p in open_positions)

        win_rate = self.winning_trades / max(self.total_trades, 1)
        profit_factor = self.total_profit / max(self.total_loss, 1)

        return RiskMetrics(
        total_balance=self.current_balance + sum(
            (p.size * p.entry_price * 0.1) + p.unrealized_pnl
            for p in open_positions
        ),
        available_balance=self.current_balance + sum(
            p.unrealized_pnl for p in open_positions
        ),
            total_risk=total_risk,
            open_positions_value=open_value,

        daily_pnl=(
            self.current_balance + sum(
                (p.size * p.entry_price * 0.1) + p.unrealized_pnl
                for p in open_positions
            ) - self.daily_starting_equity
        ),

            max_drawdown=self.max_drawdown,
            win_rate=win_rate,
            profit_factor=profit_factor
        )

    def should_stop_trading(self) -> Tuple[bool, str]:
        """Check if trading should be stopped due to risk limits"""
        self.reset_daily_metrics()
        metrics = self.get_risk_metrics()

        # Emergency stop if balance is too low
        if metrics.total_balance < (self.initial_balance * 0.5):
            return True, f"Balance too low: {metrics.total_balance:.2f}"

        # Daily loss limit
        if metrics.daily_pnl <= -(self.daily_starting_equity * self.max_daily_loss):
            return True, f"Daily loss limit exceeded: {metrics.daily_pnl:.2f}"

        # Maximum drawdown
        if metrics.max_drawdown >= 0.2:
            return True, f"Maximum drawdown exceeded: {metrics.max_drawdown:.2%}"

        return False, "Trading can continue"

    def get_position_summary(self) -> pd.DataFrame:
        """Get summary of all positions"""
        data = []

        for position in self.positions:
            data.append({
                'symbol': position.symbol,
                'side': position.side,
                'entry_price': position.entry_price,
                'size': position.size,
                'stop_loss': position.stop_loss,
                'take_profit': position.take_profit,
                'unrealized_pnl': position.unrealized_pnl,
                'status': position.status,
                'entry_time': position.entry_time
            })

        return pd.DataFrame(data)

    def adjust_risk_parameters(self, performance_window: int = 20):
        """Adjust risk parameters based on recent performance"""
        if len(self.closed_positions) < performance_window:
            return

        recent_trades = self.closed_positions[-performance_window:]
        recent_win_rate = sum(1 for p in recent_trades if p.realized_pnl > 0) / len(recent_trades)
        recent_pnl = sum(p.realized_pnl for p in recent_trades)

        # Reduce risk if performance is poor
        if recent_win_rate < 0.4 and recent_pnl < 0:
            self.max_risk_per_trade = max(0.01, self.max_risk_per_trade * 0.9)
            logger.warning(f"Reducing risk per trade to {self.max_risk_per_trade:.2%} due to poor performance")

        # Increase risk gradually if performance is good
        elif recent_win_rate > 0.6 and recent_pnl > 0:
            self.max_risk_per_trade = min(0.02, self.max_risk_per_trade * 1.05)
            logger.info(f"Increasing risk per trade to {self.max_risk_per_trade:.2%} due to good performance")

class NewsFilter:
    """Filter high-impact news events"""

    def __init__(self):
        self.high_impact_events = []
        self.last_update = datetime.now()

    def check_news_impact(self, symbol: str) -> Tuple[bool, str]:
        """Check if there's high-impact news for the symbol"""
        # This would integrate with a news API
        # For now, return placeholder
        return False, "No high-impact news detected"

    def update_news_calendar(self):
        """Update news calendar from economic data sources"""
        # This would fetch from sources like:
        # - Forex Factory
        # - Investing.com
        # - Bloomberg Economic Calendar
        pass

# Usage example
if __name__ == "__main__":
    # Initialize risk manager
    risk_manager = RiskManager(initial_balance=10000)

    # Example: Check if we can open a position
    can_open, reason = risk_manager.can_open_position("BTC/USDT", "buy")
    print(f"Can open position: {can_open}, Reason: {reason}")

    # Example: Open a position
    position = risk_manager.open_position(
        symbol="BTC/USDT",
        side="buy",
        entry_price=50000,
        stop_loss=49000,
        take_profit=52000
    )

    if position:
        print(f"Opened position: {position.symbol} {position.size:.6f} at {position.entry_price}")

    # Example: Update positions with current prices
    current_prices = {"BTC/USDT": 51000}
    risk_manager.update_positions(current_prices)

    # Get risk metrics
    metrics = risk_manager.get_risk_metrics()
    print(f"Current balance: {metrics.total_balance:.2f}")
    print(f"Win rate: {metrics.win_rate:.2%}")
