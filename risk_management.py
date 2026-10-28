"""
Risk Management Module for Trading Bot
Handles position sizing, stop loss, take profit, and portfolio risk
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)

@dataclass
class Position:
    symbol: str
    side: str  # 'buy' or 'sell'
    entry_price: float
    size: float
    stop_loss: float
    take_profit: float
    entry_time: datetime
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    status: str = 'open'  # 'open', 'closed'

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
                 max_daily_loss: float = 0.05, max_open_positions: int = 3):
        self.initial_balance = initial_balance
        self.current_balance = initial_balance
        self.max_risk_per_trade = max_risk_per_trade  # 2% per trade
        self.max_daily_loss = max_daily_loss  # 5% daily loss
        self.max_open_positions = max_open_positions
        
        self.positions: List[Position] = []
        self.closed_positions: List[Position] = []
        self.daily_trades = 0
        self.daily_loss = 0.0
        self.last_reset = datetime.now().date()
        
        # Performance tracking
        self.total_trades = 0
        self.winning_trades = 0
        self.losing_trades = 0
        self.total_profit = 0.0
        self.total_loss = 0.0
        self.peak_balance = initial_balance
        self.max_drawdown = 0.0
        
    def reset_daily_metrics(self):
        """Reset daily metrics at start of new day"""
        today = datetime.now().date()
        if today > self.last_reset:
            self.daily_trades = 0
            self.daily_loss = 0.0
            self.last_reset = today
            logger.info("Daily risk metrics reset")
    
    def calculate_position_size(self, entry_price: float, stop_loss: float, 
                              side: str) -> float:
        """Calculate optimal position size based on risk"""
        try:
            # Risk amount per trade
            risk_amount = self.current_balance * self.max_risk_per_trade
            
            # Price difference between entry and stop loss
            if side.lower() == 'buy':
                price_diff = abs(entry_price - stop_loss)
            else:
                price_diff = abs(stop_loss - entry_price)
            
            if price_diff == 0:
                return 0.0
            
            # Calculate position size
            position_size = risk_amount / price_diff
            
            # Maximum position size limit (10% of balance)
            max_position = self.current_balance * 0.1
            
            position_size = min(position_size, max_position)
            
            logger.info(f"Calculated position size: {position_size:.6f} for {side} at {entry_price}")
            return position_size
            
        except Exception as e:
            logger.error(f"Error calculating position size: {e}")
            return 0.0
    
    def can_open_position(self, symbol: str, side: str) -> Tuple[bool, str]:
        """Check if we can open a new position"""
        self.reset_daily_metrics()
        
        # Check daily loss limit
        if self.daily_loss >= (self.current_balance * self.max_daily_loss):
            return False, f"Daily loss limit reached: {self.daily_loss:.2f}"
        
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
        
        # Check trade frequency (max 10 trades per hour)
        if self.daily_trades >= 10:
            return False, f"Maximum daily trades reached: {self.daily_trades}"
        
        return True, "Position can be opened"
    
    def open_position(self, symbol: str, side: str, entry_price: float, 
                     stop_loss: float, take_profit: float) -> Optional[Position]:
        """Open a new trading position"""
        can_open, reason = self.can_open_position(symbol, side)
        if not can_open:
            logger.warning(f"Cannot open position for {symbol}: {reason}")
            return None
        
        # Calculate position size
        position_size = self.calculate_position_size(entry_price, stop_loss, side)
        if position_size <= 0:
            logger.error(f"Invalid position size calculated for {symbol}")
            return None
        
        # Create position
        position = Position(
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            size=position_size,
            stop_loss=stop_loss,
            take_profit=take_profit,
            entry_time=datetime.now()
        )
        
        self.positions.append(position)
        self.daily_trades += 1
        
        # Update available balance
        position_value = position_size * entry_price
        self.current_balance -= position_value * 0.1  # Reserve 10% margin
        
        logger.info(f"Opened {side} position for {symbol}: {position_size:.6f} at {entry_price}")
        return position
    
    def update_positions(self, current_prices: Dict[str, float]):
        """Update all open positions with current prices"""
        for position in self.positions:
            if position.status != 'open':
                continue
            
            if position.symbol in current_prices:
                current_price = current_prices[position.symbol]
                
                # Calculate unrealized P&L
                if position.side.lower() == 'buy':
                    position.unrealized_pnl = (current_price - position.entry_price) * position.size
                else:
                    position.unrealized_pnl = (position.entry_price - current_price) * position.size
                
                # Check for stop loss or take profit
                should_close = False
                close_reason = ""
                
                if position.side.lower() == 'buy':
                    if current_price <= position.stop_loss:
                        should_close = True
                        close_reason = "Stop loss hit"
                    elif current_price >= position.take_profit:
                        should_close = True
                        close_reason = "Take profit hit"
                else:
                    if current_price >= position.stop_loss:
                        should_close = True
                        close_reason = "Stop loss hit"
                    elif current_price <= position.take_profit:
                        should_close = True
                        close_reason = "Take profit hit"
                
                if should_close:
                    self.close_position(position, current_price, close_reason)
    
    def close_position(self, position: Position, exit_price: float, reason: str):
        """Close a trading position"""
        if position.status != 'open':
            return
        
        # Calculate realized P&L
        if position.side.lower() == 'buy':
            position.realized_pnl = (exit_price - position.entry_price) * position.size
        else:
            position.realized_pnl = (position.entry_price - exit_price) * position.size
        
        position.status = 'closed'
        
        # Update balance
        self.current_balance += position.realized_pnl
        
        # Update performance metrics
        self.total_trades += 1
        if position.realized_pnl > 0:
            self.winning_trades += 1
            self.total_profit += position.realized_pnl
        else:
            self.losing_trades += 1
            self.total_loss += abs(position.realized_pnl)
            self.daily_loss += abs(position.realized_pnl)
        
        # Update drawdown
        if self.current_balance > self.peak_balance:
            self.peak_balance = self.current_balance
        else:
            drawdown = (self.peak_balance - self.current_balance) / self.peak_balance
            self.max_drawdown = max(self.max_drawdown, drawdown)
        
        # Move to closed positions
        self.positions.remove(position)
        self.closed_positions.append(position)
        
        logger.info(f"Closed {position.side} position for {position.symbol} at {exit_price} "
                   f"P&L: {position.realized_pnl:.2f} Reason: {reason}")
    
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
            total_balance=self.current_balance,
            available_balance=self.current_balance - open_value,
            total_risk=total_risk,
            open_positions_value=open_value,
            daily_pnl=sum(p.realized_pnl for p in self.closed_positions 
                         if p.entry_time.date() == datetime.now().date()),
            max_drawdown=self.max_drawdown,
            win_rate=win_rate,
            profit_factor=profit_factor
        )
    
    def should_stop_trading(self) -> Tuple[bool, str]:
        """Check if trading should be stopped due to risk limits"""
        metrics = self.get_risk_metrics()
        
        # Daily loss limit
        if metrics.daily_pnl < -(self.current_balance * self.max_daily_loss):
            return True, f"Daily loss limit exceeded: {metrics.daily_pnl:.2f}"
        
        # Maximum drawdown
        if metrics.max_drawdown > 0.2:  # 20% max drawdown
            return True, f"Maximum drawdown exceeded: {metrics.max_drawdown:.2%}"
        
        # Emergency stop if balance is too low
        if metrics.total_balance < (self.initial_balance * 0.5):  # 50% of initial balance
            return True, f"Balance too low: {metrics.total_balance:.2f}"
        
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
            self.max_risk_per_trade = min(0.03, self.max_risk_per_trade * 1.05)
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