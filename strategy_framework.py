"""
量化分析 — 聚宽式生命周期策略框架
四段式：initialize → before_trading → on_bar → after_trading
"""
import pandas as pd
import numpy as np
from abc import ABC, abstractmethod
from datetime import datetime
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Callable


@dataclass
class Context:
    """策略上下文（模拟聚宽的 context 对象）"""
    capital: float = 100000      # 初始资金
    cash: float = 100000         # 当前现金
    positions: Dict[str, int] = field(default_factory=dict)  # 持仓 {symbol: shares}
    cost_basis: Dict[str, float] = field(default_factory=dict)  # 成本价
    trades: List[dict] = field(default_factory=list)            # 成交记录
    portfolio_values: List[float] = field(default_factory=list)  # 每日资产总值
    benchmark: str = "000300"    # 基准指数
    commission_rate: float = 0.0003  # 佣金
    stamp_tax: float = 0.001     # 印花税（卖出）
    slippage: float = 0.001      # 滑点


class Strategy(ABC):
    """策略基类"""

    def __init__(self):
        self.context = Context()
        self.data: Dict[str, pd.DataFrame] = {}
        self.current_date: Optional[datetime] = None

    def set_capital(self, amount: float):
        self.context.capital = amount
        self.context.cash = amount

    def load_data(self, symbol: str, df: pd.DataFrame):
        self.data[symbol] = df

    # === 四段式生命周期 ===

    @abstractmethod
    def initialize(self):
        """初始化 — 只运行一次，设置参数"""
        pass

    def before_trading(self):
        """盘前 — 选股、计算信号"""
        pass

    @abstractmethod
    def on_bar(self, symbol: str, bar: pd.Series):
        """盘中 — 每根 K 线触发一次"""
        pass

    def after_trading(self):
        """盘后 — 记录、复盘"""
        pass

    # === 交易指令 ===

    def order_target_percent(self, symbol: str, target_pct: float):
        """调仓到目标仓位比例"""
        if symbol not in self.data:
            return

        price = self.data[symbol].loc[self.current_date, "收盘"]
        total_value = self.context.cash + sum(
            self.context.positions.get(s, 0) * self.data[s].loc[self.current_date, "收盘"]
            if self.current_date in self.data[s].index else 0
            for s in self.context.positions
        )
        target_value = total_value * target_pct
        current_value = self.context.positions.get(symbol, 0) * price
        diff = target_value - current_value

        if diff > 100:
            shares = int(diff / price / 100) * 100
            if shares > 0:
                self._buy(symbol, shares, price)
        elif diff < -100:
            shares = int(-diff / price / 100) * 100
            if shares > 0:
                self._sell(symbol, shares, price)

    def order_value(self, symbol: str, amount: float):
        """按金额下单"""
        if symbol not in self.data:
            return
        price = self.data[symbol].loc[self.current_date, "收盘"]
        shares = int(amount / price / 100) * 100
        if shares > 0 and amount > 0:
            self._buy(symbol, shares, price)

    # === 内部 ===

    def _buy(self, symbol: str, shares: int, price: float):
        cost = shares * price * (1 + self.context.commission_rate)
        if cost <= self.context.cash:
            self.context.cash -= cost
            self.context.positions[symbol] = self.context.positions.get(symbol, 0) + shares
            if symbol not in self.context.cost_basis:
                self.context.cost_basis[symbol] = price
            else:
                old_shares = self.context.positions[symbol] - shares
                old_cost = self.context.cost_basis[symbol]
                self.context.cost_basis[symbol] = (old_cost * old_shares + price * shares) / (old_shares + shares)
            self.context.trades.append({
                "date": self.current_date, "symbol": symbol, "action": "BUY",
                "shares": shares, "price": price, "cost": cost
            })

    def _sell(self, symbol: str, shares: int, price: float):
        holdings = self.context.positions.get(symbol, 0)
        shares = min(shares, holdings)
        if shares == 0:
            return
        proceeds = shares * price * (1 - self.context.commission_rate - self.context.stamp_tax)
        self.context.cash += proceeds
        self.context.positions[symbol] -= shares
        if self.context.positions[symbol] == 0:
            del self.context.positions[symbol]
            del self.context.cost_basis[symbol]
        self.context.trades.append({
            "date": self.current_date, "symbol": symbol, "action": "SELL",
            "shares": shares, "price": price, "proceeds": proceeds
        })

    # === 回测运行 ===

    def run(self) -> dict:
        self.initialize()

        # 取所有股票日期交集
        dates = sorted(set.intersection(*[set(d.index) for d in self.data.values()]))
        if not dates:
            return {"error": "无共同交易日"}

        for date in dates:
            self.current_date = date
            self.before_trading()

            for symbol, df in self.data.items():
                if date in df.index:
                    bar = df.loc[date]
                    self.on_bar(symbol, bar)

            self.after_trading()

            # 记录每日净值
            total = self.context.cash
            for s, n in self.context.positions.items():
                if s in self.data and date in self.data[s].index:
                    total += n * self.data[s].loc[date, "收盘"]
            self.context.portfolio_values.append(total)

        return self._metrics()

    def _metrics(self) -> dict:
        vals = np.array(self.context.portfolio_values)
        if len(vals) < 2:
            return {"error": "数据不足"}

        returns = np.diff(vals) / vals[:-1]
        total_return = vals[-1] / vals[0] - 1
        annual_return = (1 + total_return) ** (252 / len(returns)) - 1
        max_dd = max(1 - vals[i:].min() / vals[:i].max() for i in range(len(vals)))
        sharpe = (returns.mean() - 0.02 / 252) / returns.std() * np.sqrt(252) if returns.std() > 0 else 0

        win_count = sum(1 for t in self.context.trades if t.get("proceeds", 0) > t.get("cost", 0))

        return {
            "年化收益率": f"{annual_return*100:.2f}%",
            "总收益率": f"{total_return*100:.2f}%",
            "最大回撤": f"{max_dd*100:.2f}%",
            "夏普比率": round(sharpe, 2),
            "交易次数": len(self.context.trades),
            "胜率": f"{win_count/len(self.context.trades)*100:.1f}%" if self.context.trades else "N/A",
            "最终资金": f"{vals[-1]:,.0f}",
        }


# ===== 内置示例策略 =====

class DualMAStrategy(Strategy):
    """双均线策略"""

    def __init__(self, short: int = 10, long: int = 30):
        super().__init__()
        self.short = short
        self.long = long

    def initialize(self):
        self.set_capital(100000)

    def on_bar(self, symbol: str, bar: pd.Series):
        df = self.data[symbol]
        idx = df.index.get_loc(self.current_date)
        if idx < self.long:
            return

        ma_short = df["收盘"].iloc[idx - self.short:idx].mean()
        ma_long = df["收盘"].iloc[idx - self.long:idx].mean()
        prev_short = df["收盘"].iloc[idx - self.short - 1:idx - 1].mean()
        prev_long = df["收盘"].iloc[idx - self.long - 1:idx - 1].mean()

        if prev_short <= prev_long and ma_short > ma_long:
            self.order_target_percent(symbol, 1.0)  # 全仓
        elif prev_short >= prev_long and ma_short < ma_long:
            self.order_target_percent(symbol, 0.0)  # 清仓


if __name__ == "__main__":
    from data import get_stock_history
    df = get_stock_history("000300", days=500)
    if df is not None and len(df) > 100:
        s = DualMAStrategy(10, 30)
        s.load_data("000300", df)
        result = s.run()
        for k, v in result.items():
            print(f"{k}: {v}")
