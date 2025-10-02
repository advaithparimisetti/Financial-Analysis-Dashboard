# Financial Analysis Backend API
# This runs your exact Python code as web API endpoints

import warnings
warnings.filterwarnings("ignore")

from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import json
import base64
import io
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')  # Use non-interactive backend
import matplotlib.pyplot as plt
import seaborn as sns

# Your imports - exactly as in your code
import yfinance as yf
import math
from ta.volatility import BollingerBands
from ta.momentum import RSIIndicator
from ta.trend import SMAIndicator
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_squared_error
from sklearn.preprocessing import MinMaxScaler
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import LSTM, Dense
from tensorflow.keras.callbacks import EarlyStopping

# Initialize FastAPI app
app = FastAPI(title="Financial Analysis API", description="Live stock analysis with ML and portfolio optimization")

# Enable CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify your frontend domains
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Set styling
sns.set_style("whitegrid")

# Request models
class AnalysisRequest(BaseModel):
    ticker: str
    portfolio: str
    peers: str
    period: str = "1y"
    interval: str = "1d"
    rebalance: str = "M"
    txn_cost: float = 0.001
    slippage: float = 0.0005
    mc_method: str = "gbm"
    mc_sims: int = 1000
    mc_horizon: int = 252
    rf_trees: int = 200
    lstm_epochs: int = 6

# YOUR EXACT UTILITY FUNCTIONS (unchanged)
def ensure_series(x):
    if isinstance(x, pd.DataFrame):
        if x.shape[1] >= 1:
            return x.iloc[:,0]
    try:
        return x.squeeze()
    except Exception:
        return x

def safe_download(ticker, period="1y", interval="1d"):
    """Download price data; return df or None. Ensures Close is 1D."""
    try:
        df = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=True)
    except Exception as e:
        print(f"[{ticker}] download error: {e}")
        return None
    if df is None or df.empty:
        print(f"[{ticker}] no data (period={period}, interval={interval})")
        return None
    # prefer Adj Close if present
    if "Adj Close" in df.columns:
        df["Close"] = df["Adj Close"]
    if "Close" not in df.columns:
        print(f"[{ticker}] no Close column")
        return None
    df["Close"] = ensure_series(df["Close"]).astype(float)
    df = df.dropna()
    if df.empty:
        print(f"[{ticker}] no usable rows after cleaning")
        return None
    return df

def compute_bollinger(close, window=20, dev=2):
    mid = close.rolling(window).mean()
    sd = close.rolling(window).std()
    upper = mid + dev * sd
    lower = mid - dev * sd
    return ensure_series(mid), ensure_series(upper), ensure_series(lower)

def calc_rsi(close, period=14):
    close = ensure_series(close).astype(float)
    delta = close.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    ma_up = up.ewm(alpha=1/period, adjust=False).mean()
    ma_down = down.ewm(alpha=1/period, adjust=False).mean()
    rs = ma_up / ma_down
    rsi = 100 - (100 / (1 + rs))
    rsi.name = "RSI"
    return rsi

def compute_macd(close, fast=12, slow=26, signal=9):
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    macd_signal = macd.ewm(span=signal, adjust=False).mean()
    hist = macd - macd_signal
    return ensure_series(macd), ensure_series(macd_signal), ensure_series(hist)

def fetch_fundamentals(ticker):
    try:
        info = yf.Ticker(ticker).info
    except Exception:
        return {}
    return {
        "Name": info.get("shortName"),
        "Sector": info.get("sector"),
        "Industry": info.get("industry"),
        "MarketCap": info.get("marketCap"),
        "PE": info.get("trailingPE"),
        "ForwardPE": info.get("forwardPE"),
        "EPS": info.get("trailingEps"),
        "ROE": info.get("returnOnEquity"),
        "Debt/Equity": info.get("debtToEquity"),
        "CurrentRatio": info.get("currentRatio"),
        "DividendYield": info.get("dividendYield"),
        "Beta": info.get("beta"),
        "52WHigh": info.get("fiftyTwoWeekHigh"),
        "52WLow": info.get("fiftyTwoWeekLow")
    }

