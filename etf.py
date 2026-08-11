"""
量化分析 — ETF 轮动策略
内置常用 ETF 列表，支持动量/低波轮动
"""
import pandas as pd
import numpy as np
from quant.data import get_stock_history

# 常用 A 股 ETF 列表
COMMON_ETFS = {
    "510050": "上证50ETF",
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "159915": "创业板ETF",
    "588000": "科创50ETF",
    "512100": "中证1000ETF",
    "512880": "证券ETF",
    "512690": "酒ETF",
    "512010": "医药ETF",
    "159995": "芯片ETF",
    "516510": "云计算ETF",
    "515790": "光伏ETF",
    "159869": "游戏ETF",
    "510880": "红利ETF",
    "518880": "黄金ETF",
    "513100": "纳指ETF",
}


def etf_list() -> pd.DataFrame:
    """返回常用 ETF 列表"""
    return pd.DataFrame([
        {"代码": k, "名称": v} for k, v in COMMON_ETFS.items()
    ])


def momentum_rotation(lookback: int = 20, top_n: int = 3, etf_codes: list = None) -> dict:
    """
    动量轮动：选最近 N 日涨幅最大的 top_n 只 ETF
    """
    if etf_codes is None:
        etf_codes = list(COMMON_ETFS.keys())[:12]

    scores = {}
    for code in etf_codes:
        df = get_stock_history(code, days=lookback + 5)
        if df is not None and len(df) >= lookback:
            momentum = df["收盘"].iloc[-1] / df["收盘"].iloc[-lookback] - 1
            scores[code] = momentum

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return {
        "策略": f"动量轮动({lookback}日)",
        "选入": [{"代码": c, "名称": COMMON_ETFS.get(c, c), "涨幅": f"{v*100:.2f}%"}
                 for c, v in ranked[:top_n]],
        "全部排名": [{"代码": c, "名称": COMMON_ETFS.get(c, c), "涨幅": f"{v*100:.2f}%"}
                    for c, v in ranked[:10]],
    }


def low_vol_rotation(lookback: int = 60, top_n: int = 3, etf_codes: list = None) -> dict:
    """
    低波动轮动：选近期正收益 + 波动最低的 top_n 只 ETF
    """
    if etf_codes is None:
        etf_codes = list(COMMON_ETFS.keys())[:10]

    scores = {}
    for code in etf_codes:
        df = get_stock_history(code, days=lookback + 5)
        if df is not None and len(df) >= lookback:
            returns = df["收盘"].pct_change().dropna().tail(lookback)
            total_return = (1 + returns).prod() - 1
            volatility = returns.std()
            if total_return > 0:  # 只要正收益的
                scores[code] = (total_return, volatility)

    # 按波动率升序
    ranked = sorted(scores.items(), key=lambda x: x[1][1])
    return {
        "策略": f"低波轮动({lookback}日)",
        "选入": [{"代码": c, "名称": COMMON_ETFS.get(c, c),
                 "收益": f"{v[0]*100:.2f}%", "波动": f"{v[1]*100:.2f}%"}
                for c, v in ranked[:top_n]],
        "全部排名": [{"代码": c, "名称": COMMON_ETFS.get(c, c),
                    "收益": f"{v[0]*100:.2f}%", "波动": f"{v[1]*100:.2f}%"}
                   for c, v in ranked[:10]],
    }


def etf_signals() -> dict:
    """生成 ETF 每日信号"""
    momentum = momentum_rotation(20, 3)
    low_vol = low_vol_rotation(60, 3)
    return {
        "动量轮动推荐": momentum["选入"],
        "低波轮动推荐": low_vol["选入"],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(etf_signals(), ensure_ascii=False, indent=2))
