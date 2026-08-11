"""
量化分析 — 可视化模块
K线图 + 技术指标副图 + 回测曲线
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import mplfinance as mpf
import pandas as pd
import numpy as np
import os
from datetime import datetime

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 中文字体
plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial"]
plt.rcParams["axes.unicode_minus"] = False


def kline_chart(df: pd.DataFrame, symbol: str = "", name: str = "", save: bool = True) -> str:
    """
    绘制 K 线图 + 均线 + 成交量 + MACD + RSI
    返回图片路径
    """
    if df is None or df.empty:
        return ""

    df = df.copy()
    df.index = pd.to_datetime(df.index)

    # 计算指标
    from indicators import MA, MACD, RSI, BOLL
    df = MA(df, [5, 10, 20, 60])
    macd_df = MACD(df)
    rsi_df = RSI(df)
    boll_df = BOLL(df)

    # 构建 mplfinance 附加图
    apds = [
        mpf.make_addplot(df["MA5"], color="blue", width=0.8, panel=0),
        mpf.make_addplot(df["MA10"], color="orange", width=0.8, panel=0),
        mpf.make_addplot(df["MA20"], color="purple", width=0.8, panel=0),
        mpf.make_addplot(df["MA60"], color="green", width=0.8, panel=0),
        mpf.make_addplot(boll_df["BOLL_UP"], color="gray", width=0.5, panel=0, linestyle="--"),
        mpf.make_addplot(boll_df["BOLL_DN"], color="gray", width=0.5, panel=0, linestyle="--"),
        mpf.make_addplot(macd_df["DIF"], color="blue", width=0.8, panel=1, ylabel="MACD"),
        mpf.make_addplot(macd_df["DEA"], color="orange", width=0.8, panel=1),
        mpf.make_addplot(macd_df["MACD"], type="bar", color="gray", width=0.6, panel=1),
        mpf.make_addplot(rsi_df["RSI"], color="purple", width=0.8, panel=2, ylabel="RSI"),
        mpf.make_addplot([70] * len(rsi_df), color="red", width=0.5, panel=2, linestyle="--"),
        mpf.make_addplot([30] * len(rsi_df), color="green", width=0.5, panel=2, linestyle="--"),
    ]

    title = f"{name}({symbol})" if name else symbol
    filepath = os.path.join(OUTPUT_DIR, f"kline_{symbol}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")

    try:
        mpf.plot(
            df.tail(120),
            type="candle",
            style="charles",
            title=title,
            ylabel="价格",
            volume=True,
            addplot=apds,
            panel_ratios=(4, 1.5, 1.5),
            figsize=(16, 10),
            savefig=filepath,
            warn_too_much_data=200,
        )
        plt.close("all")
    except Exception as e:
        # 简化版：只用 matplotlib
        _simple_chart(df, title, filepath)

    return filepath


def _simple_chart(df: pd.DataFrame, title: str, filepath: str):
    """简化版图表（mplfinance 失败时回退）"""
    from indicators import MA
    df = MA(df, [5, 10, 20])

    fig, axes = plt.subplots(3, 1, figsize=(16, 10), sharex=True,
                              gridspec_kw={"height_ratios": [3, 1, 1]})

    # 价格 + 均线
    ax = axes[0]
    ax.plot(df.index, df["收盘"], color="black", linewidth=1, label="收盘")
    ax.plot(df.index, df["MA5"], color="blue", linewidth=0.8, label="MA5")
    ax.plot(df.index, df["MA10"], color="orange", linewidth=0.8, label="MA10")
    ax.plot(df.index, df["MA20"], color="purple", linewidth=0.8, label="MA20")
    ax.set_title(title, fontsize=14)
    ax.set_ylabel("价格")
    ax.legend(loc="upper left")
    ax.grid(True, alpha=0.3)

    # 成交量
    ax2 = axes[1]
    colors = ["red" if c >= o else "green" for c, o in zip(df["收盘"], df["开盘"])]
    ax2.bar(df.index, df["成交量"], color=colors, alpha=0.5)
    ax2.set_ylabel("成交量")

    # RSI
    from indicators import RSI
    rsi_df = RSI(df)
    ax3 = axes[2]
    ax3.plot(df.index, rsi_df["RSI"], color="purple", linewidth=1)
    ax3.axhline(70, color="red", linewidth=0.5, linestyle="--")
    ax3.axhline(30, color="green", linewidth=0.5, linestyle="--")
    ax3.set_ylabel("RSI")
    ax3.set_ylim(0, 100)

    plt.tight_layout()
    plt.savefig(filepath, dpi=100, bbox_inches="tight")
    plt.close("all")


def strategy_plot(bt_results: dict, df: pd.DataFrame, filepath: str = None) -> str:
    """绘制策略回测收益曲线 vs 基准"""
    if filepath is None:
        filepath = os.path.join(OUTPUT_DIR, f"backtest_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")

    df = df.copy()
    df["benchmark"] = (1 + df["收盘"].pct_change()).cumprod()
    df["strategy"] = bt_results.get("cum_return", df["benchmark"])

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.plot(df.index, df["strategy"], color="blue", linewidth=1.5, label="策略收益")
    ax.plot(df.index, df["benchmark"], color="gray", linewidth=1, linestyle="--", label="买入持有")
    ax.set_title("策略回测收益曲线", fontsize=14)
    ax.set_ylabel("累计净值")
    ax.legend()
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    plt.savefig(filepath, dpi=100)
    plt.close("all")
    return filepath


def sector_heatmap(sectors_df: pd.DataFrame, filepath: str = None) -> str:
    """行业涨跌热力图"""
    if filepath is None:
        filepath = os.path.join(OUTPUT_DIR, f"sectors_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")

    if sectors_df.empty:
        return ""

    df = sectors_df.head(20).copy()
    fig, ax = plt.subplots(figsize=(10, 8))
    colors = ["#d32f2f" if x > 0 else "#388e3c" for x in df["涨跌幅"]]
    bars = ax.barh(df["板块名称"], df["涨跌幅"], color=colors, alpha=0.8)
    ax.axvline(0, color="black", linewidth=0.5)
    ax.set_xlabel("涨跌幅(%)")
    ax.set_title("行业板块涨跌幅", fontsize=14)
    ax.invert_yaxis()

    for bar, val in zip(bars, df["涨跌幅"]):
        ax.text(bar.get_width() + (0.2 if val > 0 else -3.5),
                bar.get_y() + bar.get_height() / 2,
                f"{val:+.2f}%", va="center", fontsize=9)

    plt.tight_layout()
    plt.savefig(filepath, dpi=100)
    plt.close("all")
    return filepath


if __name__ == "__main__":
    from data import get_stock_history
    df = get_stock_history("000001", days=200)
    if df is not None and not df.empty:
        path = kline_chart(df, "000001", "平安银行")
        print(f"K线图已保存: {path}")