# YOUR EXACT ANALYSIS FUNCTIONS (adapted for API)
def analyze_and_plot_ticker(ticker, period="1y", interval="1d"):
    df = safe_download(ticker, period=period, interval=interval)
    if df is None:
        return None, None
    
    # Indicators
    df["SMA50"] = ensure_series(df["Close"].rolling(50).mean())
    df["SMA200"] = ensure_series(df["Close"].rolling(200).mean())
    df["BB_MID"], df["BB_High"], df["BB_Low"] = compute_bollinger(df["Close"], window=20, dev=2)
    df["RSI"] = calc_rsi(df["Close"], period=14)
    df["MACD"], df["MACD_signal"], df["MACD_hist"] = compute_macd(df["Close"])
    
    # Signal: default 0 (neutral). 1 = buy bias, -1 = sell bias
    df["Signal"] = 0
    try:
        mask_buy = (df["SMA50"] > df["SMA200"]) & (df["RSI"] < 70)
        mask_sell = (df["SMA50"] < df["SMA200"]) & (df["RSI"] > 30)
        df.loc[mask_buy, "Signal"] = 1
        df.loc[mask_sell, "Signal"] = -1
    except Exception:
        df["Signal"] = 0

    fundamentals = fetch_fundamentals(ticker)

    # Generate plot
    fig, (ax1, ax2) = plt.subplots(2,1, figsize=(14,8), gridspec_kw={"height_ratios":[3,1]}, sharex=True)
    ax1.plot(df.index, df["Close"], label="Close", color="tab:blue")
    ax1.plot(df.index, df["SMA50"], label="SMA50", color="orange")
    ax1.plot(df.index, df["SMA200"], label="SMA200", color="purple")
    if "BB_High" in df and "BB_Low" in df:
        ax1.plot(df.index, df["BB_High"], linestyle="--", color="grey", alpha=0.6)
        ax1.plot(df.index, df["BB_Low"], linestyle="--", color="grey", alpha=0.6)
    buys = df[df["Signal"]==1]
    sells = df[df["Signal"]==-1]
    if not buys.empty:
        ax1.scatter(buys.index, buys["Close"], marker="^", color="green", s=60, label="Buy")
    if not sells.empty:
        ax1.scatter(sells.index, sells["Close"], marker="v", color="red", s=60, label="Sell")
    ax1.set_title(f"{ticker} Price & Indicators")
    ax1.legend()

    ax2.plot(df.index, df["RSI"], label="RSI", color="magenta")
    ax2.axhline(70, color="red", linestyle="--", linewidth=1)
    ax2.axhline(50, color="grey", linestyle="--", linewidth=0.8)
    ax2.axhline(30, color="green", linestyle="--", linewidth=1)
    ax2.set_ylim(-5, 105)
    ax2.set_title("RSI")
    ax2.legend()
    plt.tight_layout()
    
    # Convert plot to base64 string
    buffer = io.BytesIO()
    plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
    buffer.seek(0)
    plot_data = base64.b64encode(buffer.read()).decode('utf-8')
    plt.close()

    return df, fundamentals, plot_data

# Helper function to create supervised ML data
def create_supervised(series, window):
    arr = np.array(series).reshape(-1)
    X, y = [], []
    for i in range(len(arr) - window):
        X.append(arr[i:i+window])
        y.append(arr[i+window])
    return np.array(X), np.array(y)

