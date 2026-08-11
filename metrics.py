"""增强指标模块 — 成交量分位/MA60胜率/PB分位/催化剂"""
import numpy as np
import pandas as pd

def compute_enhanced_metrics(df, yahoo, fins, chip, price):
    results = {}
    
    # 成交量250日分位
    vol = df['volume'].values
    if len(vol) >= 20:
        ma20 = np.mean(vol[-20:])
        sorted_vol = sorted(vol[-250:])
        idx = np.searchsorted(sorted_vol, ma20)
        results['vol_pct'] = round(idx / len(sorted_vol) * 100, 0) if sorted_vol else 0
    
    # MA60金叉5日胜率
    cls = df['close'].values
    ma60 = pd.Series(cls).rolling(60).mean().values
    cross_up = (cls > ma60) & (np.roll(cls, 1) <= np.roll(ma60, 1))
    sig_idx = np.where(cross_up)[0]
    if len(sig_idx) > 2:
        rets = []
        for si in sig_idx:
            if si + 5 < len(df):
                rets.append(cls[si + 5] / cls[si] - 1)
        if rets:
            results['ma60_win'] = round(sum(1 for r in rets if r > 0) / len(rets) * 100, 0)
            results['ma60_count'] = len(rets)
    
    # PB分位 — use typical A-share PB range: 0.5~15x
    pb_val = None
    if yahoo is not None:
        pb_val = yahoo.get('priceToBook') or yahoo.get('pb')
    if pb_val:
        pb_min, pb_max = 0.5, 15.0  # A股典型PB范围
        pb_pct = (pb_val - pb_min) / (pb_max - pb_min) * 100
        results['pb_pct'] = round(max(0, min(100, pb_pct)), 0)
    
    # 催化剂+风险
    cats = []
    risks = []
    if fins and fins.get('profit_growth', 0) > 20:
        cats.append('利润高增')
    if yahoo and yahoo.get('recommendationMean', 0):
        rec = yahoo['recommendationMean']
        if rec and rec < 2 and rec > 0:
            cats.append('分析师看好')
    if fins and fins.get('dividend'):
        cats.append('分红')
    if fins and fins.get('eps', 0) < 0:
        risks.append('持续亏损')
    if chip is not None and chip.get('profit_ratio', 0) < 20:
        risks.append('套牢盘重({}%)'.format(int(chip['profit_ratio'])))
    
    results['catalysts'] = cats
    results['risks'] = risks
    
    return results
