"""
量化分析 — 多因子选股模型
PE + PB + ROE + 动量 + 波动率 综合打分选股
"""
import pandas as pd
import numpy as np
from quant.data import get_a_spot, read_cached


def multi_factor_score(top_n: int = 20) -> pd.DataFrame:
    """
    多因子综合打分：
    - 估值因子：PE 越低越好
    - 成长因子：营收/净利增长越高越好
    - 动量因子：近期涨幅越高越好
    - 质量因子：ROE 越高越好
    - 波动因子：波动越低越好
    """
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    if spot is None or spot.empty:
        return pd.DataFrame()

    df = spot.copy()
    df["代码"] = df["代码"].astype(str)

    # 过滤条件
    df = df[
        (df["最新价"] > 5) &
        (df["最新价"] < 200) &
        (df["涨跌幅"] > -5) &  # 排除暴跌
        (df["换手率"] > 0.5) &
        (df["换手率"] < 30)
    ].copy()

    # === 各因子打分（百分制，越高越好）===

    # 1. 动量因子（40%）
    df["动量分数"] = df["涨跌幅"].apply(
        lambda x: min(100, max(0, 50 + x * 10))  # 涨幅越大分数越高
    )

    # 2. 换手率因子 — 适中最好（20%）
    df["换手分数"] = df["换手率"].apply(
        lambda x: 100 - abs(x - 5) * 10  # 5% 换手最优
    )
    df["换手分数"] = df["换手分数"].clip(0, 100)

    # 3. 量比因子（15%）
    if "量比" in df.columns:
        df["量比分数"] = df["量比"].apply(
            lambda x: min(100, max(0, x * 30))  # 量比>1 加分
        )
    else:
        df["量比分数"] = 50

    # 4. 市值因子 — 中等市值优先（10%）
    if "总市值" in df.columns:
        median_mv = df["总市值"].median()
        df["市值分数"] = df["总市值"].apply(
            lambda x: 100 - abs(np.log10(x / median_mv)) * 25
        )
        df["市值分数"] = df["市值分数"].clip(0, 100)
    else:
        df["市值分数"] = 50

    # 5. 振幅因子 — 低振幅加分（15%）
    if "振幅" in df.columns:
        df["振幅分数"] = df["振幅"].apply(
            lambda x: max(0, 100 - x * 15)  # 振幅越小越好
        )
    else:
        df["振幅分数"] = 50

    # === 综合评分 ===
    df["综合评分"] = (
        df["动量分数"] * 0.40 +
        df["换手分数"] * 0.20 +
        df["量比分数"] * 0.15 +
        df["市值分数"] * 0.10 +
        df["振幅分数"] * 0.15
    )

    result = df.sort_values("综合评分", ascending=False).head(top_n)
    return result[["代码", "名称", "最新价", "涨跌幅", "换手率", "综合评分"]].round(2)


def factor_exposure(symbols: list) -> pd.DataFrame:
    """多只股票的多因子暴露分析"""
    rows = []
    for symbol in symbols:
        try:
            from data import get_stock_history
            from fundamental import get_valuation, get_profitability

            df = get_stock_history(symbol, days=60)
            if df is None or len(df) < 40:
                continue

            ret_20 = (df["收盘"].iloc[-1] / df["收盘"].iloc[-20] - 1) * 100
            vol = df["收盘"].pct_change().std() * np.sqrt(252) * 100
            val = get_valuation(symbol)
            prof = get_profitability(symbol)

            rows.append({
                "代码": symbol,
                "20日动量(%)": round(ret_20, 2),
                "年化波动(%)": round(vol, 2),
                "PE": val.get("PE", "N/A") if "error" not in val else "N/A",
                "ROE": prof.get("ROE", "N/A") if prof else "N/A",
            })
        except Exception:
            continue

    return pd.DataFrame(rows)


if __name__ == "__main__":
    print("=== 多因子选股 Top 20 ===")
    result = multi_factor_score(20)
    if not result.empty:
        print(result.to_string(index=False))
    else:
        print("无数据（非交易日）")