# ML forecasting function
def ml_forecasts_for_ticker(df, ticker, window=10, rf_trees=200, lstm_epochs=6):
    series = df["Close"].dropna()
    if len(series) < window + 10:
        return {"error": f"Not enough data for ML (need > {window+10} points)."}
    
    X, y = create_supervised(series, window)
    split = int(0.8 * len(X))
    X_train, X_test = X[:split], X[split:]
    y_train, y_test = y[:split], y[split:]

    results = {}

    # RandomForest
    try:
        rf = RandomForestRegressor(n_estimators=rf_trees, random_state=42)
        rf.fit(X_train, y_train)
        pred_rf = rf.predict(X_test)
        rmse_rf = math.sqrt(mean_squared_error(y_test, pred_rf))
        results["rf_rmse"] = rmse_rf
        results["rf_predictions"] = pred_rf.tolist()
    except Exception as e:
        results["rf_error"] = str(e)

    # LSTM
    try:
        scaler = MinMaxScaler()
        series_scaled = scaler.fit_transform(series.values.reshape(-1,1)).reshape(-1)
        Xs, ys = [], []
        for i in range(len(series_scaled) - window):
            Xs.append(series_scaled[i:i+window])
            ys.append(series_scaled[i+window])
        Xs, ys = np.array(Xs), np.array(ys)
        split2 = int(0.8 * len(Xs))
        if len(Xs) < 5:
            results["lstm_error"] = "Not enough sequence samples for LSTM."
        else:
            Xl_train, Xl_test = Xs[:split2], Xs[split2:]
            yl_train, yl_test = ys[:split2], ys[split2:]
            # reshape for LSTM
            Xl_train = Xl_train.reshape((Xl_train.shape[0], Xl_train.shape[1], 1))
            Xl_test = Xl_test.reshape((Xl_test.shape[0], Xl_test.shape[1], 1))
            model = Sequential([LSTM(64, input_shape=(window,1)), Dense(1)])
            model.compile(optimizer="adam", loss="mse")
            es = EarlyStopping(monitor="loss", patience=3, restore_best_weights=True)
            model.fit(Xl_train, yl_train, epochs=lstm_epochs, batch_size=32, verbose=0, callbacks=[es])
            pred_lstm_scaled = model.predict(Xl_test).squeeze()
            # inverse transform scaled preds and test targets
            pred_lstm = scaler.inverse_transform(pred_lstm_scaled.reshape(-1,1)).reshape(-1)
            y_test_actual = scaler.inverse_transform(yl_test.reshape(-1,1)).reshape(-1)
            rmse_lstm = math.sqrt(mean_squared_error(y_test_actual, pred_lstm))
            results["lstm_rmse"] = rmse_lstm
            results["lstm_predictions"] = pred_lstm.tolist()
            results["actual_test"] = y_test_actual.tolist()
    except Exception as e:
        results["lstm_error"] = str(e)

    # Generate ML comparison plot
    try:
        if "rf_predictions" in results and "lstm_predictions" in results and "actual_test" in results:
            idx = np.arange(len(results["actual_test"]))
            plt.figure(figsize=(12,4))
            plt.plot(idx, results["actual_test"], label="Actual", lw=1.2)
            plt.plot(idx, results["rf_predictions"][:len(results["actual_test"])], label="RF pred", alpha=0.9)
            plt.plot(idx, results["lstm_predictions"], label="LSTM pred", alpha=0.9)
            plt.title(f"{ticker} - Actual vs Predictions (test set)")
            plt.legend()
            
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
            buffer.seek(0)
            results["ml_plot"] = base64.b64encode(buffer.read()).decode('utf-8')
            plt.close()
    except Exception as e:
        results["plot_error"] = str(e)

    return results

# Portfolio functions
def build_returns_and_prices(tickers, period="1y", interval="1d"):
    price_store = {}
    returns_store = {}
    for t in tickers:
        df = safe_download(t, period=period, interval=interval)
        if df is None:
            continue
        price_store[t] = df
        ret = df["Close"].pct_change().dropna()
        returns_store[t] = ensure_series(ret)
    if len(returns_store) == 0:
        return None, None
    returns_df = pd.DataFrame(returns_store).dropna()
    return returns_df, price_store

