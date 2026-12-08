import os
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "..", "data")

# ===== 规则参数：定死，不要看完结果再回来调 =====
RISK_PER_TRADE = 0.02   # 每单止损最多亏账户的 2%
BREAKEVEN_AT = 0.02     # 浮盈超过 2%（不算杠杆）→ 止损移到开仓价 + 手续费，走了也不亏
TRAIL_AT = 0.05         # 浮盈超过 5%（不算杠杆）→ 回撤一半就止盈
TRAIL_GIVEBACK = 0.5    # "回撤一半"
MAX_NOTIONAL = 5.0      # 单笔仓位最多是账户的 5 倍
FEE = 0.0005            # 单边手续费 0.05%
LONG_ONLY = True    # True = 只做多，不做空
SPLIT_DATE = "2015-01-01"   # 前后两段分开看，检查策略是不是一直有效

SYMBOLS = ["BTC", "ETH", "NVDA", "MU", "QQQ", "TSLA", "GOOGL", "INTC",
           "AMD", "AAPL", "MRVL", "SPY", "XAU", "XAG", "CL"]


def load_daily(name):
    path = os.path.join(DATA_DIR, f"{name}_1d.csv")
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df = df[df["Low"] > 0]                      # 去掉原油 2020 年 4 月的负价格
    return df


def add_signals(df):
    # ----- 日线：MA20 和 EMA21 -----
    df["ma20"] = df["Close"].rolling(20).mean()
    df["ema21"] = df["Close"].ewm(span=21, adjust=False).mean()
    above = (df["Close"] > df["ma20"]) & (df["Close"] > df["ema21"])
    below = (df["Close"] < df["ma20"]) & (df["Close"] < df["ema21"])

    # ----- 周线：两连阳 / 两连阴，只用已经收完的周 -----
    weekly = df.resample("W").agg({"Open": "first", "Close": "last"}).dropna()
    up_week = weekly["Close"] > weekly["Open"]
    down_week = weekly["Close"] < weekly["Open"]
    two_up = (up_week & up_week.shift(1, fill_value=False)).astype(int)
    two_down = (down_week & down_week.shift(1, fill_value=False)).astype(int)
    df["weekly_bull"] = two_up.reindex(df.index, method="ffill").fillna(0) == 1
    df["weekly_bear"] = two_down.reindex(df.index, method="ffill").fillna(0) == 1

    # ----- 大小周期一致，并且是"刚刚变成一致"的那一天才开仓 -----
    long_ok = above & df["weekly_bull"]
    short_ok = below & df["weekly_bear"]
    df["long_signal"] = long_ok & ~long_ok.shift(1, fill_value=False)
    df["short_signal"] = short_ok & ~short_ok.shift(1, fill_value=False)
    if LONG_ONLY:
        df["short_signal"] = False

    # ----- 初始止损：两条均线里离价格更远的那条 -----
    df["long_stop"] = df[["ma20", "ema21"]].min(axis=1)
    df["short_stop"] = df[["ma20", "ema21"]].max(axis=1)
    return df


def backtest(df):
    o = df["Open"].to_numpy()
    h = df["High"].to_numpy()
    lo = df["Low"].to_numpy()
    c = df["Close"].to_numpy()
    long_sig = df["long_signal"].to_numpy()
    short_sig = df["short_signal"].to_numpy()
    long_stop = df["long_stop"].to_numpy()
    short_stop = df["short_stop"].to_numpy()
    dates = df.index
    n = len(df)

    trades = []
    i = 0
    while i < n - 1:
        if not (long_sig[i] or short_sig[i]):
            i += 1
            continue

        side = 1 if long_sig[i] else -1
        j = i + 1                                   # 信号日的第二天开盘进场
        entry = o[j]
        stop0 = long_stop[i] if side == 1 else short_stop[i]
        stop_dist = side * (entry - stop0) / entry
        if stop_dist <= 0:                          # 开盘已经跳过了止损位，不做
            i += 1
            continue
        size = min(RISK_PER_TRADE / stop_dist, MAX_NOTIONAL)

        peak = 0.0                                  # 到目前为止最大的浮盈（不算杠杆）
        exit_price, reason = None, "到期"
        while j < n:
            # 根据之前的最大浮盈，决定今天的止损在哪
            stop, kind = stop0, "止损"
            if peak >= TRAIL_AT:
                trail = entry * (1 + side * peak * (1 - TRAIL_GIVEBACK))
                stop, kind = trail, "回撤一半止盈"
            elif peak >= BREAKEVEN_AT:
                stop, kind = entry * (1 + side * 2 * FEE), "保本"   # 保本 = 开仓价 + 来回手续费

            if (side == 1 and o[j] <= stop) or (side == -1 and o[j] >= stop):
                exit_price, reason = o[j], kind     # 跳空越过止损：按开盘价走
                break
            if (side == 1 and lo[j] <= stop) or (side == -1 and h[j] >= stop):
                exit_price, reason = stop, kind     # 盘中碰到止损：按止损价走
                break

            favorable = (h[j] / entry - 1) if side == 1 else (1 - lo[j] / entry)
            peak = max(peak, favorable)
            j += 1

        if exit_price is None:                      # 数据结束还没走，按最后收盘价算
            j = n - 1
            exit_price = c[j]

        pnl = side * (exit_price / entry - 1) * size - 2 * FEE * size
        trades.append({
            "entry_date": dates[i + 1],
            "exit_date": dates[j],
            "side": "多" if side == 1 else "空",
            "days": j - i,
            "reason": reason,
            "pnl": pnl,                              # 占账户的比例：0.04 = 赚了账户的 4%
        })
        i = j + 1                                   # 平仓后才找下一个信号

    return pd.DataFrame(trades)


