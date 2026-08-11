"""
回测引擎 v1.0 — IC检验 + 分层回测 + 绩效指标
"""
import pandas as pd
import numpy as np
from quant.factor_factory import compute_all_factors, compute_ic


def layer_backtest(factors_df: pd.DataFrame, factor_name: str, 
                   n_layers: int = 5, hold_days: int = 5) -> dict:
    """
    分层回测：按因子值分N组，比较各组未来收益
    """
    df = factors_df.copy()
    
    # 计算未来收益
    df['fwd_ret'] = np.nan
    for sym, group in df.groupby('symbol'):
        idx = group.index
        close_arr = group['close'].values
        fwd = np.full(len(close_arr), np.nan)
        for i in range(len(close_arr) - hold_days):
            fwd[i] = close_arr[i + hold_days] / close_arr[i] - 1
        df.loc[idx, 'fwd_ret'] = fwd
    
    # 每天按因子排名分层
    layer_rets = {i: [] for i in range(n_layers)}
    dates = []
    
    for date, group in df.groupby('date'):
        valid = group[factor_name].notna() & group['fwd_ret'].notna() & np.isfinite(group[factor_name]) & np.isfinite(group['fwd_ret'])
        if valid.sum() < n_layers * 5:
            continue
        
        day_df = group[valid].copy()
        day_df['rank'] = day_df[factor_name].rank(pct=True)
        day_df['layer'] = pd.cut(day_df['rank'], n_layers, labels=False)
        
        dates.append(date)
        for L in range(n_layers):
            mask = day_df['layer'] == L
            if mask.sum() > 0:
                layer_ret = day_df.loc[mask, 'fwd_ret'].mean()
                if not np.isfinite(layer_ret):
                    layer_ret = 0.0
            else:
                layer_ret = 0.0
            layer_rets[L].append(layer_ret)
    
    if not dates:
        return {"error": "数据不足"}
    
    results = {"factor": factor_name, "n_layers": n_layers, "hold_days": hold_days, "n_dates": len(dates)}
    
    for L in range(n_layers):
        rets = np.array(layer_rets[L])
        rets = rets[np.isfinite(rets)]  # 去掉 NaN/Inf
        if len(rets) == 0:
            results[f"L{L}"] = {"年化收益": "N/A", "夏普": 0, "最大回撤": "N/A", "胜率": "N/A"}
            continue
        
        cum_ret = np.prod(1 + rets) - 1
        total_days = len(rets) * hold_days
        ann_ret = (1 + cum_ret) ** (252 / total_days) - 1 if cum_ret > -1 and total_days > 0 else -1
        sharpe = (np.mean(rets) - 0.02/252) / np.std(rets) * np.sqrt(252 / hold_days) if np.std(rets) > 0 else 0
        max_dd = _max_drawdown(rets)
        win_rate = (rets > 0).sum() / len(rets)
        
        results[f"L{L}"] = {
            "累计收益": f"{cum_ret:+.2%}",
            "年化收益": f"{ann_ret:+.2%}",
            "夏普": round(sharpe, 2),
            "最大回撤": f"{max_dd:+.1%}",
            "胜率": f"{win_rate:.1%}",
        }
    
    # 多空收益（顶层-底层）
    long_rets = np.array(layer_rets[n_layers - 1])
    short_rets = np.array(layer_rets[0])
    spread = long_rets - short_rets
    spread = spread[np.isfinite(spread)]
    if len(spread) > 0:
        cum_spread = np.prod(1 + spread) - 1
        results["多空收益"] = f"{cum_spread:+.2%}"
        results["多空夏普"] = round(np.mean(spread) / np.std(spread) * np.sqrt(252 / hold_days), 2) if np.std(spread) > 0 else 0
    else:
        results["多空收益"] = "N/A"
        results["多空夏普"] = 0
    
    return results


def _max_drawdown(rets):
    cum = np.cumprod(1 + rets)
    peak = np.maximum.accumulate(cum)
    dd = (cum - peak) / peak
    return np.min(dd)


