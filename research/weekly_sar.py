import os
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "..", "data")


def load_weekly(name):
    path = os.path.join(DATA_DIR, f"{name}_1d.csv")
    daily = pd.read_csv(path, index_col=0, parse_dates=True)
    weekly = daily.resample("W").agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    })
    weekly = weekly.dropna()
    if weekly.index[-1] > daily.index[-1]:
        weekly = weekly.iloc[:-1]
    return weekly


def parabolic_sar(df, step=0.02, max_step=0.2, use_close=True):
    high = df["High"].to_numpy()
    low = df["Low"].to_numpy()
    close = df["Close"].to_numpy()
    n = len(df)

    sar = np.full(n, np.nan)
    trend = np.zeros(n, dtype=int)

    up = close[1] > close[0]
    sar[0] = low[0] if up else high[0]
    ep = high[0] if up else low[0]
    af = step
    trend[0] = 1 if up else -1

    for i in range(1, n):
        new_sar = sar[i - 1] + af * (ep - sar[i - 1])
        if up:
            new_sar = min(new_sar, low[i - 1], low[max(i - 2, 0)])
            hit = close[i] < new_sar if use_close else low[i] < new_sar
            if hit:
                up = False
                new_sar = ep
                ep = low[i]
                af = step
            elif high[i] > ep:
                ep = high[i]
                af = min(af + step, max_step)
        else:
            new_sar = max(new_sar, high[i - 1], high[max(i - 2, 0)])
            hit = close[i] > new_sar if use_close else high[i] > new_sar
            if hit:
                up = True
                new_sar = ep
                ep = high[i]
                af = step
            elif low[i] < ep:
                ep = low[i]
                af = min(af + step, max_step)
        sar[i] = new_sar
        trend[i] = 1 if up else -1

    df = df.copy()
    df["sar"] = sar
    df["sar_trend"] = trend
    return df


if __name__ == "__main__":
    weekly = load_weekly("BTC")
    weekly = parabolic_sar(weekly)
    print(len(weekly), "根周线")
    print(weekly[["Close", "sar", "sar_trend"]].tail(10))