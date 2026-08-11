"""
筹码分布 v1 — 历史换手衰减法估算筹码成本分布
"""
import pandas as pd
import numpy as np


def chip_distribution(df: pd.DataFrame, days: int = 250) -> dict:
    """
    基于历史换手衰减法计算筹码分布
    返回: 获利盘比例、平均成本、筹码密集区、90%/70%筹码区间
    """
    cls = df['close'].values
    vol = df['volume'].values
    turnover = df.get('turnover', None)
    # 优先使用真实换手率，否则用量价估算
    if turnover is not None and not turnover.isna().all():
        tv = pd.to_numeric(turnover, errors='coerce').values
        if (tv > 0).any():
            turnover = tv / 100
        else:
            turnover = vol / (vol.max() + 1) * 0.02
    else:
        turnover = vol / (vol.max() + 1) * 0.02

    n = min(len(cls), days)
    cls = cls[-n:]
    turnover = turnover[-n:] if len(turnover) >= n else np.full(n, 0.02)

    # 衰减系数
    decay = np.exp(-np.arange(n)[::-1] / 60)

    # 每个交易日新增筹码（换手率 × 衰减）
    new_chips = turnover * decay
    total_chips = new_chips.sum()
    if total_chips <= 0:
        # fallback: 均匀权重
        new_chips = np.ones(n) / n
    else:
        new_chips /= total_chips

    # 加权平均成本
    avg_cost = np.sum(cls * new_chips)

    # 获利盘比例
    current = cls[-1]
    profit_pct = np.sum(new_chips[cls < current]) * 100

    # 筹码密集区（90%集中区间）
    sorted_idx = np.argsort(cls)
    cum = np.cumsum(new_chips[sorted_idx])
    p05 = cls[sorted_idx[np.searchsorted(cum, 0.05)]]
    p95 = cls[sorted_idx[np.searchsorted(cum, 0.95)]]
    p15 = cls[sorted_idx[np.searchsorted(cum, 0.15)]]
    p85 = cls[sorted_idx[np.searchsorted(cum, 0.85)]]

    # 筹码集中度
    concentration_90 = (p05 + p95) / 2
    concentration_70 = (p15 + p85) / 2
    chip_range_90 = p95 - p05
    chip_range_70 = p85 - p15

    # 筹码峰判断
    # 如果70%筹码区间小于价格的15%，则是高度集中
    if chip_range_70 / current < 0.15:
        concentration_level = "🔥 高度集中"
    elif chip_range_70 / current < 0.30:
        concentration_level = "📊 中度集中"
    else:
        concentration_level = "📉 分散"

    # 套牢盘分析
    trapped_pct = np.sum(new_chips[cls > current]) * 100
    trapped_avg = np.sum(cls[cls > current] * new_chips[cls > current]) / (np.sum(new_chips[cls > current]) + 1e-10)

    return {
        "current_price": round(current, 2),
        "avg_cost": round(avg_cost, 2),
        "profit_ratio": round(profit_pct, 1),
        "trapped_ratio": round(trapped_pct, 1),
        "trapped_avg_cost": round(trapped_avg, 2),
        "concentration": concentration_level,
        "chip_90_range": f"{p05:.2f}~{p95:.2f}",
        "chip_70_range": f"{p15:.2f}~{p85:.2f}",
        "chip_width_90": round(chip_range_90, 2),
        "chip_width_70": round(chip_range_70, 2),
        "support": round(p05, 2),
        "resistance": round(p95, 2),
    }


def chip_analysis(symbol: str = None, df: pd.DataFrame = None) -> dict:
    """筹码分布分析（含建议）"""
    if df is None and symbol:
        from quant.data_engine import load_daily
        df = load_daily(symbols=[symbol], start_date='20220101')
    if df is None or df.empty:
        return {'error': '无数据'}

    chip = chip_distribution(df)

    # 生成建议
    if chip['profit_ratio'] > 80:
        action = "⚠️ 获利盘 {:.0f}%，短期抛压重".format(chip['profit_ratio'])
    elif chip['profit_ratio'] > 50:
        action = "⚖️ 获利盘 {:.0f}%，多空均衡".format(chip['profit_ratio'])
    elif chip['profit_ratio'] > 20:
        action = "📉 获利盘仅 {:.0f}%，上方套牢盘多".format(chip['profit_ratio'])
    else:
        action = "🔴 获利盘极少，大量套牢盘压制"

    if chip['concentration'].startswith("🔥"):
        action += " | 筹码高度集中 → 主力控盘可能"
    elif chip['concentration'].startswith("📊"):
        action += " | 筹码中度集中"

    chip['suggestion'] = action
    return chip
