import ccxt
import os
import csv
import time
import requests
import traceback
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta

load_dotenv()
TOKEN = os.getenv("TELEGRAM_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OPEN_KEY = {"utc8": "sodUtc8", "utc0": "sodUtc0", "24h": "open24h"}


# ===== 纯计算函数：不依赖任何设置，留在类外面 =====

def send_telegram(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = {"chat_id": CHAT_ID, "text": text}
    try:
        response = requests.post(url, data=data, timeout=10)
    except requests.RequestException as e:
        print("Telegram 发送失败：网络连不上（", type(e).__name__, "）")
        return
    if response.status_code != 200:
        print("Telegram 发送失败：", response.status_code)


def ma(values, n):
    return sum(values[-n:]) / n


def ema(values, n):
    alpha = 2 / (n + 1)
    result = sum(values[:n]) / n
    for v in values[n:]:
        result = alpha * v + (1 - alpha) * result
    return result


def check_trend(closes, highs, lows):
    if len(closes) < 21:
        return "根数不够"
    ma20 = ma(closes, 20)
    recent_high = max(highs[-21:-1])
    recent_low = min(lows[-21:-1])
    price = closes[-1]
    if price > ma20 and price > recent_high:
        return "多头突破"
    elif price < ma20 and price < recent_low:
        return "空头跌破"
    elif price > ma20:
        return "偏多"
    else:
        return "偏空或震荡"


def check_alignment(closes):
    if len(closes) < 50:
        return "数据不够"
    price = closes[-1]
    ema10 = ema(closes, 10)
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    if price > ema10 > ema20 > ema50:
        return "多头排列"
    elif price < ema10 < ema20 < ema50:
        return "空头排列"
    else:
        return "无"


def fmt(coins):
    if not coins:
        return "无"
    return ", ".join(coins)


def build_message(groups):
    strong_bull = []
    for coin in groups["多头突破"]:
        if coin in groups["多头排列"]:
            strong_bull.append(coin)

    strong_bear = []
    for coin in groups["空头跌破"]:
        if coin in groups["空头排列"]:
            strong_bear.append(coin)

    lines = ["扫描结果", "强多头：" + fmt(strong_bull), "强空头：" + fmt(strong_bear)]
    for signal, coins in groups.items():
        lines.append(signal + "：" + fmt(coins))
    return "\n".join(lines)


# ===== 扫描器类：需要用到设置的都在这里 =====

class Scanner:
    def __init__(self, min_vol=50, tz="utc8", log_file="scan_log.csv", watchlist_file=None):
        self.min_vol = min_vol
        self.open_key = OPEN_KEY[tz]
        self.log_file = os.path.join(BASE_DIR, log_file)
        self.okx = ccxt.okx()
        self.okx.options["fetchOHLCV"]["timezone"] = "UTC+8"
        self.watchlist_file = watchlist_file

    def get_liquid(self):
        markets = self.okx.load_markets()
        symbols = []
        for s, m in markets.items():
            if m["swap"] and m["quote"] == "USDT":
                symbols.append(s)

        tickers = self.okx.fetch_tickers(symbols)
        liquid = []
        for symbol, t in tickers.items():
            if not t["info"].get(self.open_key):
                continue
            size = markets[symbol]["contractSize"]
            vol = t["last"] * size * t["baseVolume"] / 1_000_000
            if vol >= self.min_vol:
                liquid.append(symbol.split("/")[0])
        return liquid

    def get_watchlist(self):
        path = os.path.join(BASE_DIR, self.watchlist_file)
        coins = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip().upper()
                if line and not line.startswith("#"):
                    coins.append(line)
        return coins

    def get_coins(self):
        if self.watchlist_file:
            return self.get_watchlist()
        return self.get_liquid()

    def get_candles(self, symbol):
        candles = self.okx.fetch_ohlcv(symbol, timeframe="1d", limit=300)
        candles = candles[:-1]
        closes = [c[4] for c in candles]
        highs = [c[2] for c in candles]
        lows = [c[3] for c in candles]
        return closes, highs, lows

    def scan(self):
        breakout_up = []
        breakout_down = []
        bull_align = []
        bear_align = []

        for coin in self.get_coins():
            symbol = coin + "/USDT:USDT"
            try:
                closes, highs, lows = self.get_candles(symbol)
            except ccxt.BadSymbol:
                print(f"跳过 {coin}：OKX 上没有这个合约")
                continue
            result = check_trend(closes, highs, lows)
            align = check_alignment(closes)

            if result == "多头突破":
                breakout_up.append(coin)
            elif result == "空头跌破":
                breakout_down.append(coin)

            if align == "多头排列":
                bull_align.append(coin)
            elif align == "空头排列":
                bear_align.append(coin)

        return {
            "多头突破": breakout_up,
            "空头跌破": breakout_down,
            "多头排列": bull_align,
            "空头排列": bear_align,
        }
    def save_log(self, groups):
        now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
        rows = []
        for signal, coins in groups.items():
            for coin in coins:
                rows.append([now, coin, signal])

        file_exists = os.path.exists(self.log_file)
        with open(self.log_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(["time", "symbol", "signal"])
            writer.writerows(rows)

    def run(self):
        groups = self.scan()
        print(groups)
        self.save_log(groups)
        send_telegram(build_message(groups))


if __name__ == "__main__":
    scanner = Scanner(watchlist_file="watchlist.txt")
    while True:
        try:
            scanner.run()
        except Exception as e:
            traceback.print_exc()
            send_telegram(f"扫描器出错了：{type(e).__name__}: {e}")
        time.sleep(4 * 60 * 60)