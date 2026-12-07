import os
import yfinance as yf

SYMBOLS = {
    "BTC": "BTC-USD", "ETH": "ETH-USD",
    "NVDA": "NVDA", "MU": "MU", "QQQ": "QQQ", "TSLA": "TSLA", "GOOGL": "GOOGL",
    "INTC": "INTC", "AMD": "AMD", "AAPL": "AAPL", "MRVL": "MRVL", "SPY": "SPY",
    "XAU": "GC=F", "XAG": "SI=F", "CL": "CL=F",
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)

for name, ticker in SYMBOLS.items():
    df = yf.download(ticker, period="max", interval="1d",
                     auto_adjust=True, multi_level_index=False, progress=False)
    path = os.path.join(DATA_DIR, f"{name}_1d.csv")
    df.to_csv(path)
    print(f"{name:5} {ticker:8} {len(df):6} 行  {df.index[0].date()} → {df.index[-1].date()}")