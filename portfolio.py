"""
量化分析 — 组合分析模块
持仓相关性、收益贡献、再平衡建议
"""
import pandas as pd
import numpy as np
from quant.data import get_stock_history


def portfolio_return(stocks: list, weights: list = None, days: int = 252) -> dict:
    """
    计算组合收益和风险指标
    stocks: ['000001', '600519', ...]
    weights: [0.3, 0.3, ...] 等权重如果不传
    """
    if weights is None:
        weights = [1.0 / len(stocks)] * len(stocks)

    prices = {}
    for s in stocks:
        df = get_stock_history(s, days=days)
        if df is not None and not df.empty:
            prices[s] = df["收盘"]

    if not prices:
        return {"error": "无有效数据"}

    df = pd.DataFrame(prices).dropna()
    returns = df.pct_change().dropna()

    # 组合收益
    portfolio_returns = (returns * weights).sum(axis=1)
    cumulative = (1 + portfolio_returns).cumprod()

    total_return = cumulative.iloc[-1] - 1
    annual_return = (1 + total_return) ** (252 / len(returns)) - 1
    volatility = portfolio_returns.std() * np.sqrt(252)
    max_dd = (cumulative / cumulative.cummax() - 1).min()
    sharpe = (annual_return - 0.02) / volatility if volatility > 0 else 0

    # 各资产收益贡献
    contributions = {}
    for i, s in enumerate(stocks):
        if s in returns.columns:
            contrib = (returns[s] * weights[i]).sum()
            contributions[s] = f"{contrib * 100:.2f}%"

    return {
        "持仓数": len(stocks),
        "年化收益": f"{annual_return * 100:.2f}%",
        "年化波动": f"{volatility * 100:.2f}%",
        "夏普比率": round(sharpe, 2),
        "最大回撤": f"{max_dd * 100:.2f}%",
        "总收益": f"{total_return * 100:.2f}%",
        "收益贡献": contributions,
    }


def correlation_matrix(stocks: list, days: int = 252) -> pd.DataFrame:
    """计算持仓相关性矩阵"""
    prices = {}
    for s in stocks:
        df = get_stock_history(s, days=days)
        if df is not None and not df.empty:
            prices[s] = df["收盘"]

    df = pd.DataFrame(prices).dropna()
    returns = df.pct_change().dropna()
    return returns.corr()


def rebalance_suggest(portfolio: dict, targets: dict) -> dict:
    """
    再平衡建议
    portfolio: {"000001": 50000, "600519": 30000, ...} 当前持仓市值
    targets: {"000001": 0.3, "600519": 0.3, ...} 目标比例
    """
    total = sum(portfolio.values())
    suggestions = {}
    for code, current in portfolio.items():
        current_pct = current / total
        target_pct = targets.get(code, 0)
        diff = target_pct - current_pct
        amount = diff * total
        suggestions[code] = {
            "当前占比": f"{current_pct * 100:.1f}%",
            "目标占比": f"{target_pct * 100:.1f}%",
            "操作": "买入" if amount > 0 else "卖出" if amount < 0 else "不动",
            "金额": f"{abs(amount):,.0f}",
        }
    return suggestions


if __name__ == "__main__":
    print("=== 组合分析示例 ===")
    r = portfolio_return(["000001", "600519", "000858", "300750"], days=252)
    for k, v in r.items():
        print(f"{k}: {v}")

    print("\n=== 相关性矩阵 ===")
    print(correlation_matrix(["000001", "600519", "000858"]).to_string())