def optimal_weights_meanvar(returns_df):
    mu = returns_df.mean()
    cov = returns_df.cov()
    inv_cov = np.linalg.pinv(cov.values)
    ones = np.ones(len(mu))
    mu_vals = mu.values
    denom = ones @ inv_cov @ mu_vals
    if denom == 0 or np.isnan(denom):
        w = np.repeat(1/len(mu_vals), len(mu_vals))
    else:
        w = inv_cov @ mu_vals / denom
        w = np.clip(w, 0, None)
        if w.sum() == 0:
            w = np.repeat(1/len(mu_vals), len(mu_vals))
        else:
            w = w / w.sum()
    return np.array(w)

def portfolio_backtest(returns_df, weights, txn_cost=0.001, slippage=0.0005):
    weights = np.array(weights)
    # compute daily returns assuming static weights (for simplicity)
    daily_rets = (returns_df * weights).sum(axis=1)
    equity = (1 + daily_rets).cumprod()
    drawdown = equity / equity.cummax() - 1
    ann_return = daily_rets.mean() * 252
    ann_vol = daily_rets.std() * math.sqrt(252)
    sharpe = ann_return / ann_vol if ann_vol != 0 else np.nan
    return daily_rets, equity, drawdown, sharpe

# Monte Carlo functions
def monte_carlo_gbm(S0, mu, sigma, days, sims):
    rng = np.random.default_rng()
    paths = np.zeros((days+1, sims))
    paths[0] = S0
    dt = 1.0
    for t in range(1, days+1):
        z = rng.normal(0,1,sims)
        paths[t] = paths[t-1] * np.exp((mu - 0.5*sigma**2)*dt + sigma*math.sqrt(dt)*z)
    return paths

# API ENDPOINTS

@app.post("/api/analyze-ticker")
async def analyze_ticker_endpoint(request: AnalysisRequest):
    """Analyze individual ticker with technical indicators and fundamentals"""
    try:
        ticker = request.ticker.upper().strip()
        df, fundamentals, plot = analyze_and_plot_ticker(ticker, request.period, request.interval)
        
        if df is None:
            raise HTTPException(status_code=404, detail=f"No data found for ticker {ticker}")
        
        # Prepare response data
        response_data = {
            "ticker": ticker,
            "fundamentals": fundamentals,
            "chart": plot,
            "latest_price": float(df["Close"].iloc[-1]),
            "latest_rsi": float(df["RSI"].iloc[-1]) if not pd.isna(df["RSI"].iloc[-1]) else None,
            "signal": int(df["Signal"].iloc[-1]),
            "data_points": len(df),
            "date_range": {
                "start": df.index[0].strftime("%Y-%m-%d"),
                "end": df.index[-1].strftime("%Y-%m-%d")
            }
        }
        
        return response_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis error: {str(e)}")

@app.post("/api/ml-forecasts")
async def ml_forecasts_endpoint(request: AnalysisRequest):
    """Run ML forecasting on ticker"""
    try:
        ticker = request.ticker.upper().strip()
        df = safe_download(ticker, request.period, request.interval)
        
        if df is None:
            raise HTTPException(status_code=404, detail=f"No data found for ticker {ticker}")
        
        results = ml_forecasts_for_ticker(df, ticker, window=10, rf_trees=request.rf_trees, lstm_epochs=request.lstm_epochs)
        results["ticker"] = ticker
        
        return results
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ML forecasting error: {str(e)}")

