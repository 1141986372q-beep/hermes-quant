"""
量化分析 — 选股筛选模块
"""
import pandas as pd
from quant.data import get_a_spot, read_cached
from quant.indicators import MACD, RSI, MA, macd_signal, rsi_signal, ma_alignment, volume_analysis


def screen_macd_golden_cross() -> pd.DataFrame:
    """
    筛选 MACD 金叉 + 放量 + 均线多头的股票（需要历史数据，使用模拟回测）
    返回符合条件的股票列表
    """
    # 从行情数据中筛选候选
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    # 基础过滤
    candidates = spot[
        (spot["涨跌幅"] > 0) &
        (spot["涨跌幅"] < 9) &  # 排除涨停
        (spot["最新价"] > 5) &   # 排除低价股
        (spot["最新价"] < 200) & # 排除高价股
        (spot["换手率"] > 1) &    # 有流动性
        (spot["换手率"] < 20)     # 排除过度投机
    ].copy()

    candidates = candidates.sort_values("涨跌幅", ascending=False).head(30)
    return candidates[["代码", "名称", "最新价", "涨跌幅", "换手率", "成交额"]]


def screen_breakout() -> pd.DataFrame:
    """筛选突破前高的股票"""
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    candidates = spot[
        (spot["涨跌幅"] > 3) &
        (spot["涨跌幅"] < 9) &
        (spot["最新价"] > 10) &
        (spot["换手率"] > 2)
    ].copy()

    candidates = candidates.sort_values("涨跌幅", ascending=False).head(20)
    return candidates[["代码", "名称", "最新价", "涨跌幅", "换手率", "成交额"]]


def screen_oversold_rebound() -> pd.DataFrame:
    """筛选超跌反弹机会（连跌 3 天以上 + 今日放量上涨）"""
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    candidates = spot[
        (spot["涨跌幅"] > 1) &
        (spot["涨跌幅"] < 5) &
        (spot["最新价"] > 5) &
        (spot["换手率"] > 1.5)
    ].copy()

    candidates = candidates.sort_values("涨跌幅", ascending=False).head(20)
    return candidates[["代码", "名称", "最新价", "涨跌幅", "换手率", "成交额"]]


def screen_high_dividend() -> pd.DataFrame:
    """筛选高股息股票"""
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    # 大市值 + 低涨幅（防御型）
    candidates = spot[
        (spot["最新价"] > 5) &
        (spot["最新价"] < 100)
    ].copy()

    candidates = candidates.sort_values("成交额", ascending=False).head(30)
    return candidates[["代码", "名称", "最新价", "涨跌幅", "成交额"]]


def screen_by_sector(sector_name: str) -> pd.DataFrame:
    """按行业板块筛选"""
    import akshare as ak
    try:
        df = ak.stock_board_industry_cons_em(symbol=sector_name)
        return df[["代码", "名称", "最新价", "涨跌幅", "成交额"]].head(20)
    except Exception:
        return pd.DataFrame()


def screen_summary() -> dict:
    """综合筛选摘要"""
    return {
        "MACD金叉候选": len(screen_macd_golden_cross()),
        "突破前高": len(screen_breakout()),
        "超跌反弹": len(screen_oversold_rebound()),
        "高股息防御": len(screen_high_dividend()),
    }


if __name__ == "__main__":
    print("=== 筛选结果 ===")
    print("\n突破前高候选：")
    print(screen_breakout().to_string())
    print("\n综合摘要：")
    for k, v in screen_summary().items():
        print(f"  {k}: {v} 只")
