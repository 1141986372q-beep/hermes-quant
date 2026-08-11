"""
散户视角增强 v2 — 策略过拟合检测 / 高风险标注 / 金叉年线下警告 / 市值分档
"""
import numpy as np


def chip_warning(chip: dict) -> str:
    profit = chip.get('profit_ratio', 50)
    avg_cost = chip.get('avg_cost', 0)
    trapped = 100 - profit

    if profit < 15:
        return "🚨 仅{:.0f}%筹码获利！上方{:.0f}%套牢盘，成本{:.2f}。你冲进去就是给他们接盘！".format(profit, trapped, avg_cost)
    elif profit < 30:
        return "🔴 仅{:.0f}%筹码获利，{:.0f}%被套在{:.2f}— 每涨一毛都有人解套卖出".format(profit, trapped, avg_cost)
    elif profit < 50:
        return "⚠️ {:.0f}%筹码获利，{:.0f}%被套 — 多空均衡，但上方压力仍在".format(profit, trapped)
    elif profit > 80:
        return "🟢 {:.0f}%筹码获利 — 大部分人都赚钱了，注意获利回吐".format(profit)
    else:
        return "⚖️ {:.0f}%筹码获利 — 筹码结构健康".format(profit)


def signal_conflict(ind: dict) -> str:
    """RSI/KDJ冲突检测 + J值独立超买/超卖警告"""
    rsi = ind.get('rsi', 50)
    j = ind.get('j_now', 50)
    warnings = []
    # J值独立超买/超卖（不依赖RSI配对）
    if j > 110:
        warnings.append("J={:.0f}(极度超买) — 短期回调风险极高".format(j))
    elif j > 100:
        warnings.append("J={:.0f}(超买) — 短线获利盘压力大".format(j))
    elif j < 0:
        warnings.append("J={:.0f}(极度超卖) — 可能存在超跌反弹机会".format(j))
    # RSI-J 配对冲突
    if rsi < 40 and j > 100:
        warnings.append("RSI={:.0f}(偏弱) vs J={:.0f}(超买) — 主力可能在拉高出货".format(rsi, j))
    elif rsi > 70 and j < 20:
        warnings.append("RSI={:.0f}(超买) vs J={:.0f}(低位) — 可能是洗盘".format(rsi, j))
    return "\n".join(warnings) if warnings else ""


def pattern_risk_check(patterns: list, chip: dict) -> str:
    warnings = []
    for p in patterns:
        if '头肩顶' in p['type']:
            warnings.append("⛔ 头肩顶形态 — 目标价可能腰斩，不建议参与！")
        if '头肩底' in p['type'] and '已突破' in p['type']:
            warnings.append("✅ 头肩底已突破 — 反转确认，可适当参与")
        if '头肩底' in p['type'] and '未确认' in p['type']:
            warnings.append("⏳ 头肩底未突破 — 等颈线突破再进场")
        if 'W底' in p['type'] and '已突破' not in p['type']:
            warnings.append("⏳ W底疑似未确认 — 需放量突破颈线才有效")

    if chip.get('profit_ratio', 50) < 15:
        warnings.append("🔴 仅{:.0f}%筹码获利 — 上方套牢盘极重，反弹即遇抛压".format(chip['profit_ratio']))

    return "\n".join(warnings) if warnings else ""


def strategy_sanity(strategies: dict) -> str:
    """策略收益过拟合检测"""
    warnings = []
    for name, s in strategies.items():
        if 'error' in s:
            continue
        ret_str = s.get('total_return', '0%')
        ret = float(ret_str.rstrip('%'))
        if ret > 50:
            warnings.append("⚠️ {}({})收益异常高，大概率过拟合，实盘不可复现".format(s['strategy'], ret_str))
        elif ret > 25:
            warnings.append("💡 {}({})收益偏高，含幸存者偏差，仅供参考".format(s['strategy'], ret_str))
    return "\n".join(warnings) if warnings else ""


def quality_filter(chip: dict, price: float) -> str:
    """股票质量过滤 — 每个严重级别只显示最高级"""
    flags = []
    trapped = 100 - chip.get('profit_ratio', 50)

    if trapped > 85:
        flags.append("🚨 极高风险：仅{:.0f}%筹码获利，不建议散户参与".format(100-trapped))
    elif trapped > 70:
        flags.append("🔴 高风险：{:.0f}%筹码被套，上方抛压极重".format(trapped))

    if price < 3:
        flags.append("⛔ 低价股({:.2f})：流动性极差，有退市风险".format(price))
    elif price < 5:
        flags.append("⚠️ 低价股({:.2f})：波动大，不适合重仓".format(price))

    return " | ".join(flags) if flags else ""


def pattern_prediction_conflict(pattern_str: str, prediction: dict) -> str:
    """检测形态信号与预测方向是否矛盾"""
    is_bearish = '头肩顶' in pattern_str or 'M顶' in pattern_str
    is_bullish = ('头肩底' in pattern_str and '已突破' in pattern_str) or ('W底' in pattern_str and '已突破' in pattern_str)
    
    pred_pct = prediction.get('change_pct')
    if pred_pct is None:
        return ""
    pred_is_bull = pred_pct > 0
    
    if is_bearish and pred_is_bull:
        return "🚨 信号冲突：形态看空(头肩顶) vs 预测看涨(+{:.1f}%) — 形态信号优先，谨慎！".format(pred_pct)
    if is_bullish and not pred_is_bull:
        return "⚠️ 信号冲突：形态看多 vs 预测看跌({:+.1f}%) — 建议等方向明确".format(pred_pct)
    return ""


def market_cap_tier(price: float) -> str:
    """市值分档"""
    if price > 100:
        return "高价蓝筹"
    elif price > 30:
        return "中高价"
    elif price > 10:
        return "中等"
    elif price > 5:
        return "中低价"
    else:
        return "低价"
