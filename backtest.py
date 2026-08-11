"""
量化分析 — 策略回测引擎
支持双均线、动量、RSI 策略回测，计算夏普比率、最大回撤、胜率
"""
import pandas as pd
import numpy as np
from datetime import datetime


class Backtest:
    """向量化回测引擎"""

    def __init__(self, df: pd.DataFrame, initial_capital: float = 100000):
        self.df = df.copy()
        self.initial_capital = initial_capital
        self.results = {}

    def ma_crossover(self, short: int = 10, long: int = 30) -> dict:
        """双均线交叉策略"""
        df = self.df.copy()
        df["MA_short"] = df["收盘"].rolling(short).mean()
        df["MA_long"] = df["收盘"].rolling(long).mean()

        # 信号：短期均线上穿长期均线 → 买入，下穿 → 卖出
        df["signal"] = 0
        df.loc[df["MA_short"] > df["MA_long"], "signal"] = 1
        df.loc[df["MA_short"] <= df["MA_long"], "signal"] = 0
        df["position"] = df["signal"].shift(1).fillna(0)

        return self._calculate_metrics(df, f"双均线({short}/{long})")

    def momentum(self, lookback: int = 20) -> dict:
        """动量策略：过去 N 日收益 > 0 持有，否则空仓"""
        df = self.df.copy()
        df["momentum"] = df["收盘"].pct_change(lookback)
        df["signal"] = 0
        df.loc[df["momentum"] > 0, "signal"] = 1
        df["position"] = df["signal"].shift(1).fillna(0)

        return self._calculate_metrics(df, f"动量({lookback}日)")

    def rsi_strategy(self, period: int = 14, oversold: int = 30, overbought: int = 70) -> dict:
        """RSI 超买超卖策略"""
        df = self.df.copy()
        delta = df["收盘"].diff()
        gain = delta.where(delta > 0, 0).rolling(period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
        rs = gain / loss
        df["RSI"] = 100 - (100 / (1 + rs))

        df["signal"] = 0
        df.loc[df["RSI"] < oversold, "signal"] = 1
        df.loc[df["RSI"] > overbought, "signal"] = 0
        df["position"] = df["signal"].shift(1).fillna(0)

        return self._calculate_metrics(df, f"RSI({period},{oversold}/{overbought})")

    def buy_and_hold(self) -> dict:
        """买入持有基准"""
        df = self.df.copy()
        df["position"] = 1
        return self._calculate_metrics(df, "买入持有(基准)")

    def _calculate_metrics(self, df: pd.DataFrame, name: str) -> dict:
        """计算回测指标"""
        df["daily_return"] = df["收盘"].pct_change()
        df["strategy_return"] = df["daily_return"] * df["position"]
        df["cum_return"] = (1 + df["strategy_return"]).cumprod()
        df["cum_benchmark"] = (1 + df["daily_return"]).cumprod()

        # 年化收益率
        total_days = len(df)
        total_return = df["cum_return"].iloc[-1] - 1
        annual_return = (1 + total_return) ** (252 / total_days) - 1
        benchmark_return = df["cum_benchmark"].iloc[-1] - 1
        benchmark_annual = (1 + benchmark_return) ** (252 / total_days) - 1

        # 最大回撤
        cummax = df["cum_return"].cummax()
        drawdown = (df["cum_return"] - cummax) / cummax
        max_drawdown = drawdown.min()

        # 夏普比率
        rf_daily = 0.02 / 252  # 假设无风险利率 2%
        excess = df["strategy_return"] - rf_daily
        sharpe = np.sqrt(252) * excess.mean() / excess.std() if excess.std() > 0 else 0

        # 胜率
        win_rate = (df["strategy_return"] > 0).sum() / (df["strategy_return"] != 0).sum()

        # 超额收益
        excess_return = annual_return - benchmark_annual

        # 交易次数
        df["trade"] = df["position"].diff().fillna(0)
        trades = (df["trade"] != 0).sum()

        return {
            "策略名称": name,
            "回测区间": f"{df.index[0].strftime('%Y-%m-%d')} ~ {df.index[-1].strftime('%Y-%m-%d')}",
            "交易天数": total_days,
            "年化收益率": f"{annual_return * 100:.2f}%",
            "基准年化": f"{benchmark_annual * 100:.2f}%",
            "超额收益": f"{excess_return * 100:.2f}%",
            "总收益率": f"{total_return * 100:.2f}%",
            "最大回撤": f"{max_drawdown * 100:.2f}%",
            "夏普比率": round(sharpe, 2),
            "胜率": f"{win_rate * 100:.1f}%",
            "交易次数": trades,
        }

    def compare_all(self, symbol: str = None) -> pd.DataFrame:
        """运行所有策略并对比"""
        if symbol:
            from data import get_stock_history
            self.df = get_stock_history(symbol, days=500)

        strategies = [
            self.buy_and_hold(),
            self.ma_crossover(5, 20),
            self.ma_crossover(10, 30),
            self.ma_crossover(20, 60),
            self.momentum(20),
            self.momentum(60),
            self.rsi_strategy(14, 30, 70),
        ]

        rows = []
        for s in strategies:
            rows.append({
                "策略": s["策略名称"],
                "年化收益": s["年化收益率"],
                "超额收益": s["超额收益"],
                "最大回撤": s["最大回撤"],
                "夏普比率": s["夏普比率"],
                "胜率": s["胜率"],
                "交易次数": s["交易次数"],
            })

        return pd.DataFrame(rows)


if __name__ == "__main__":
    from data import get_stock_history
    df = get_stock_history("000300", days=500)  # 沪深300
    if df is not None and not df.empty:
        bt = Backtest(df)
        print(bt.compare_all().to_string(index=False))
