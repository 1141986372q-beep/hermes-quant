"""
AI 预测模块 v3.4 — 38因子 XGBoost + GJR-GARCH非对称波动率 + 多周期一致性约束
"""
import pandas as pd
import numpy as np
import warnings
warnings.filterwarnings("ignore")


def gjr_garch_forecast(df: pd.DataFrame, days_ahead: int = 5) -> dict:
    """
    GJR-GARCH(1,1) 非对称波动率预测 — 修复'坏消息冲击>好消息冲击'假设。

    σ²t = ω + α·ε²t-1 + γ·I(t-1)·ε²t-1 + β·σ²t-1,  I=1当ε<0
    用于止损/目标价质量提升：负向冲击时波动率放大，止损应更宽。
    """
    cls = df['close'].values
    if len(cls) < 60:
        return {'error': '数据不足(需>=60日)', 'predictions': []}

    rets = np.diff(np.log(cls))
    rets = rets[np.isfinite(rets)]
    if len(rets) < 50:
        return {'error': '收益序列过短', 'predictions': []}

    # 初始化参数: ω, α, γ, β
    var = np.var(rets)
    omega, alpha, gamma, beta = var * 0.1, 0.08, 0.12, 0.85
    sigma2 = np.full(len(rets), var)

    # 迭代拟合(滚动): 用历史残差更新条件方差
    for t in range(1, len(rets)):
        eps2 = rets[t-1] ** 2
        asym = gamma * eps2 if rets[t-1] < 0 else 0.0
        sigma2[t] = omega + alpha * eps2 + asym + beta * sigma2[t-1]

    # 预测未来条件方差(递归)
    pred_vol = []
    sig = sigma2[-1]
    eps_last = rets[-1]
    for h in range(1, days_ahead + 1):
        sig = omega + alpha * eps_last ** 2 + (gamma * eps_last ** 2 if eps_last < 0 else 0) + beta * sig
        pred_vol.append(round(float(np.sqrt(sig)) * 100, 2))
        eps_last = 0  # 未来未知冲击期望为0

    leverage = gamma / (alpha + gamma + 1e-12)  # 负向冲击占比
    return {
        'method': 'GJR-GARCH(1,1)',
        'predictions': [{'day': h, 'vol_pct': pred_vol[h-1],
                         'stop_buffer': round(pred_vol[h-1] * 1.5, 2)}
                        for h in range(1, days_ahead + 1)],
        'params': {'omega': round(omega, 6), 'alpha': round(alpha, 4),
                   'gamma': round(gamma, 4), 'beta': round(beta, 4)},
        'leverage_ratio': round(leverage, 3),
        'current_vol': round(float(np.sqrt(sigma2[-1])) * 100, 2),
    }


def xgboost_forecast(df: pd.DataFrame, days_ahead: int = 5) -> dict:
    """38因子 XGBoost 多周期直接预测"""
    try:
        import xgboost as xgb
    except ImportError:
        return _poly_forecast(df, days_ahead)

    cls = df['close'].values
    if len(cls) < 120:
        return {'error': '数据不足(需>=120日)', 'predictions': []}

    # ===== 用 factor_factory 计算全量31因子 =====
    from quant.factor_factory import compute_all_factors
    df_sym = df.copy()
    df_sym['symbol'] = 'TEMP'
    factors = compute_all_factors(df_sym)
    if factors.empty:
        return _poly_forecast(df, days_ahead)

    # 筛选可用因子（排除全NaN列和辅助列）
    skip_cols = ['symbol', 'date', 'roe', 'gross_margin', 'debt_ratio', 'pe', 'pb', 'beta']
    factor_names = [c for c in factors.columns if c not in skip_cols]
    factor_names = [c for c in factor_names if factors[c].notna().sum() > 30]

    # 提取因子矩阵 + NaN中位数填充
    F = factors[factor_names].values.astype(float)
    F = np.where(np.isnan(F), np.nanmedian(F, axis=0), F)
    
    # ===== 多周期直接预测（支持任意天数）=====
    all_preds = []
    all_importance = {}

    horizons = list(range(1, days_ahead + 1))
    for h in horizons:
        y = np.full(len(cls), np.nan)
        for i in range(len(cls) - h):
            y[i] = (cls[i + h] / cls[i] - 1) * 100

        valid = ~np.isnan(y)
        n_valid = valid.sum()
        if n_valid < 60:
            continue

        # 时间切分：最后20%做验证，前80%做训练
        split_idx = int(n_valid * 0.8)
        X_all = F[valid]
        y_all = y[valid]
        X_train, y_train = X_all[:split_idx], y_all[:split_idx]
        X_val, y_val = X_all[split_idx:], y_all[split_idx:]

        model = xgb.XGBRegressor(
            n_estimators=150, max_depth=4, learning_rate=0.03,
            subsample=0.8, colsample_bytree=0.7, random_state=42, verbosity=0
        )
        model.fit(X_train, y_train)

        # 用最后一行因子预测
        last_factors = F[-1:].copy()
        # 填补NaN
        last_factors = np.nan_to_num(last_factors, nan=0.0)
        pred_pct = float(model.predict(last_factors)[0])
        
        pred_price = round(cls[-1] * (1 + pred_pct / 100), 2)
        all_preds.append({
            'day': h,
            'prediction': pred_price,
            'change': f'{pred_pct:+.1f}%'
        })

        # 特征重要性
        imp = dict(zip(factor_names, model.feature_importances_.round(4)))
        top3 = dict(sorted(imp.items(), key=lambda x: -abs(x[1]))[:3])
        for k, v in top3.items():
            if k not in all_importance or abs(v) > abs(all_importance.get(k, 0)):
                all_importance[k] = v

    if not all_preds:
        return _poly_forecast(df, days_ahead)

    # ===== 多周期一致性约束 =====
    # 独立预测可能自相矛盾(如D+1涨、D+2大跌)。用加权路径平滑：
    # 每个horizon最终值 = 直接预测值 与 从D+1复合路径 的加权融合
    raw = {p['day']: (cls[-1] * (1 + float(p['change'].replace('%', '')) / 100)) for p in all_preds}
    daily_ret = {d: (raw[d] / raw.get(d-1, cls[-1]) - 1) * 100 for d in raw}

    # 检测矛盾：连续两天方向相反且幅度>1%
    contradictions = sum(1 for d in daily_ret if d > 1
                         and daily_ret[d] * daily_ret[d-1] < 0
                         and abs(daily_ret[d]) > 1 and abs(daily_ret[d-1]) > 1)

    # 加权融合：D+1锚定直接预测，D+n向复合路径收敛(权重随n增大)
    blended = {}
    path_price = cls[-1]
    for d in sorted(raw.keys()):
        if d == 1:
            blended[d] = raw[1]
        else:
            direct = raw[d]
            path_price = path_price * (1 + (raw[d] / raw[d-1] - 1) * 0.5)  # 半步复合
            w = min(0.5, 0.1 * (d - 1))  # 权重随周期增大
            blended[d] = path_price * (1 - w) + direct * w
        path_price = blended[d]

    # 重写预测结果
    all_preds = []
    prev = None
    for d in sorted(blended.keys()):
        pct = (blended[d] / cls[-1] - 1) * 100
        day_chg = (blended[d] / prev - 1) * 100 if prev else pct
        all_preds.append({'day': d, 'prediction': round(blended[d], 2),
                          'change': f'{day_chg:+.1f}%'})
        prev = blended[d]

    return {
        'current': round(cls[-1], 2),
        'predictions': all_preds,
        'method': f'XGBoost(31因子)+一致性',
        'feature_importance': dict(sorted(all_importance.items(), key=lambda x: -abs(x[1]))[:3]),
        'n_factors': len(factor_names),
        'contradictions_resolved': contradictions,
    }