def per_year(trades, start, end):
    part = trades[(trades["entry_date"] >= start) & (trades["entry_date"] < end)]
    if part.empty:
        return None
    years = max((min(end, trades["exit_date"].max()) - max(start, trades["entry_date"].min())).days / 365, 1)
    return part["pnl"].sum() / years


def summarize(name, trades):
    if trades.empty:
        return {"品种": name, "交易": 0}
    wins = trades[trades["pnl"] > 0]
    gross_loss = -trades.loc[trades["pnl"] <= 0, "pnl"].sum()
    equity = trades["pnl"].cumsum()
    first, last = trades["entry_date"].min(), trades["exit_date"].max()
    split = pd.Timestamp(SPLIT_DATE)
    years = max((last - first).days / 365, 1)
    before = per_year(trades, first, split)
    after = per_year(trades, split, last + pd.Timedelta(days=1))
    return {
        "品种": name,
        "交易": len(trades),
        "年数": round(years),
        "胜率": f"{len(wins) / len(trades):.0%}",
        "每年": trades["pnl"].sum() / years,
        f"{SPLIT_DATE[:4]}前每年": f"{before:+.1%}" if before is not None else "-",
        f"{SPLIT_DATE[:4]}后每年": f"{after:+.1%}" if after is not None else "-",
        "做多": f"{trades.loc[trades['side'] == '多', 'pnl'].sum():+.0%}",
        "做空": f"{trades.loc[trades['side'] == '空', 'pnl'].sum():+.0%}",
        "盈亏因子": round(wins["pnl"].sum() / gross_loss, 2) if gross_loss > 0 else None,
        "最大回撤": f"{(equity - equity.cummax()).min():.0%}",
    }


if __name__ == "__main__":
    rows, all_trades = [], []
    for name in SYMBOLS:
        df = add_signals(load_daily(name))
        trades = backtest(df)
        trades["symbol"] = name
        all_trades.append(trades)
        rows.append(summarize(name, trades))

    table = pd.DataFrame(rows)
    annual_sum = table["每年"].sum()
    table["每年"] = table["每年"].map(lambda x: f"{x:+.1%}")
    pd.set_option("display.width", 220)
    print(table.to_string(index=False))

    total = pd.concat(all_trades)
    wins = total[total["pnl"] > 0]
    gross_loss = -total.loc[total["pnl"] <= 0, "pnl"].sum()
    print()
    print(f"全部 {len(total)} 笔：胜率 {len(wins) / len(total):.0%}，"
          f"盈亏因子 {wins['pnl'].sum() / gross_loss:.2f}，"
          f"做多 {total.loc[total['side'] == '多', 'pnl'].sum():+.0%}，"
          f"做空 {total.loc[total['side'] == '空', 'pnl'].sum():+.0%}")
    print(f"15 个品种'每年'加起来：{annual_sum:+.1%}（假设同时做全部品种、每单都亏 2%，没考虑同时持仓的总风险）")
    print()
    print("离场原因：")
    print(total.groupby("reason")["pnl"].agg(["count", "mean", "sum"]).round(3))