def full_backtest(start_date: str = "20240101", hold_days: int = 5) -> pd.DataFrame:
    """全因子回测：计算所有因子的IC和分层绩效"""
    from quant.data_engine import load_daily
    
    print(f"📊 加载数据 ({start_date}起)...")
    df = load_daily(start_date=start_date)
    if df.empty:
        print("❌ 无数据")
        return pd.DataFrame()
    
    print(f"🧮 计算18个因子...")
    factors = compute_all_factors(df)
    
    # 合并close列
    factors['close'] = df['close'].values
    
    print(f"📐 计算IC...")
    ic_results = compute_ic(factors, forward_period=hold_days)
    
    print(f"🔬 分层回测...")
    all_results = []
    factor_cols = [c for c in factors.columns if c not in ['symbol', 'date', 'close']]
    
    for col in factor_cols[:10]:  # 先测10个核心因子
        result = layer_backtest(factors, col, n_layers=5, hold_days=hold_days)
        if "error" not in result:
            # 合并IC结果
            if col in ic_results:
                result['IC'] = ic_results[col]['IC']
                result['ICIR'] = ic_results[col]['ICIR']
            all_results.append(result)
    
    # 按IC排序
    all_results.sort(key=lambda x: abs(x.get('IC', 0)), reverse=True)
    
    # 转为DataFrame
    rows = []
    for r in all_results:
        row = {
            '因子': r['factor'],
            'IC': r.get('IC', 0),
            'ICIR': r.get('ICIR', 0),
            '多空收益': r.get('多空收益', 'N/A'),
            '多空夏普': r.get('多空夏普', 0),
            'L4(最强)': r.get('L4', {}).get('年化收益', 'N/A'),
            'L0(最弱)': r.get('L0', {}).get('年化收益', 'N/A'),
            '最强夏普': r.get('L4', {}).get('夏普', 0),
        }
        rows.append(row)
    
    return pd.DataFrame(rows)


def optimize_weights(ic_results: dict) -> dict:
    """根据IC/ICIR优化七维权重"""
    # 因子→维度映射
    dim_map = {
        '趋势': ['ma_align', 'ma5', 'ma20', 'ma60'],
        '动量': ['rsi', 'macd', 'ret_5d', 'ret_20d'],
        '波动': ['atr', 'bb_pos', 'volatility'],
        '量能': ['vol_ratio', 'vol_chg'],
    }
    
    dim_weights = {}
    total_ic = 0
    
    for dim, factors in dim_map.items():
        dim_ic = 0
        count = 0
        for f in factors:
            if f in ic_results:
                dim_ic += abs(ic_results[f]['IC'])
                count += 1
        if count > 0:
            dim_weights[dim] = dim_ic / count
            total_ic += dim_weights[dim]
    
    # 归一化
    if total_ic > 0:
        for dim in dim_weights:
            dim_weights[dim] /= total_ic
    
    # 补全缺失维度
    for dim in ['估值', '财务', '市场']:
        if dim not in dim_weights:
            dim_weights[dim] = 0.10
    
    # 归一化
    total = sum(dim_weights.values())
    return {k: round(v/total, 3) for k, v in dim_weights.items()}


if __name__ == "__main__":
    results = full_backtest(start_date="20240101", hold_days=5)
    
    if not results.empty:
        print("\n" + "="*70)
        print("因子绩效排名（按|IC|排序）")
        print("="*70)
        for i, row in results.iterrows():
            ic = row['IC']
            bar = "🟢" if abs(ic) > 0.03 else "🟡" if abs(ic) > 0.01 else "🔴"
            print(f"  {bar} {row['因子']:12s} IC:{ic:+.4f}  ICIR:{row['ICIR']:+.2f}  多空:{row['多空收益']}  夏普:{row['多空夏普']}")
    else:
        print("⚠️ 回测数据不足，请先运行 data_engine.py 下载数据")
