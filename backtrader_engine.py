"""
量化分析 — backtrader 集成引擎
专业级回测框架，替换自研回测
"""
import backtrader as bt
import pandas as pd
from datetime import datetime


class PandasData(bt.feeds.PandasData):
    """将 akshare 数据转为 backtrader 格式"""
    params = (
        ('datetime', None),
        ('open', '开盘'),
        ('high', '最高'),
        ('low', '最低'),
        ('close', '收盘'),
        ('volume', '成交量'),
        ('openinterest', -1),
    )


class DualMACrossover(bt.Strategy):
    """双均线交叉策略"""
    params = (
        ('short', 10),
        ('long', 30),
    )

    def __init__(self):
        self.ma_short = bt.indicators.SMA(self.data.close, period=self.params.short)
        self.ma_long = bt.indicators.SMA(self.data.close, period=self.params.long)
        self.crossover = bt.indicators.CrossOver(self.ma_short, self.ma_long)

    def next(self):
        if not self.position:
            if self.crossover > 0:
                self.buy(size=self.broker.getcash() / self.data.close[0] / 100 * 100)
        elif self.crossover < 0:
            self.close()


class MACDStrategy(bt.Strategy):
    """MACD 策略"""
    params = (('fast', 12), ('slow', 26), ('signal', 9))

    def __init__(self):
        self.macd = bt.indicators.MACD(
            self.data.close,
            period_me1=self.params.fast,
            period_me2=self.params.slow,
            period_signal=self.params.signal
        )
        self.crossover = bt.indicators.CrossOver(self.macd.macd, self.macd.signal)

    def next(self):
        if not self.position and self.crossover > 0:
            self.buy(size=self.broker.getcash() / self.data.close[0] / 100 * 100)
        elif self.position and self.crossover < 0:
            self.close()


class RSIStrategy(bt.Strategy):
    """RSI 超买超卖策略"""
    params = (('period', 14), ('oversold', 30), ('overbought', 70))

    def __init__(self):
        self.rsi = bt.indicators.RSI(self.data.close, period=self.params.period)

    def next(self):
        if not self.position and self.rsi < self.params.oversold:
            self.buy(size=self.broker.getcash() / self.data.close[0] / 100 * 100)
        elif self.position and self.rsi > self.params.overbought:
            self.close()


def run_backtest(df: pd.DataFrame, strategy_class, strategy_params: dict = None,
                 cash: float = 100000, commission: float = 0.0003) -> dict:
    """
    运行 backtrader 回测
    df: 来自 akshare 的 K 线 DataFrame
    """
    if df is None or df.empty:
        return {"error": "无数据"}

    cerebro = bt.Cerebro()
    cerebro.broker.setcash(cash)
    cerebro.broker.setcommission(commission=commission)

    # 数据
    data = PandasData(dataname=df)
    cerebro.adddata(data)

    # 策略
    if strategy_params:
        cerebro.addstrategy(strategy_class, **strategy_params)
    else:
        cerebro.addstrategy(strategy_class)

    # 分析器
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe', riskfreerate=0.02)
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown')
    cerebro.addanalyzer(bt.analyzers.Returns, _name='returns')
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name='trades')

    start_cash = cerebro.broker.getvalue()
    results = cerebro.run()
    end_cash = cerebro.broker.getvalue()

    if not results:
        return {"error": "回测失败"}

    strat = results[0]
    total_return = (end_cash / start_cash - 1) * 100

    # 年化
    total_days = len(df)
    annual_return = ((1 + total_return / 100) ** (252 / total_days) - 1) * 100

    sharpe = strat.analyzers.sharpe.get_analysis()
    drawdown = strat.analyzers.drawdown.get_analysis()
    trades = strat.analyzers.trades.get_analysis()

    return {
        "策略": strategy_class.__name__,
        "回测区间": f"{df.index[0].strftime('%Y-%m-%d')} ~ {df.index[-1].strftime('%Y-%m-%d')}",
        "初始资金": f"{start_cash:,.0f}",
        "最终资金": f"{end_cash:,.0f}",
        "总收益率": f"{total_return:.2f}%",
        "年化收益率": f"{annual_return:.2f}%",
        "夏普比率": round(sharpe.get('sharperatio', 0) or 0, 2),
        "最大回撤": f"{drawdown.get('max', {}).get('drawdown', 0):.2f}%",
        "交易次数": trades.get('total', {}).get('total', 0),
        "胜率": f"{trades.get('won', {}).get('total', 0) / max(trades.get('total', {}).get('total', 1), 1) * 100:.1f}%",
    }


def compare_strategies(df: pd.DataFrame, cash: float = 100000) -> pd.DataFrame:
    """对比多个策略"""
    strategies = [
        (DualMACrossover, {"short": 10, "long": 30}, "双均线(10/30)"),
        (DualMACrossover, {"short": 5, "long": 20}, "双均线(5/20)"),
        (MACDStrategy, {}, "MACD"),
        (RSIStrategy, {"oversold": 30, "overbought": 70}, "RSI(30/70)"),
    ]

    rows = []
    for strat_cls, params, name in strategies:
        result = run_backtest(df, strat_cls, params, cash=cash)
        if "error" not in result:
            result["策略"] = name
            rows.append({
                "策略": name,
                "年化收益": result["年化收益率"],
                "总收益": result["总收益率"],
                "最大回撤": result["最大回撤"],
                "夏普比率": result["夏普比率"],
                "胜率": result["胜率"],
            })

    return pd.DataFrame(rows)


if __name__ == "__main__":
    from data import get_stock_history
    df = get_stock_history("000300", days=500)
    if df is not None and len(df) > 100:
        print("=== 双均线回测 ===")
        r = run_backtest(df, DualMACrossover, {"short": 10, "long": 30})
        for k, v in r.items():
            print(f"  {k}: {v}")
        print("\n=== 策略对比 ===")
        print(compare_strategies(df).to_string(index=False))