@app.post("/api/portfolio-analysis")
async def portfolio_analysis_endpoint(request: AnalysisRequest):
    """Portfolio optimization and backtesting"""
    try:
        tickers = [t.strip().upper() for t in request.portfolio.split(",") if t.strip()]
        if len(tickers) == 0:
            raise HTTPException(status_code=400, detail="No valid tickers provided")
        
        returns_df, price_data = build_returns_and_prices(tickers, request.period, request.interval)
        
        if returns_df is None:
            raise HTTPException(status_code=404, detail="No valid returns data found")
        
        # Optimize weights
        weights = optimal_weights_meanvar(returns_df)
        
        # Backtest
        daily_rets, equity, drawdown, sharpe = portfolio_backtest(returns_df, weights, request.txn_cost, request.slippage)
        
        # Create equity curve plot
        plt.figure(figsize=(12,6))
        plt.plot(equity.index, equity.values, color='green', linewidth=2)
        plt.title("Portfolio Equity Curve")
        plt.ylabel("Cumulative Returns")
        plt.grid(True, alpha=0.3)
        
        buffer = io.BytesIO()
        plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
        buffer.seek(0)
        equity_plot = base64.b64encode(buffer.read()).decode('utf-8')
        plt.close()
        
        # Create drawdown plot
        plt.figure(figsize=(12,4))
        plt.fill_between(drawdown.index, drawdown.values, 0, color='red', alpha=0.3)
        plt.plot(drawdown.index, drawdown.values, color='red', linewidth=1)
        plt.title("Portfolio Drawdown")
        plt.ylabel("Drawdown %")
        plt.grid(True, alpha=0.3)
        
        buffer = io.BytesIO()
        plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
        buffer.seek(0)
        drawdown_plot = base64.b64encode(buffer.read()).decode('utf-8')
        plt.close()
        
        # Prepare response
        response_data = {
            "tickers": tickers,
            "weights": dict(zip(tickers, weights.tolist())),
            "metrics": {
                "sharpe_ratio": float(sharpe) if not np.isnan(sharpe) else None,
                "annual_return": float(daily_rets.mean() * 252),
                "annual_volatility": float(daily_rets.std() * math.sqrt(252)),
                "max_drawdown": float(drawdown.min()),
                "final_equity": float(equity.iloc[-1])
            },
            "charts": {
                "equity_curve": equity_plot,
                "drawdown": drawdown_plot
            }
        }
        
        return response_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Portfolio analysis error: {str(e)}")

@app.post("/api/peer-comparison")
async def peer_comparison_endpoint(request: AnalysisRequest):
    """Compare main ticker with peers"""
    try:
        main_ticker = request.ticker.upper().strip()
        peers = [p.strip().upper() for p in request.peers.split(",") if p.strip()]
        all_tickers = [main_ticker] + [p for p in peers if p != main_ticker]
        
        # Collect fundamentals
        fundamentals_data = []
        price_data = {}
        
        for ticker in all_tickers:
            fund = fetch_fundamentals(ticker)
            fund["Ticker"] = ticker
            fundamentals_data.append(fund)
            
            df = safe_download(ticker, request.period, request.interval)
            if df is not None:
                price_data[ticker] = df["Close"]
        
        # Create correlation heatmap if we have price data
        correlation_plot = None
        performance_plot = None
        
        if len(price_data) >= 2:
            prices_df = pd.DataFrame(price_data).dropna()
            returns_df = prices_df.pct_change().dropna()
            corr = returns_df.corr()
            
            # Correlation heatmap
            plt.figure(figsize=(8,6))
            sns.heatmap(corr, annot=True, cmap="RdYlGn", center=0, cbar_kws={'label': 'Correlation'})
            plt.title("Peer Returns Correlation")
            
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
            buffer.seek(0)
            correlation_plot = base64.b64encode(buffer.read()).decode('utf-8')
            plt.close()
            
            # Relative performance
            normalized = prices_df / prices_df.iloc[0]
            plt.figure(figsize=(12,6))
            for col in normalized.columns:
                plt.plot(normalized.index, normalized[col], label=col, linewidth=2)
            plt.title("Relative Performance (normalized to 1.0)")
            plt.ylabel("Normalized Price")
            plt.legend()
            plt.grid(True, alpha=0.3)
            
            buffer = io.BytesIO()
            plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
            buffer.seek(0)
            performance_plot = base64.b64encode(buffer.read()).decode('utf-8')
            plt.close()
        
        response_data = {
            "main_ticker": main_ticker,
            "peers": peers,
            "fundamentals": fundamentals_data,
            "charts": {
                "correlation": correlation_plot,
                "performance": performance_plot
            }
        }
        
        return response_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Peer comparison error: {str(e)}")

