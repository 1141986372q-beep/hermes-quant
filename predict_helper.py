"""
预测辅助 v2 — 移除 Prophet 依赖，纯 numpy/sklearn 预测。
Prophet 在 Windows+numpy2 环境下不兼容，改用线性回归+Holt-Winters。
"""
import pandas as pd
import numpy as np
from datetime import datetime, timedelta


def short_term_forecast(df: pd.DataFrame, periods: int = 1) -> dict:
    """
    短周期股价预测。
    上午 → 预测下午收盘；下午 → 预测明早开盘。
    """
    cls = df['close'].values
    if len(cls) < 20:
        return {'error': '数据不足（需要至少20个交易日）', 'price': None, 'range': None}

    # 线性回归趋势
    days = np.arange(len(cls))
    coef = np.polyfit(days, cls, 1)
    trend_line = np.polyval(coef, days)
    residual = cls - trend_line
    residual_std = np.std(residual[-20:])

    # 预测
    next_day = len(cls) + periods
    prediction = np.polyval(coef, next_day)
    
    # 置信区间
    lower = prediction - 1.96 * residual_std
    upper = prediction + 1.96 * residual_std

    # 短期动能修正（近5日动量），限制修正幅度防止极端预测
    momentum = cls[-1] / cls[-6] - 1 if len(cls) >= 6 else 0
    if abs(momentum) > 0.03:
        # 动量修正系数：R^2高则信任模型、低则弱化修正
        base_r2 = 1 - np.var(residual[:20]) / np.var(cls[:20]) if len(cls) >= 20 else 0.3
        correction = momentum * min(0.3, base_r2 * 0.5)
        prediction *= (1 + correction)

    r2 = 1 - np.var(residual) / np.var(cls)
    if r2 > 0.7:
        quality = "高"
    elif r2 > 0.4:
        quality = "中"
    elif r2 > 0.2:
        quality = "低"
    elif r2 > 0.1:
        quality = "极低"
    else:
        quality = "不可靠"

    now = datetime.now()
    from quant.trading_calendar import trading_status
    ts = trading_status(now)
    
    # 根据交易时段确定预测目标
    if ts['session'] in ('pre_market', 'morning'):
        target = "下午收盘"
    elif ts['session'] in ('lunch_break', 'afternoon'):
        target = "今日收盘"
    elif ts['session'] == 'after_hours' and ts['data_freshness'] == 'live':
        target = "下一交易日开盘"
    else:
        target = "下一交易日"

    result = {
        'target': target,
        'current': round(cls[-1], 2),
        'prediction': round(prediction, 2),
        'change_pct': round((prediction / cls[-1] - 1) * 100, 2),
        'range': (round(lower, 2), round(upper, 2)),
        'r_squared': round(r2, 3),
        'quality': quality,
        'momentum': round(momentum * 100, 1),
    }
    # R²过低时降级输出
    if r2 < 0.1:
        result['prediction'] = None
        result['change_pct'] = None
        result['warning'] = '⚠️ R²过低，预测无意义，不输出数值'
    elif r2 < 0.2:
        result['warning'] = '⚠️ 预测可信度低，仅供参考'
    # R²<0.4且涨幅>20%：模型不稳定（可能捕捉到虚假趋势）
    chg_val = result.get('change_pct')
    if r2 < 0.4 and chg_val is not None and abs(chg_val) > 20:
        result['warning'] = (result.get('warning', '') + ' | 涨幅>20%且置信度不足，预测不稳定').strip(' | ')
    return result


def buy_sell_advice(score: float, prediction: dict) -> dict:
    """买卖建议：综合技术评分 + 价格预测"""
    confidence = min(100, max(0, score + 20))

    if score >= 70:
        action, emoji = "买入", "🟢"
        reasons = ["技术面强势共振", "多项指标偏多"]
    elif score >= 50:
        action, emoji = "逢低关注", "🟡"
        reasons = ["技术面偏多但不强", "等回调入场更好"]
    elif score >= 30:
        action, emoji = "观望", "⏸️"
        reasons = ["方向不明确", "等待明确信号"]
    else:
        action, emoji = "回避", "🔴"
        reasons = ["技术面偏弱", "风险大于机会"]

    if prediction and prediction.get('quality') == '高':
        chg = prediction.get('change_pct')
        if chg is not None:
            if chg > 1:
                reasons.append(f"预测{prediction['target']}上行 {chg:+.1f}%")
            elif chg < -1:
                reasons.append(f"预测{prediction['target']}下行 {chg:+.1f}%")

    return {
        'action': action,
        'emoji': emoji,
        'confidence': confidence,
        'reasons': reasons,
    }
