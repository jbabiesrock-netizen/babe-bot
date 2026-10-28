"""
Trading Bot Dashboard - Real-time monitoring and visualization
Uses Flask and Plotly for web-based dashboard
"""

import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from flask import Flask, render_template, jsonify
import json
from datetime import datetime, timedelta
import threading
import time
from typing import Dict, List

app = Flask(__name__)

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
                    'timestamp': signal.timestamp.strftime('%H:%M:%S'),
                    'reasoning': signal.reasoning
                })
            return jsonify(signals_data)
        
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
        
        @app.route('/api/chart/<symbol>')
        def get_chart_data(symbol):
            """Get chart data for a symbol"""
            try:
                df = self.bot.price_data.get(symbol)
                if df is not None and len(df) > 0:
                    chart_data = []
                    for index, row in df.tail(100).iterrows():  # Last 100 candles
                        chart_data.append({
                            'time': index.strftime('%Y-%m-%d %H:%M:%S'),
                            'open': row['open'],
                            'high': row['high'],
                            'low': row['low'],
                            'close': row['close'],
                            'volume': row['volume']
                        })
                    return jsonify(chart_data)
            except Exception as e:
                print(f"Error getting chart data for {symbol}: {e}")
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
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Trading Bot Dashboard</title>
    <script src="https://cdn.plot.ly/plotly-latest.min.js"></script>
    <script src="https://code.jquery.com/jquery-3.6.0.min.js"></script>
    <style>
        body {
            font-family: Arial, sans-serif;
            margin: 0;
            padding: 20px;
            background-color: #1a1a1a;
            color: white;
        }
        .header {
            text-align: center;
            margin-bottom: 30px;
        }
        .metrics {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .metric-card {
            background: #2a2a2a;
            padding: 20px;
            border-radius: 8px;
            text-align: center;
            border: 1px solid #3a3a3a;
        }
        .metric-value {
            font-size: 24px;
            font-weight: bold;
            margin: 10px 0;
        }
        .metric-label {
            color: #888;
            font-size: 14px;
        }
        .positive {
            color: #00ff00;
        }
        .negative {
            color: #ff0000;
        }
        .signals-container {
            background: #2a2a2a;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }
        .signal-item {
            background: #3a3a3a;
            padding: 15px;
            margin: 10px 0;
            border-radius: 5px;
            border-left: 4px solid #00ff00;
        }
        .signal-sell {
            border-left-color: #ff0000;
        }
        .chart-container {
            background: #2a2a2a;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }
        .symbol-tabs {
            display: flex;
            margin-bottom: 20px;
        }
        .tab {
            background: #3a3a3a;
            padding: 10px 20px;
            margin-right: 5px;
            border-radius: 5px;
            cursor: pointer;
        }
        .tab.active {
            background: #00ff00;
            color: black;
        }
        #priceChart {
            height: 500px;
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>🤖 Trading Bot Dashboard</h1>
        <p>Real-time monitoring and performance metrics</p>
    </div>

    <div class="metrics">
        <div class="metric-card">
            <div class="metric-label">Total Balance</div>
            <div class="metric-value" id="totalBalance">$10,000.00</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Daily P&L</div>
            <div class="metric-value" id="dailyPnl">$0.00</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Win Rate</div>
            <div class="metric-value" id="winRate">0%</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Open Positions</div>
            <div class="metric-value" id="openPositions">0</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Total Trades</div>
            <div class="metric-value" id="totalTrades">0</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Max Drawdown</div>
            <div class="metric-value" id="maxDrawdown">0%</div>
        </div>
    </div>

    <div class="signals-container">
        <h2>📊 Latest Signals</h2>
        <div id="signalsList">
            <p>Loading signals...</p>
        </div>
    </div>

    <div class="chart-container">
        <h2>📈 Price Charts</h2>
        <div class="symbol-tabs">
            <div class="tab active" data-symbol="BTC/USDT">BTC/USDT</div>
            <div class="tab" data-symbol="ETH/USDT">ETH/USDT</div>
            <div class="tab" data-symbol="SOL/USDT">SOL/USDT</div>
            <div class="tab" data-symbol="XRP/USDT">XRP/USDT</div>
            <div class="tab" data-symbol="BNB/USDT">BNB/USDT</div>
        </div>
        <div id="priceChart"></div>
    </div>

    <script>
        let currentSymbol = 'BTC/USDT';
        
        function updateMetrics() {
            $.get('/api/performance', function(data) {
                $('#totalBalance').text('$' + data.total_balance.toFixed(2));
                
                const pnl = data.daily_pnl || 0;
                $('#dailyPnl').text('$' + pnl.toFixed(2));
                $('#dailyPnl').toggleClass('positive', pnl >= 0);
                $('#dailyPnl').toggleClass('negative', pnl < 0);
                
                $('#winRate').text((data.win_rate * 100).toFixed(1) + '%');
                $('#openPositions').text(data.open_positions);
                $('#totalTrades').text(data.total_trades);
                $('#maxDrawdown').text((data.max_drawdown * 100).toFixed(1) + '%');
            });
        }
        
        function updateSignals() {
            $.get('/api/signals', function(data) {
                let html = '';
                if (data.length === 0) {
                    html = '<p>No signals available</p>';
                } else {
                    data.forEach(signal => {
                        const signalClass = signal.type === 'SELL' ? 'signal-sell' : '';
                        html += `
                            <div class="signal-item ${signalClass}">
                                <strong>${signal.symbol}</strong> - 
                                <span style="color: ${signal.type === 'BUY' ? '#00ff00' : '#ff0000'}">
                                    ${signal.type}
                                </span><br>
                                <small>
                                    Strategy: ${signal.strategy} | 
                                    Confidence: ${(signal.confidence * 100).toFixed(0)}% | 
                                    Entry: $${signal.entry_price} | 
                                    Time: ${signal.timestamp}<br>
                                    ${signal.reasoning}
                                </small>
                            </div>
                        `;
                    });
                }
                $('#signalsList').html(html);
            });
        }
        
        function updateChart(symbol) {
            $.get(`/api/chart/${symbol}`, function(data) {
                if (data.length === 0) {
                    document.getElementById('priceChart').innerHTML = '<p>No chart data available</p>';
                    return;
                }
                
                const trace = {
                    x: data.map(d => d.time),
                    close: data.map(d => d.close),
                    high: data.map(d => d.high),
                    low: data.map(d => d.low),
                    open: data.map(d => d.open),
                    type: 'candlestick',
                    name: symbol
                };
                
                const volumeTrace = {
                    x: data.map(d => d.time),
                    y: data.map(d => d.volume),
                    type: 'bar',
                    name: 'Volume',
                    yaxis: 'y2',
                    opacity: 0.3
                };
                
                const layout = {
                    title: symbol + ' Price Chart',
                    yaxis: {title: 'Price'},
                    yaxis2: {
                        title: 'Volume',
                        overlaying: 'y',
                        side: 'right'
                    },
                    xaxis: {title: 'Time'},
                    template: 'plotly_dark',
                    height: 500
                };
                
                Plotly.newPlot('priceChart', [trace, volumeTrace], layout);
            });
        }
        
        // Tab switching
        $('.tab').click(function() {
            $('.tab').removeClass('active');
            $(this).addClass('active');
            currentSymbol = $(this).data('symbol');
            updateChart(currentSymbol);
        });
        
        // Auto-update
        setInterval(function() {
            updateMetrics();
            updateSignals();
            updateChart(currentSymbol);
        }, 5000);  // Update every 5 seconds
        
        // Initial load
        updateMetrics();
        updateSignals();
        updateChart(currentSymbol);
    </script>
</body>
</html>
"""

# Save HTML template
template_dir = 'templates'
import os
if not os.path.exists(template_dir):
    os.makedirs(template_dir)

with open(os.path.join(template_dir, 'dashboard.html'), 'w') as f:
    f.write(DASHBOARD_HTML)

if __name__ == "__main__":
    # Example usage
    from main_trading_bot import QuotexTradingBot
    
    # Initialize bot
    bot = QuotexTradingBot()
    
    # Create and run dashboard
    dashboard = TradingDashboard(bot)
    dashboard.run_dashboard()
    
    print("Dashboard is running at http://localhost:8050")
    print("Keep this terminal open to maintain the dashboard")
    
    # Keep the script running
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Dashboard stopped")