from datetime import timedelta

from freqtrade.strategy import IStrategy, informative, stoploss_from_absolute
from pandas import DataFrame


class MaTrendStrategy(IStrategy):
    INTERFACE_VERSION = 3

    timeframe = "1d"
    can_short = True
    startup_candle_count = 60

    minimal_roi = {"0": 100}        # 不用固定止盈，靠下面的保本和回撤止盈
    stoploss = -0.75                # 保底：5 倍杠杆下约等于价格反向 15%，正常碰不到
    use_custom_stoploss = True

    # ===== 规则参数：跟回测完全一致 =====
    RISK_PER_TRADE = 0.02           # 每单止损最多亏账户的 2%
    BREAKEVEN_AT = 0.02             # 浮盈 2% → 保本（开仓价 + 手续费）
    TRAIL_AT = 0.05                 # 浮盈 5% → 回撤一半止盈
    TRAIL_GIVEBACK = 0.5
    FEE = 0.0005
    LEVERAGE = 5.0
    MAX_NOTIONAL = 5.0              # 单笔仓位最多是账户的 5 倍
    MAX_STOP_DIST = 0.15            # 止损超过 15% 的不做，防止还没止损就先爆仓
    SHORT_PAIRS = {"BTC/USDT:USDT", "ETH/USDT:USDT", "XAG/USDT:USDT"}   # 只有这几个能做空

    @informative("1w")
    def populate_indicators_1w(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        up = dataframe["close"] > dataframe["open"]
        down = dataframe["close"] < dataframe["open"]
        dataframe["two_up"] = (up & up.shift(1, fill_value=False)).astype(int)
        dataframe["two_down"] = (down & down.shift(1, fill_value=False)).astype(int)
        return dataframe

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ma20"] = dataframe["close"].rolling(20).mean()
        dataframe["ema21"] = dataframe["close"].ewm(span=21, adjust=False).mean()
        dataframe["long_stop"] = dataframe[["ma20", "ema21"]].min(axis=1)
        dataframe["short_stop"] = dataframe[["ma20", "ema21"]].max(axis=1)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        above = (dataframe["close"] > dataframe["ma20"]) & (dataframe["close"] > dataframe["ema21"])
        below = (dataframe["close"] < dataframe["ma20"]) & (dataframe["close"] < dataframe["ema21"])

        long_ok = above & (dataframe["two_up_1w"] == 1)
        short_ok = below & (dataframe["two_down_1w"] == 1)

        long_dist = (dataframe["close"] - dataframe["long_stop"]) / dataframe["close"]
        short_dist = (dataframe["short_stop"] - dataframe["close"]) / dataframe["close"]

        dataframe.loc[
            long_ok & ~long_ok.shift(1, fill_value=False) & (long_dist <= self.MAX_STOP_DIST),
            ["enter_long", "enter_tag"]
        ] = (1, "ma_long")

        if metadata["pair"] in self.SHORT_PAIRS:
            dataframe.loc[
                short_ok & ~short_ok.shift(1, fill_value=False) & (short_dist <= self.MAX_STOP_DIST),
                ["enter_short", "enter_tag"]
            ] = (1, "ma_short")

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe            # 不用信号离场，全部交给止损、保本、回撤止盈

    def custom_stoploss(self, pair, trade, current_time, current_rate,
                        current_profit, after_fill, **kwargs):
        side = -1 if trade.is_short else 1
        entry = trade.open_rate
        if side == 1:
            peak = trade.max_rate / entry - 1
        else:
            peak = 1 - trade.min_rate / entry

        if peak >= self.TRAIL_AT:
            stop_price = entry * (1 + side * peak * (1 - self.TRAIL_GIVEBACK))
        elif peak >= self.BREAKEVEN_AT:
            stop_price = entry * (1 + side * 2 * self.FEE)
        else:
            dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            signal_date = trade.open_date_utc - timedelta(days=1)
            candle = dataframe.loc[dataframe["date"] == signal_date]
            if candle.empty:
                return None
            col = "short_stop" if trade.is_short else "long_stop"
            stop_price = candle[col].iloc[0]

        return stoploss_from_absolute(stop_price, current_rate,
                                      is_short=trade.is_short, leverage=trade.leverage)

    def leverage(self, pair, current_time, current_rate, proposed_leverage,
                 max_leverage, entry_tag, side, **kwargs) -> float:
        return min(self.LEVERAGE, max_leverage)

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake,
                            min_stake, max_stake, leverage, entry_tag, side, **kwargs) -> float:
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        last = dataframe.iloc[-1]
        if side == "short":
            stop_dist = (last["short_stop"] - last["close"]) / last["close"]
        else:
            stop_dist = (last["close"] - last["long_stop"]) / last["close"]
        if stop_dist <= 0:
            return 0
        equity = self.wallets.get_total_stake_amount()
        notional = min(equity * self.RISK_PER_TRADE / stop_dist, equity * self.MAX_NOTIONAL)
        return min(notional / leverage, max_stake)