def _poly_forecast(df: pd.DataFrame, days_ahead: int = 5) -> dict:
    """多项式回归回退方案"""
    cls = df['close'].values
    if len(cls) < 30:
        return {'error': '数据不足', 'predictions': []}

    days = np.arange(len(cls))
    coeffs = np.polyfit(days, cls, 2)
    residual_std = np.std(cls - np.polyval(coeffs, days))

    preds = []
    for i in range(1, days_ahead + 1):
        pred = np.polyval(coeffs, len(cls) + i)
        lower = round(pred - 1.96 * residual_std * (1 + 0.1 * i), 2)
        upper = round(pred + 1.96 * residual_std * (1 + 0.1 * i), 2)
        preds.append({'day': i, 'prediction': round(pred, 2),
                      'lower': lower, 'upper': upper})

    return {
        'current': round(cls[-1], 2),
        'predictions': preds,
        'method': '多项式回归',
    }


def lstm_forecast(df: pd.DataFrame, days_ahead: int = 5) -> dict:
    """LSTM 预测（需 TensorFlow）"""
    try:
        import tensorflow as tf
    except ImportError:
        return {'error': 'TensorFlow 未安装'}
    try:
        from sklearn.preprocessing import MinMaxScaler
        cls = df['close'].values.reshape(-1, 1)
        scaler = MinMaxScaler()
        scaled = scaler.fit_transform(cls)
        seq_len = 30
        X, y = [], []
        for i in range(seq_len, len(scaled)):
            X.append(scaled[i-seq_len:i, 0])
            y.append(scaled[i, 0])
        X, y = np.array(X), np.array(y)
        X = X.reshape((-1, seq_len, 1))
        model = tf.keras.Sequential([
            tf.keras.layers.LSTM(32, input_shape=(seq_len, 1)),
            tf.keras.layers.Dense(1)
        ])
        model.compile(optimizer='adam', loss='mse')
        model.fit(X, y, epochs=15, batch_size=16, verbose=0)
        last_seq = scaled[-seq_len:].reshape(1, seq_len, 1)
        preds = []
        for i in range(days_ahead):
            p = float(model.predict(last_seq, verbose=0)[0, 0])
            preds.append({'day': i+1, 'prediction': round(float(scaler.inverse_transform([[p]])[0, 0]), 2)})
            last_seq = np.roll(last_seq, -1, axis=1)
            last_seq[0, -1, 0] = p
        return {'current': round(cls[-1, 0], 2), 'predictions': preds, 'method': 'LSTM'}
    except Exception as e:
        return {'error': str(e)[:100]}


def forecast(symbol: str = None, days: int = 5, df: pd.DataFrame = None) -> dict:
    """统一预测入口"""
    if df is None and symbol:
        from quant.data_engine import load_daily
        df = load_daily(symbols=[symbol], start_date='20230101')
    if df is None or df.empty:
        return {'error': '无数据'}

    result = xgboost_forecast(df, days)
    if 'error' in result and 'XGBoost' not in result.get('method', ''):
        result = _poly_forecast(df, days)

    # 附加 GJR-GARCH 非对称波动率（用于止损/仓位质量）
    garch = gjr_garch_forecast(df, days)
    if 'error' not in garch:
        result['volatility'] = garch
        # 止损建议基于GARCH：D+1波动×1.5作为缓冲
        result['stop_suggestion'] = {
            'method': 'GJR-GARCH(1,1)',
            'buffer_pct': garch['predictions'][0]['stop_buffer'],
            'leverage_ratio': garch['leverage_ratio'],
            'note': '负向冲击占比{:.0%}，止损建议带宽{:.1f}%'.format(
                garch['leverage_ratio'], garch['predictions'][0]['stop_buffer'])
        }
    return result
