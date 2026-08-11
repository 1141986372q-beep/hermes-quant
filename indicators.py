"""
量化分析 — 技术指标模块
计算常见技术指标，判断买卖信号
"""
import pandas as pd
import numpy as np


def MA(df: pd.DataFrame, periods: list = [5, 10, 20, 60]) -> pd.DataFrame:
    """计算移动平均线"""
    result = df.copy()
    for p in periods:
        result[f"MA{p}"] = result["收盘"].rolling(window=p).mean()
    return result


def MACD(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """
    计算 MACD
    返回含 DIF, DEA, MACD(柱) 的 DataFrame
    """
    result = df.copy()
    result["EMA12"] = result["收盘"].ewm(span=fast, adjust=False).mean()
    result["EMA26"] = result["收盘"].ewm(span=slow, adjust=False).mean()
    result["DIF"] = result["EMA12"] - result["EMA26"]
    result["DEA"] = result["DIF"].ewm(span=signal, adjust=False).mean()
    result["MACD"] = 2 * (result["DIF"] - result["DEA"])
    return result


def macd_signal(df: pd.DataFrame) -> str:
    """判断 MACD 信号：金叉/死叉/多头/空头"""
    macd_df = MACD(df)
    last = macd_df.iloc[-1]
    prev = macd_df.iloc[-2]

    dif, dea = last["DIF"], last["DEA"]
    prev_dif, prev_dea = prev["DIF"], prev["DEA"]

    if prev_dif <= prev_dea and dif > dea:
        return "🔴 金叉（买入信号）"
    elif prev_dif >= prev_dea and dif < dea:
        return "🟢 死叉（卖出信号）"
    elif dif > dea:
        return "📈 多头排列（持有）"
    else:
        return "📉 空头排列（观望）"


def RSI(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """计算 RSI 相对强弱指标"""
    result = df.copy()
    delta = result["收盘"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    result["RSI"] = 100 - (100 / (1 + rs))
    return result


def rsi_signal(df: pd.DataFrame) -> str:
    """判断 RSI 状态"""
    rsi = RSI(df)["RSI"].iloc[-1]
    if rsi > 80:
        return f"⚠️ 严重超买 (RSI={rsi:.1f})"
    elif rsi > 70:
        return f"🔶 超买 (RSI={rsi:.1f})"
    elif rsi < 20:
        return f"💎 严重超卖 (RSI={rsi:.1f})"
    elif rsi < 30:
        return f"🔷 超卖 (RSI={rsi:.1f})"
    else:
        return f"➖ 中性 (RSI={rsi:.1f})"


def KDJ(df: pd.DataFrame, n: int = 9) -> pd.DataFrame:
    """计算 KDJ 指标"""
    result = df.copy()
    low_min = result["最低"].rolling(window=n).min()
    high_max = result["最高"].rolling(window=n).max()
    rsv = (result["收盘"] - low_min) / (high_max - low_min) * 100
    result["K"] = rsv.ewm(com=2, adjust=False).mean()
    result["D"] = result["K"].ewm(com=2, adjust=False).mean()
    result["J"] = 3 * result["K"] - 2 * result["D"]
    return result


def BOLL(df: pd.DataFrame, period: int = 20, std: int = 2) -> pd.DataFrame:
    """计算布林带"""
    result = df.copy()
    result["BOLL_MID"] = result["收盘"].rolling(window=period).mean()
    std_val = result["收盘"].rolling(window=period).std()
    result["BOLL_UP"] = result["BOLL_MID"] + std * std_val
    result["BOLL_DN"] = result["BOLL_MID"] - std * std_val
    result["BOLL_WIDTH"] = (result["BOLL_UP"] - result["BOLL_DN"]) / result["BOLL_MID"] * 100
    return result


def volume_analysis(df: pd.DataFrame) -> str:
    """量价关系分析"""
    last = df.iloc[-1]
    prev = df.iloc[-2]
    vol_ma5 = df["成交量"].rolling(5).mean().iloc[-1]

    price_up = last["收盘"] > prev["收盘"]
    vol_up = last["成交量"] > vol_ma5 * 1.5

    if price_up and vol_up:
        return "📈 放量上涨（强势）"
    elif price_up and not vol_up:
        return "📈 缩量上涨（谨慎）"
    elif not price_up and vol_up:
        return "📉 放量下跌（风险）"
    elif not price_up and not vol_up:
        return "📉 缩量下跌（弱势）"
    return "➖ 量价平稳"


def ma_alignment(df: pd.DataFrame) -> str:
    """均线排列判断"""
    df = MA(df, [5, 10, 20, 60])
    last = df.iloc[-1]
    ma5, ma10, ma20, ma60 = last["MA5"], last["MA10"], last["MA20"], last["MA60"]

    if pd.isna(ma60):
        return "⏳ 数据不足"

    if ma5 > ma10 > ma20 > ma60:
        return "🔥 多头排列（强势上涨）"
    elif ma5 < ma10 < ma20 < ma60:
        return "❄️ 空头排列（弱势下跌）"
    elif ma5 > ma10 and ma20 > ma60:
        return "🔄 短期多头，中期偏多"
    elif ma5 < ma10 and ma20 < ma60:
        return "🔄 短期空头，中期偏空"
    else:
        return "🔀 均线缠绕（震荡）"


def comprehensive_score(df: pd.DataFrame) -> dict:
    """综合评分：根据多指标给出 0-100 的技术面评分"""
    score = 50  # 基准分

    # MACD 信号
    macd_df = MACD(df)
    dif = macd_df["DIF"].iloc[-1]
    dea = macd_df["DEA"].iloc[-1]
    if dif > dea:
        score += 15
    else:
        score -= 15

    # RSI
    rsi = RSI(df)["RSI"].iloc[-1]
    if 30 <= rsi <= 70:
        score += 10
    elif rsi < 30:
        score += 5  # 超卖但可能反弹
    else:
        score -= 10

    # 均线排列
    alignment = ma_alignment(df)
    if "多头" in alignment:
        score += 15
    elif "空头" in alignment:
        score -= 15

    # 量价关系
    vol = volume_analysis(df)
    if "强势" in vol:
        score += 10
    elif "风险" in vol or "弱势" in vol:
        score -= 10

    # 价格位置（相对 60 日均线）
    price = df["收盘"].iloc[-1]
    ma60 = df["收盘"].rolling(60).mean().iloc[-1]
    if not pd.isna(ma60) and price > ma60:
        score += 5
    else:
        score -= 5

    score = max(0, min(100, score))

    return {
        "技术评分": score,
        "评级": "🟢 强势" if score >= 70 else "🟡 中性" if score >= 40 else "🔴 弱势",
        "MACD": macd_signal(df),
        "RSI": rsi_signal(df),
        "均线": alignment,
        "量价": vol,
    }


if __name__ == "__main__":
    from data import get_stock_history

    df = get_stock_history("000001", days=120)
    if df is not None and not df.empty:
        result = comprehensive_score(df)
        for k, v in result.items():
            print(f"{k}: {v}")