@app.post("/api/monte-carlo")
async def monte_carlo_endpoint(request: AnalysisRequest):
    """Monte Carlo price simulation"""
    try:
        ticker = request.ticker.upper().strip()
        df = safe_download(ticker, request.period, request.interval)
        
        if df is None:
            raise HTTPException(status_code=404, detail=f"No data found for ticker {ticker}")
        
        close = df["Close"]
        last_price = float(close.iloc[-1])
        log_returns = np.log(1 + close.pct_change().dropna())
        mu, sigma = float(log_returns.mean()), float(log_returns.std())
        
        # Run Monte Carlo simulation
        paths = monte_carlo_gbm(last_price, mu, sigma, request.mc_horizon, request.mc_sims)
        final_prices = paths[-1, :]
        
        # Calculate statistics
        percentiles = np.percentile(final_prices, [5, 25, 50, 75, 95])
        
        # Create simulation plot (sample paths)
        plt.figure(figsize=(12,8))
        sample_indices = np.random.choice(request.mc_sims, min(200, request.mc_sims), replace=False)
        for i in sample_indices:
            plt.plot(paths[:, i], alpha=0.05, color='blue')
        plt.title(f"Monte Carlo Price Simulation - {ticker} ({request.mc_sims} paths)")
        plt.ylabel("Price ($)")
        plt.xlabel("Days")
        plt.grid(True, alpha=0.3)
        
        buffer = io.BytesIO()
        plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
        buffer.seek(0)
        simulation_plot = base64.b64encode(buffer.read()).decode('utf-8')
        plt.close()
        
        # Create distribution plot
        plt.figure(figsize=(10,6))
        plt.hist(final_prices, bins=50, density=True, alpha=0.7, color='green')
        plt.axvline(last_price, color='red', linestyle='--', linewidth=2, label=f'Current Price: ${last_price:.2f}')
        plt.axvline(percentiles[2], color='orange', linestyle='--', linewidth=2, label=f'Median: ${percentiles[2]:.2f}')
        plt.title("Final Price Distribution")
        plt.xlabel("Price ($)")
        plt.ylabel("Density")
        plt.legend()
        plt.grid(True, alpha=0.3)
        
        buffer = io.BytesIO()
        plt.savefig(buffer, format='png', dpi=100, bbox_inches='tight')
        buffer.seek(0)
        distribution_plot = base64.b64encode(buffer.read()).decode('utf-8')
        plt.close()
        
        response_data = {
            "ticker": ticker,
            "current_price": last_price,
            "parameters": {
                "mu": mu,
                "sigma": sigma,
                "simulations": request.mc_sims,
                "horizon_days": request.mc_horizon
            },
            "results": {
                "percentile_5": float(percentiles[0]),
                "percentile_25": float(percentiles[1]),
                "median": float(percentiles[2]),
                "percentile_75": float(percentiles[3]),
                "percentile_95": float(percentiles[4]),
                "mean": float(np.mean(final_prices)),
                "std": float(np.std(final_prices))
            },
            "charts": {
                "simulation": simulation_plot,
                "distribution": distribution_plot
            }
        }
        
        return response_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Monte Carlo simulation error: {str(e)}")

@app.get("/api/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "message": "Financial Analysis API is running"}

@app.get("/")
async def root():
    """Root endpoint with API information"""
    return {
        "message": "Financial Analysis API",
        "version": "1.0.0",
        "endpoints": [
            "/api/analyze-ticker",
            "/api/ml-forecasts", 
            "/api/portfolio-analysis",
            "/api/peer-comparison",
            "/api/monte-carlo",
            "/api/health"
        ]
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)