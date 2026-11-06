"""
Trading Bot Dashboard - Real-time monitoring and visualization
Uses Flask and Plotly for web-based dashboard
"""

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from flask import Flask, render_template, jsonify, request
import json
import logging
from datetime import datetime, timedelta, timezone
import threading
import time
from typing import Dict, List


def iso_utc(value):
    """ISO-8601 UTC string; naive datetimes are assumed to be UTC."""
    if value is None:
        return None
    if getattr(value, 'tzinfo', None) is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()

app = Flask(__name__)
logging.getLogger('werkzeug').setLevel(logging.WARNING)
app.config['TEMPLATES_AUTO_RELOAD'] = True

class TradingDashboard:
    """Web dashboard for monitoring trading bot performance"""

    def __init__(self, bot_instance):
        self.bot = bot_instance
        self.app = app
        self.setup_routes()

    def setup_routes(self):
        """Setup Flask routes"""

        @app.route('/')
        def index():
            return render_template('dashboard.html')

        @app.route('/api/signals')
        def get_signals():
            """Get latest trading signals"""
            signals_data = []
            for signal in self.bot.signals[-10:]:  # Last 10 signals
                signals_data.append({
                    'symbol': signal.symbol,
                    'type': signal.signal_type.value,
                    'strategy': signal.strategy.value,
                    'confidence': signal.confidence,
                    'entry_price': signal.entry_price,
                    'stop_loss': signal.stop_loss,
                    'take_profit': signal.take_profit,
                    'timestamp': iso_utc(signal.timestamp),
                    'reasoning': signal.reasoning
                })
            return jsonify(signals_data)

        @app.route('/api/trades')
        def get_trades():
            """Open positions first, then recent closed trades from the CSV."""
            import csv
            import os

            def local_to_utc_iso(dt):
                # risk_management stamps naive LOCAL time; astimezone() assumes local.
                if dt is None:
                    return None
                return dt.astimezone(timezone.utc).isoformat()

            rows = []
            for p in self.bot.risk_manager.positions:
                if p.status == 'open':
                    rows.append({
                        'symbol': p.symbol,
                        'side': str(p.side).upper(),
                        'entry_price': p.entry_price,
                        'opened': local_to_utc_iso(p.entry_time),
                        'closed': None,
                        'pnl': p.unrealized_pnl,
                        'result': 'Open',
                        'strategy': getattr(p, 'strategy', 'unknown'),
                    })

            path = getattr(self.bot.risk_manager, 'trade_history_file', None) or os.path.join(
                os.path.dirname(os.path.abspath(__file__)), 'trade_history.csv')
            closed = []
            try:
                with open(path, newline='') as f:
                    for r in csv.DictReader(f):
                        try:
                            closed.append({
                                'symbol': r['Trading Pair'],
                                'side': r['Direction'].upper(),
                                'entry_price': float(r['Entry Price']),
                                'opened': local_to_utc_iso(datetime.fromisoformat(r['Date Opened'])),
                                'closed': local_to_utc_iso(datetime.fromisoformat(r['Date Closed'])),
                                'pnl': float(r['Profit / Loss']),
                                'result': r['Why It Closed'],
                                'strategy': (r.get('Strategy') or '').strip(),
                            })
                        except (KeyError, ValueError):
                            continue
            except FileNotFoundError:
                pass
            closed.reverse()
            return jsonify(rows + closed[:25])

        @app.route('/api/patterns')
        def get_patterns():
            """Get recent candlestick pattern observations."""
            patterns = getattr(self.bot, 'pattern_observations', [])
            return jsonify(list(reversed(patterns[-5:])))

        @app.route('/api/performance')
        def get_performance():
            """Get performance metrics"""
            if hasattr(self.bot, 'risk_manager'):
                metrics = self.bot.risk_manager.get_risk_metrics()
                return jsonify({
                    'total_balance': metrics.total_balance,
                    'daily_pnl': metrics.daily_pnl,
                    'win_rate': metrics.win_rate,
                    'profit_factor': metrics.profit_factor,
                    'max_drawdown': metrics.max_drawdown,
                    'open_positions': len([p for p in self.bot.risk_manager.positions if p.status == 'open']),
                    'total_trades': self.bot.risk_manager.total_trades
                })
            return jsonify({})

        @app.route('/api/chart/<path:symbol>')
        def get_chart_data(symbol):
            """Get independent chart candles without changing signal data."""
            allowed_timeframes = {'1m', '5m', '15m'}
            allowed_symbols = {'BTC/USD', 'ETH/USD', 'SOL/USD', 'XRP/USD'}

            timeframe = request.args.get('timeframe', '1m')

            if timeframe not in allowed_timeframes:
                return jsonify({'error': 'Unsupported chart timeframe'}), 400

            if symbol not in allowed_symbols:
                return jsonify({'error': 'Unsupported market'}), 400

            try:
                exchange = getattr(self.bot, 'exchange', None)
                if exchange is None:
                    return jsonify([]), 503

                candles = exchange.fetch_ohlcv(
                    symbol,
                    timeframe=timeframe,
                    limit=100
                )

                if not candles:
                    return jsonify([])

                df = pd.DataFrame(
                    candles,
                    columns=[
                        'timestamp', 'open', 'high',
                        'low', 'close', 'volume'
                    ]
                )

                df['time'] = pd.to_datetime(
                    df['timestamp'], unit='ms', utc=True
                ).dt.strftime('%Y-%m-%d %H:%M:%S')

                chart_data = []
                for _, row in df.iterrows():
                    chart_data.append({
                        'time': row['time'],
                        'open': float(row['open']),
                        'high': float(row['high']),
                        'low': float(row['low']),
                        'close': float(row['close']),
                        'volume': float(row['volume'])
                    })

                return jsonify(chart_data)

            except Exception as e:
                print(f"Error getting {timeframe} chart data for {symbol}: {e}")
                return jsonify([])

    def create_price_chart(self, symbol: str, df: pd.DataFrame) -> str:
        """Create interactive price chart with Plotly"""
        if df is None or len(df) == 0:
            return "No data available"

        # Create candlestick chart
        fig = go.Figure(data=go.Candlestick(
            x=df.index,
            open=df['open'],
            high=df['high'],
            low=df['low'],
            close=df['close'],
            name=symbol
        ))

        # Add volume bars
        fig.add_trace(go.Bar(
            x=df.index,
            y=df['volume'],
            name='Volume',
            yaxis='y2',
            opacity=0.3
        ))

        # Add moving averages
        if len(df) >= 50:
            df['EMA9'] = df['close'].ewm(span=9).mean()
            df['EMA21'] = df['close'].ewm(span=21).mean()
            df['EMA50'] = df['close'].ewm(span=50).mean()
            df['EMA200'] = df['close'].ewm(span=200).mean()

            fig.add_trace(go.Scatter(x=df.index, y=df['EMA9'], name='EMA 9', line=dict(color='orange', width=1)))
            fig.add_trace(go.Scatter(x=df.index, y=df['EMA21'], name='EMA 21', line=dict(color='blue', width=1)))
            fig.add_trace(go.Scatter(x=df.index, y=df['EMA50'], name='EMA 50', line=dict(color='green', width=1)))
            fig.add_trace(go.Scatter(x=df.index, y=df['EMA200'], name='EMA 200', line=dict(color='red', width=1)))

        # Update layout
        fig.update_layout(
            title=f'{symbol} Price Chart',
            yaxis_title='Price',
            xaxis_title='Time',
            xaxis_rangeslider_visible=False,
            yaxis=dict(side='left'),
            yaxis2=dict(side='right', overlaying='y', showgrid=False),
            height=600,
            template='plotly_dark'
        )

        return fig.to_html(include_plotlyjs='cdn')

    def run_dashboard(self, host='0.0.0.0', port=8050):
        """Run the dashboard in a separate thread"""
        def run_app():
            self.app.run(host=host, port=port, debug=False, use_reloader=False)

        dashboard_thread = threading.Thread(target=run_app, daemon=True)
        dashboard_thread.start()
        print(f"Dashboard running at http://{host}:{port}")

        return dashboard_thread

# Create HTML template for dashboard
if __name__ == "__main__":
    from main_trading_bot import QuotexTradingBot
    import asyncio

    bot = QuotexTradingBot()

    async def run_bot_and_dashboard():
        dashboard = TradingDashboard(bot)
        dashboard.run_dashboard(host="127.0.0.1", port=8050)

        try:
            await bot.start_trading()
        finally:
            bot.stop_trading()

    try:
        asyncio.run(run_bot_and_dashboard())
    except KeyboardInterrupt:
        print("Dashboard and bot stopped")
