"""
K线形态识别 v1 — 头肩顶/双底/W底/三角形/旗形
"""
import numpy as np
import pandas as pd


def find_patterns(df: pd.DataFrame) -> list:
    """识别主要K线形态"""
    cls, hi, lo = df['close'].values, df['high'].values, df['low'].values
    patterns = []

    if len(cls) < 60:
        return [{"type": "数据不足（需≥60日K线）", "signal": "neutral", "description": ""}]

    # 辅助：找局部极值
    def find_peaks(arr, window=5):
        peaks = []
        for i in range(window, len(arr) - window):
            if all(arr[i] >= arr[i-j] for j in range(1, window+1)) and \
               all(arr[i] >= arr[i+j] for j in range(1, window+1)):
                peaks.append((i, arr[i]))
        return peaks

    def find_valleys(arr, window=5):
        valleys = []
        for i in range(window, len(arr) - window):
            if all(arr[i] <= arr[i-j] for j in range(1, window+1)) and \
               all(arr[i] <= arr[i+j] for j in range(1, window+1)):
                valleys.append((i, arr[i]))
        return valleys

    peaks_hi = find_peaks(hi, 5)
    valleys_lo = find_valleys(lo, 5)

    # 1. 双底（W底）— 需颈线突破确认
    if len(valleys_lo) >= 2:
        v1, v2 = valleys_lo[-2], valleys_lo[-1]
        if abs(v1[1] - v2[1]) / v1[1] < 0.05 and v2[0] - v1[0] > 10:
            mid_peak = max((hi[i] for i in range(v1[0], v2[0]) if hi[i] > hi[v1[0]]), default=0)
            if mid_peak > 0:
                target = round(mid_peak + (mid_peak - min(v1[1], v2[1])), 2)
                if cls[-1] > mid_peak:
                    patterns.append({
                        "type": "W底（双底）✅已突破",
                        "signal": "bullish",
                        "description": f"两底{v1[1]:.2f}/{v2[1]:.2f} 颈线{mid_peak:.2f}",
                        "target": target,
                    })
                else:
                    patterns.append({
                        "type": "W底（双底）⚪未确认",
                        "signal": "neutral",
                        "description": f"颈线{mid_peak:.2f}>现价{cls[-1]:.2f} 需突破确认",
                        "target": target,
                    })

    # 2. 头肩顶
    if len(peaks_hi) >= 3:
        p1, p2, p3 = peaks_hi[-3], peaks_hi[-2], peaks_hi[-1]
        if p2[1] > p1[1] and p2[1] > p3[1] and abs(p1[1] - p3[1]) / p1[1] < 0.08:
            neck = min(lo[p1[0]:p2[0]].min(), lo[p2[0]:p3[0]].min())
            patterns.append({
                "type": "头肩顶",
                "signal": "bearish",
                "description": f"左肩{p1[1]:.2f} 头{p2[1]:.2f} 右肩{p3[1]:.2f} 颈线{neck:.2f}",
                "target": round(neck - (p2[1] - neck), 2),
            })

    # 3. 头肩底（反转）
    if len(valleys_lo) >= 3:
        v1, v2, v3 = valleys_lo[-3], valleys_lo[-2], valleys_lo[-1]
        if v2[1] < v1[1] and v2[1] < v3[1] and abs(v1[1] - v3[1]) / v1[1] < 0.08:
            neck = max(hi[v1[0]:v2[0]].max(), hi[v2[0]:v3[0]].max())
            # 检查颈线是否被突破（收盘价>颈线）
            if cls[-1] > neck:
                patterns.append({
                    "type": "头肩底（反转）✅已突破",
                    "signal": "bullish",
                    "description": f"左肩{v1[1]:.2f} 头{v2[1]:.2f} 右肩{v3[1]:.2f} 颈线{neck:.2f}",
                    "target": round(neck + (neck - v2[1]), 2),
                })
            else:
                patterns.append({
                    "type": "头肩底（未确认）",
                    "signal": "neutral",
                    "description": f"颈线{neck:.2f}>现价{cls[-1]:.2f} 需突破确认",
                    "target": round(neck + (neck - v2[1]), 2),
                })

    # 4. 上升三角形
    if len(peaks_hi) >= 3 and len(valleys_lo) >= 3:
        recent_peaks = peaks_hi[-3:]
        recent_valleys = valleys_lo[-3:]
        peak_prices = [p[1] for p in recent_peaks]
        valley_prices = [v[1] for v in recent_valleys]
        if np.std(peak_prices) / np.mean(peak_prices) < 0.03 and valley_prices[-1] > valley_prices[0]:
            patterns.append({
                "type": "上升三角形",
                "signal": "bullish",
                "description": f"顶部水平{np.mean(peak_prices):.2f} 底部抬升",
                "target": round(np.mean(peak_prices) * 1.05, 2),
            })

    # 5. 下降三角形
    if len(peaks_hi) >= 3 and len(valleys_lo) >= 3:
        recent_peaks = peaks_hi[-3:]
        recent_valleys = valleys_lo[-3:]
        peak_prices = [p[1] for p in recent_peaks]
        valley_prices = [v[1] for v in recent_valleys]
        if np.std(valley_prices) / np.mean(valley_prices) < 0.03 and peak_prices[-1] < peak_prices[0]:
            patterns.append({
                "type": "下降三角形",
                "signal": "bearish",
                "description": f"底部水平{np.mean(valley_prices):.2f} 顶部下移",
                "target": round(np.mean(valley_prices) * 0.95, 2),
            })

    return patterns


def pattern_summary(symbol: str = None, df: pd.DataFrame = None) -> str:
    """形态识别摘要"""
    if df is None and symbol:
        from quant.data_engine import load_daily
        df = load_daily(symbols=[symbol], start_date='20230101')
    if df is None or df.empty:
        return "无数据"

    patterns = find_patterns(df)
    if not patterns:
        return "未识别出经典形态"

    lines = []
    for p in patterns:
        emoji = "🟢" if p.get("signal") == "bullish" else "🔴" if p.get("signal") == "bearish" else "⚪"
        desc = p.get('description', '')
        target = p.get('target')
        if '数据不足' in p.get('type', ''):
            lines.append(f"⚪ {p['type']}")
        elif target is not None and desc:
            lines.append(f"{emoji} {p['type']}: {desc} → 目标{target:.2f}")
        else:
            lines.append(f"{emoji} {p['type']}: {desc}")
    return "\n".join(lines)
