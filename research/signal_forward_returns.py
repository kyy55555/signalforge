import ccxt


def ema(values, n):
    alpha = 2 / (n + 1)
    result = sum(values[:n]) / n
    for v in values[n:]:
        result = alpha * v + (1 - alpha) * result
    return result

def check_alignment(closes):
    price = closes[-1]
    if len(closes) < 50:
        return  "数据不够"
    ema10 = ema(closes, 10)
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)

    if price > ema10 > ema20 > ema50:
        return "多头排列"
    elif price < ema10 < ema20 < ema50:
        return "空头排列"
    else:
        return  "无"

okx = ccxt.okx()
okx.options["fetchOHLCV"]["timezone"] = "UTC+8"

symbol = "BTC/USDT:USDT"
candles = okx.fetch_ohlcv(symbol, "1d", limit=300)
candles = candles[:-1]
closes = [c[4] for c in candles]
print(len(closes), closes[-3:])

records = []

for i in range(100, len(closes) - 1):
    signal = check_alignment(closes[:i+1])
    ret = (closes[i+1] - closes[i]) / closes[i]
    records.append({"signal": signal, "ret": ret})

bulls_ret = []
for r in records:
    if r["signal"] == "多头排列":
        bulls_ret.append(r["ret"])

avg = sum(bulls_ret) / len(bulls_ret)

wins = 0
for s in bulls_ret:
    if s > 0:
        wins += 1
win_rate = wins / len(bulls_ret)

print(f"多头排列：{len(bulls_ret)} 次，平均 {avg:.2%}，胜率 {win_rate:.0%}")