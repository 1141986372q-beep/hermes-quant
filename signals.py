"""
量化分析 — 每日交易信号
基于多策略给出买入/卖出/持有建议
"""
import pandas as pd
from quant.data import get_stock_history, get_a_spot, read_cached
from quant.indicators import MACD, RSI, MA, BOLL, macd_signal, rsi_signal, ma_alignment, volume_analysis, comprehensive_score


def single_stock_signal(symbol: str, days: int = 120) -> dict:
    """单只股票的综合信号"""
    df = get_stock_history(symbol, days=days)
    if df is None or df.empty:
        return {"error": "获取数据失败"}

    score = comprehensive_score(df)
    price = df["收盘"].iloc[-1]
    change = (df["收盘"].iloc[-1] / df["收盘"].iloc[-2] - 1) * 100 if len(df) >= 2 else 0

    # 布林带位置
    boll = BOLL(df)
    bb_upper = boll["BOLL_UP"].iloc[-1]
    bb_lower = boll["BOLL_DN"].iloc[-1]
    if price >= bb_upper:
        boll_signal = "⚠️ 触及上轨（压力）"
    elif price <= bb_lower:
        boll_signal = "💡 触及下轨（支撑）"
    else:
        boll_signal = "➖ 轨道内运行"

    return {
        "代码": symbol,
        "最新价": round(price, 2),
        "涨跌幅": f"{change:+.2f}%",
        **score,
        "布林带": boll_signal,
        "建议": "🟢 关注" if score["技术评分"] >= 60 else "🟡 观望" if score["技术评分"] >= 40 else "🔴 回避",
    }


def daily_hot_pick(top_n: int = 5) -> list:
    """今日精选：从突破前高中筛选 + 技术面打分，返回 Top N"""
    from screener import screen_breakout
    candidates = screen_breakout()
    if candidates.empty:
        return []

    picks = []
    for _, row in candidates.head(15).iterrows():
        try:
            code = str(row["代码"])
            sig = single_stock_signal(code, days=120)
            if "error" not in sig and sig["技术评分"] >= 50:
                picks.append(sig)
        except Exception:
            continue

    picks.sort(key=lambda x: x["技术评分"], reverse=True)
    return picks[:top_n]


def market_sentiment() -> dict:
    """市场情绪指标"""
    spot = read_cached("a_spot")
    if spot is None:
        spot = get_a_spot()

    total = len(spot)
    up_pct = len(spot[spot["涨跌幅"] > 0]) / total * 100 if total > 0 else 0
    limit_up = len(spot[spot["涨跌幅"] >= 9.9])
    limit_down = len(spot[spot["涨跌幅"] <= -9.9])
    volume = spot["成交额"].sum() / 1e8  # 亿

    # 情绪判断
    if up_pct > 70:
        mood = "🔥 极度亢奋"
    elif up_pct > 55:
        mood = "😊 偏乐观"
    elif up_pct > 45:
        mood = "😐 中性"
    elif up_pct > 30:
        mood = "😟 偏悲观"
    else:
        mood = "😱 恐慌"

    return {
        "上涨比例": f"{up_pct:.1f}%",
        "涨停家数": limit_up,
        "跌停家数": limit_down,
        "成交额(亿)": f"{volume:,.0f}",
        "市场情绪": mood,
    }


def daily_signals_report() -> str:
    """生成每日交易信号报告"""
    lines = ["## 📡 每日交易信号", ""]

    # 市场情绪
    lines.append("### 市场情绪")
    for k, v in market_sentiment().items():
        lines.append(f"  {k}: {v}")
    lines.append("")

    # 今日精选
    lines.append("### 今日精选")
    picks = daily_hot_pick(5)
    if picks:
        for i, p in enumerate(picks, 1):
            lines.append(f"  {i}. {p['代码']}  ¥{p['最新价']} ({p['涨跌幅']})  评分:{p['技术评分']}  {p['建议']}")
    else:
        lines.append("  暂无符合条件的标的")
    lines.append("")

    # ETF 信号
    lines.append("### ETF 轮动信号")
    try:
        from etf import etf_signals
        es = etf_signals()
        for strategy, items in es.items():
            lines.append(f"  [{strategy}]")
            for item in items:
                lines.append(f"    {item['代码']} {item.get('名称','')}: {item.get('涨幅','') or item.get('收益','')}")
    except Exception:
        pass

    lines.append("\n⚠️ 以上信号仅供参考，不构成投资建议。")
    return "\n".join(lines)


if __name__ == "__main__":
    print(daily_signals_report())
